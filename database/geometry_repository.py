"""Repository, serialization adapters, and image identity validation for Geometry Overlays."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
from typing import Any

from sqlalchemy import delete, select

from core.geometry_overlay.geometry_models import (
    CircleGeometry,
    GeometryAppearance,
    GeometryDefinitionSpec,
    GeometryDimensionAnnotation,
    GeometryDimensionDefinition,
    GeometryDimensionType,
    GeometryObject,
    GeometryType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    ReferenceDimensionAssignment,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from database.database import DatabaseSessionManager
from database.models import (
    GeometryAnnotationModel,
    GeometryDimensionModel,
    GeometryObjectModel,
    ImageRecordModel,
)


class GeometrySerializationError(ValueError):
    """Raised when geometry data cannot be serialized or deserialized safely."""


class ImageIdentityStatus(str, Enum):
    """Validation outcome when verifying a source image before loading geometry."""

    VALID_UNCHANGED = "valid_unchanged"
    VALID_MOVED_PATH = "valid_moved_path"
    DIMENSION_MISMATCH = "dimension_mismatch"
    IMAGE_REPLACED = "image_replaced"
    UNVERIFIABLE = "unverifiable"


@dataclass(frozen=True)
class ImageIdentityValidationResult:
    """Explicit result of verifying an image against persisted geometry snapshots."""

    status: ImageIdentityStatus
    is_valid: bool
    message: str
    expected_width: int | None = None
    expected_height: int | None = None
    actual_width: int | None = None
    actual_height: int | None = None


@dataclass(frozen=True)
class GeometryLoadResult:
    """Result returned by verified geometry loading; preserves DB rows on failure."""

    validation: ImageIdentityValidationResult
    geometries: list[GeometryObject]
    dimension_definitions: list[GeometryDimensionDefinition] = field(default_factory=list)
    annotations: list[GeometryDimensionAnnotation] = field(default_factory=list)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _parse_point_dict(raw: Any, field_name: str) -> Point2D:
    if not isinstance(raw, dict) or "x" not in raw or "y" not in raw:
        raise GeometrySerializationError(f"Missing or malformed point object for '{field_name}'.")
    try:
        return Point2D(float(raw["x"]), float(raw["y"]))
    except (TypeError, ValueError) as exc:
        raise GeometrySerializationError(f"Invalid coordinate values for '{field_name}'.") from exc


def _parse_iso_datetime(raw: Any, field_name: str) -> datetime:
    if isinstance(raw, datetime):
        return _ensure_utc(raw)
    if not isinstance(raw, str) or not raw.strip():
        raise GeometrySerializationError(f"Malformed ISO datetime for '{field_name}'.")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise GeometrySerializationError(f"Invalid ISO datetime for '{field_name}': {raw!r}") from exc
    return _ensure_utc(parsed)


def _serialize_definition_spec(spec: GeometryDefinitionSpec) -> dict[str, Any]:
    data: dict[str, Any] = {
        "input_mode": spec.input_mode.value,
        "unit": spec.unit.value,
        "parameters": {k: float(v) for k, v in spec.parameters.items()},
        "calibration_id": spec.calibration_id,
        "calibration_version": spec.calibration_version,
        "created_at": _ensure_utc(spec.created_at).isoformat(),
        "updated_at": _ensure_utc(spec.updated_at).isoformat(),
    }
    if spec.metadata:
        data["metadata"] = copy.deepcopy(spec.metadata)
    return data


def _deserialize_definition_spec(raw: Any, geometry_type: GeometryType) -> GeometryDefinitionSpec:
    if not isinstance(raw, dict):
        raise GeometrySerializationError("definition_spec must be a JSON object.")
    kwargs: dict[str, Any] = {}
    if "input_mode" in raw and raw["input_mode"] is not None:
        kwargs["input_mode"] = raw["input_mode"]
    if "unit" in raw and raw["unit"] is not None:
        kwargs["unit"] = raw["unit"]
    if "parameters" in raw and raw["parameters"] is not None:
        kwargs["parameters"] = raw["parameters"]
    if "calibration_id" in raw:
        kwargs["calibration_id"] = raw["calibration_id"]
    if "calibration_version" in raw:
        kwargs["calibration_version"] = raw["calibration_version"]
    if "created_at" in raw and raw["created_at"] is not None:
        kwargs["created_at"] = _parse_iso_datetime(raw["created_at"], "definition_spec.created_at")
    if "updated_at" in raw and raw["updated_at"] is not None:
        kwargs["updated_at"] = _parse_iso_datetime(raw["updated_at"], "definition_spec.updated_at")
    if "metadata" in raw and raw["metadata"] is not None:
        if not isinstance(raw["metadata"], dict):
            raise GeometrySerializationError("definition_spec.metadata must be a JSON object.")
        kwargs["metadata"] = raw["metadata"]
    try:
        spec = GeometryDefinitionSpec(**kwargs)
        spec.validate_for_geometry_type(geometry_type)
        return spec
    except (TypeError, ValueError) as exc:
        raise GeometrySerializationError(f"Invalid definition_spec: {exc}") from exc


def _serialize_appearance(appearance: GeometryAppearance) -> dict[str, Any]:
    return {
        "line_width_px": float(appearance.line_width_px),
        "line_pattern": appearance.line_pattern.value,
        "opacity": float(appearance.opacity),
    }


def _deserialize_appearance(raw: Any) -> GeometryAppearance:
    if not isinstance(raw, dict):
        raise GeometrySerializationError("appearance must be a JSON object.")
    kwargs: dict[str, Any] = {}
    if "line_width_px" in raw and raw["line_width_px"] is not None:
        kwargs["line_width_px"] = raw["line_width_px"]
    if "line_pattern" in raw and raw["line_pattern"] is not None:
        kwargs["line_pattern"] = raw["line_pattern"]
    if "opacity" in raw and raw["opacity"] is not None:
        kwargs["opacity"] = raw["opacity"]
    try:
        return GeometryAppearance(**kwargs)
    except (TypeError, ValueError) as exc:
        raise GeometrySerializationError(f"Invalid appearance: {exc}") from exc


def _serialize_reference_dimension(ref: ReferenceDimensionAssignment) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "assigned_value": float(ref.assigned_value),
        "unit": ref.unit.value,
        "reference_id": ref.reference_id,
        "reference_description": ref.reference_description,
        "reference_source": ref.reference_source,
        "reference_uncertainty": (
            float(ref.reference_uncertainty) if ref.reference_uncertainty is not None else None
        ),
        "assigned_at": _ensure_utc(ref.assigned_at).isoformat(),
        "operator_identity": ref.operator_identity,
        "calibration_id": ref.calibration_id,
        "calibration_version": ref.calibration_version,
    }
    if ref.dimension_property is not None:
        payload["dimension_property"] = ref.dimension_property.value
    if ref.certificate_reference:
        payload["certificate_reference"] = ref.certificate_reference
    return payload


def _deserialize_reference_dimension(raw: Any) -> ReferenceDimensionAssignment:
    if not isinstance(raw, dict):
        raise GeometrySerializationError("reference_dimension must be a JSON object.")
    if "assigned_value" not in raw or "unit" not in raw:
        raise GeometrySerializationError(
            "reference_dimension requires 'assigned_value' and 'unit'."
        )
    kwargs: dict[str, Any] = {
        "assigned_value": raw["assigned_value"],
        "unit": raw["unit"],
    }
    for key in (
        "dimension_property",
        "reference_id",
        "reference_description",
        "reference_source",
        "certificate_reference",
        "reference_uncertainty",
        "operator_identity",
        "calibration_id",
        "calibration_version",
    ):
        if key in raw and raw[key] is not None:
            kwargs[key] = raw[key]
    if "assigned_at" in raw and raw["assigned_at"] is not None:
        kwargs["assigned_at"] = _parse_iso_datetime(
            raw["assigned_at"], "reference_dimension.assigned_at"
        )
    try:
        return ReferenceDimensionAssignment(**kwargs)
    except (TypeError, ValueError) as exc:
        raise GeometrySerializationError(f"Invalid reference_dimension: {exc}") from exc


def serialize_geometry_data(geometry: GeometryObject) -> dict[str, Any]:
    """Serialize coordinates and dimensions of a GeometryObject to a JSON-safe dict."""
    if isinstance(geometry, PointGeometry):
        payload: dict[str, Any] = {
            "x": float(geometry.position.x),
            "y": float(geometry.position.y),
        }
    elif isinstance(geometry, LineGeometry):
        payload = {
            "start": {"x": float(geometry.start.x), "y": float(geometry.start.y)},
            "end": {"x": float(geometry.end.x), "y": float(geometry.end.y)},
        }
    elif isinstance(geometry, CircleGeometry):
        payload = {
            "center": {"x": float(geometry.center.x), "y": float(geometry.center.y)},
            "radius": float(geometry.radius),
        }
    elif isinstance(geometry, RectangleGeometry):
        payload = {
            "origin": {"x": float(geometry.origin.x), "y": float(geometry.origin.y)},
            "width": float(geometry.width),
            "height": float(geometry.height),
        }
    else:
        raise GeometrySerializationError(
            f"Unsupported geometry object class: {type(geometry).__name__}"
        )

    if geometry.definition_spec is not None:
        payload["definition_spec"] = _serialize_definition_spec(geometry.definition_spec)
    if geometry.appearance is not None and geometry.appearance != GeometryAppearance():
        payload["appearance"] = _serialize_appearance(geometry.appearance)
    if geometry.reference_dimension is not None:
        payload["reference_dimension"] = _serialize_reference_dimension(
            geometry.reference_dimension
        )
    return payload


def deserialize_geometry_object(
    *,
    geometry_id: str,
    geometry_type: str,
    geometry_data: dict[str, Any] | str,
    label: str = "",
    color: str = "#38BDF8",
    visible: bool = True,
    locked: bool = False,
    snap_provenance: dict[str, Any] | str | None = None,
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> GeometryObject:
    """Validate serialized data and construct the matching domain GeometryObject."""
    try:
        g_type = GeometryType(geometry_type)
    except ValueError as exc:
        raise GeometrySerializationError(f"Unsupported geometry_type: {geometry_type!r}") from exc

    if isinstance(geometry_data, str):
        try:
            data = json.loads(geometry_data)
        except json.JSONDecodeError as exc:
            raise GeometrySerializationError("Malformed geometry_data JSON.") from exc
    else:
        data = geometry_data

    if not isinstance(data, dict):
        raise GeometrySerializationError("geometry_data must decode to a JSON object.")

    if isinstance(snap_provenance, str):
        try:
            snap = json.loads(snap_provenance) if snap_provenance else {}
        except json.JSONDecodeError as exc:
            raise GeometrySerializationError("Malformed snap_metadata JSON.") from exc
    elif snap_provenance is None:
        snap = {}
    else:
        snap = dict(snap_provenance)

    if not isinstance(snap, dict):
        raise GeometrySerializationError("snap_metadata must be a JSON object.")

    common_kwargs: dict[str, Any] = {
        "geometry_id": str(geometry_id),
        "label": str(label),
        "color": str(color),
        "visible": bool(visible),
        "locked": bool(locked),
        "snap_provenance": snap,
    }
    if created_at is not None:
        common_kwargs["created_at"] = _ensure_utc(created_at)
    if updated_at is not None:
        common_kwargs["updated_at"] = _ensure_utc(updated_at)
    if "definition_spec" in data and data["definition_spec"] is not None:
        common_kwargs["definition_spec"] = _deserialize_definition_spec(
            data["definition_spec"], g_type
        )
    if "appearance" in data and data["appearance"] is not None:
        common_kwargs["appearance"] = _deserialize_appearance(data["appearance"])
    if "reference_dimension" in data and data["reference_dimension"] is not None:
        common_kwargs["reference_dimension"] = _deserialize_reference_dimension(
            data["reference_dimension"]
        )

    try:
        if g_type == GeometryType.POINT:
            pos = _parse_point_dict(data, "position")
            return PointGeometry(position=pos, **common_kwargs)
        if g_type == GeometryType.LINE:
            start = _parse_point_dict(data.get("start"), "start")
            end = _parse_point_dict(data.get("end"), "end")
            return LineGeometry(start=start, end=end, **common_kwargs)
        if g_type == GeometryType.CIRCLE:
            center = _parse_point_dict(data.get("center"), "center")
            if "radius" not in data:
                raise GeometrySerializationError("Missing 'radius' for CircleGeometry.")
            radius = float(data["radius"])
            return CircleGeometry(center=center, radius=radius, **common_kwargs)
        if g_type == GeometryType.RECTANGLE:
            origin = _parse_point_dict(data.get("origin"), "origin")
            if "width" not in data or "height" not in data:
                raise GeometrySerializationError("Missing 'width' or 'height' for RectangleGeometry.")
            width = float(data["width"])
            height = float(data["height"])
            return RectangleGeometry(origin=origin, width=width, height=height, **common_kwargs)
    except (TypeError, ValueError) as exc:
        if isinstance(exc, GeometrySerializationError):
            raise
        raise GeometrySerializationError(f"Invalid geometry payload for {g_type.value}: {exc}") from exc

    raise GeometrySerializationError(f"Unsupported geometry_type: {geometry_type!r}")


class GeometryRepository:
    """SQLite CRUD repository for image-owned GeometryObject persistence."""

    def __init__(self, db_manager: DatabaseSessionManager) -> None:
        self.db = db_manager

    @staticmethod
    def _to_orm(
        image_id: str,
        geometry: GeometryObject,
        *,
        sort_order: int = 0,
        image_width_snapshot: int | None = None,
        image_height_snapshot: int | None = None,
        image_fingerprint: str | None = None,
    ) -> GeometryObjectModel:
        data_dict = serialize_geometry_data(geometry)
        return GeometryObjectModel(
            geometry_id=geometry.geometry_id,
            image_id=image_id,
            geometry_type=geometry.geometry_type.value,
            label=geometry.label,
            color=geometry.color,
            is_visible=bool(geometry.visible),
            is_locked=bool(geometry.locked),
            sort_order=int(sort_order),
            geometry_data_json=json.dumps(data_dict),
            snap_metadata_json=json.dumps(geometry.snap_provenance or {}),
            image_width_snapshot=image_width_snapshot,
            image_height_snapshot=image_height_snapshot,
            image_fingerprint=image_fingerprint,
            created_at=_ensure_utc(geometry.created_at),
            updated_at=_ensure_utc(geometry.updated_at),
        )

    @staticmethod
    def _to_domain(row: GeometryObjectModel) -> GeometryObject:
        return deserialize_geometry_object(
            geometry_id=row.geometry_id,
            geometry_type=row.geometry_type,
            geometry_data=row.geometry_data_json,
            label=row.label,
            color=row.color,
            visible=row.is_visible,
            locked=row.is_locked,
            snap_provenance=row.snap_metadata_json,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------

    def save_geometry(
        self,
        image_id: str,
        geometry: GeometryObject,
        *,
        sort_order: int = 0,
        image_metadata: ImageMetadata | None = None,
        image_fingerprint: str | None = None,
    ) -> GeometryObject:
        """Persist a single GeometryObject for `image_id`, rejecting duplicate geometry_ids."""
        width_snap = int(image_metadata.width) if image_metadata is not None else None
        height_snap = int(image_metadata.height) if image_metadata is not None else None
        fp = image_fingerprint
        if fp is None and image_metadata is not None:
            raw_fp = image_metadata.extra_attributes.get("content_hash")
            fp = str(raw_fp) if raw_fp else None

        with self.db.session_scope() as session:
            existing = session.scalar(
                select(GeometryObjectModel).where(
                    GeometryObjectModel.image_id == image_id,
                    GeometryObjectModel.geometry_id == geometry.geometry_id,
                )
            )
            if existing is not None:
                raise ValueError(
                    f"Duplicate geometry_id '{geometry.geometry_id}' for image '{image_id}'."
                )

            if image_metadata is not None and (width_snap is None or height_snap is None):
                img_row = session.get(ImageRecordModel, image_id)
                if img_row is not None:
                    width_snap = img_row.width
                    height_snap = img_row.height

            row = self._to_orm(
                image_id,
                geometry,
                sort_order=sort_order,
                image_width_snapshot=width_snap,
                image_height_snapshot=height_snap,
                image_fingerprint=fp,
            )
            session.add(row)
        return geometry

    def save_many(
        self,
        image_id: str,
        geometries: list[GeometryObject],
        *,
        image_metadata: ImageMetadata | None = None,
        image_fingerprint: str | None = None,
    ) -> list[GeometryObject]:
        """Persist multiple GeometryObjects transactionally for `image_id`."""
        seen_ids: set[str] = set()
        for g in geometries:
            if g.geometry_id in seen_ids:
                raise ValueError(f"Duplicate geometry_id '{g.geometry_id}' in batch.")
            seen_ids.add(g.geometry_id)

        width_snap = int(image_metadata.width) if image_metadata is not None else None
        height_snap = int(image_metadata.height) if image_metadata is not None else None
        fp = image_fingerprint
        if fp is None and image_metadata is not None:
            raw_fp = image_metadata.extra_attributes.get("content_hash")
            fp = str(raw_fp) if raw_fp else None

        with self.db.session_scope() as session:
            if width_snap is None or height_snap is None:
                img_row = session.get(ImageRecordModel, image_id)
                if img_row is not None:
                    width_snap = img_row.width
                    height_snap = img_row.height

            for idx, geometry in enumerate(geometries):
                existing = session.scalar(
                    select(GeometryObjectModel).where(
                        GeometryObjectModel.image_id == image_id,
                        GeometryObjectModel.geometry_id == geometry.geometry_id,
                    )
                )
                if existing is not None:
                    raise ValueError(
                        f"Duplicate geometry_id '{geometry.geometry_id}' for image '{image_id}'."
                    )
                session.add(
                    self._to_orm(
                        image_id,
                        geometry,
                        sort_order=idx,
                        image_width_snapshot=width_snap,
                        image_height_snapshot=height_snap,
                        image_fingerprint=fp,
                    )
                )
        return list(geometries)

    def replace_for_image(
        self,
        image_id: str,
        geometries: list[GeometryObject],
        *,
        image_metadata: ImageMetadata | None = None,
        image_fingerprint: str | None = None,
    ) -> list[GeometryObject]:
        """Atomically replace the entire geometry collection for `image_id` in one transaction."""
        seen_ids: set[str] = set()
        for g in geometries:
            if g.geometry_id in seen_ids:
                raise ValueError(f"Duplicate geometry_id '{g.geometry_id}' in collection.")
            seen_ids.add(g.geometry_id)

        width_snap = int(image_metadata.width) if image_metadata is not None else None
        height_snap = int(image_metadata.height) if image_metadata is not None else None
        fp = image_fingerprint
        if fp is None and image_metadata is not None:
            raw_fp = image_metadata.extra_attributes.get("content_hash")
            fp = str(raw_fp) if raw_fp else None

        with self.db.session_scope() as session:
            if width_snap is None or height_snap is None:
                img_row = session.get(ImageRecordModel, image_id)
                if img_row is not None:
                    width_snap = img_row.width
                    height_snap = img_row.height

            session.execute(
                delete(GeometryObjectModel).where(GeometryObjectModel.image_id == image_id)
            )
            for idx, geometry in enumerate(geometries):
                session.add(
                    self._to_orm(
                        image_id,
                        geometry,
                        sort_order=idx,
                        image_width_snapshot=width_snap,
                        image_height_snapshot=height_snap,
                        image_fingerprint=fp,
                    )
                )
        return list(geometries)

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def get_by_geometry_id(self, image_id: str, geometry_id: str) -> GeometryObject | None:
        """Retrieve a single GeometryObject by image_id and stable geometry_id."""
        with self.db.session_scope() as session:
            row = session.scalar(
                select(GeometryObjectModel).where(
                    GeometryObjectModel.image_id == image_id,
                    GeometryObjectModel.geometry_id == geometry_id,
                )
            )
            if row is None:
                return None
            return self._to_domain(row)

    def list_by_image(
        self,
        image_id: str,
        *,
        geometry_type: GeometryType | str | None = None,
    ) -> list[GeometryObject]:
        """Retrieve all geometry objects for `image_id` in deterministic order."""
        type_filter: str | None = None
        if isinstance(geometry_type, GeometryType):
            type_filter = geometry_type.value
        elif geometry_type is not None:
            type_filter = GeometryType(str(geometry_type)).value

        with self.db.session_scope() as session:
            stmt = select(GeometryObjectModel).where(GeometryObjectModel.image_id == image_id)
            if type_filter is not None:
                stmt = stmt.where(GeometryObjectModel.geometry_type == type_filter)
            stmt = stmt.order_by(GeometryObjectModel.sort_order.asc(), GeometryObjectModel.id.asc())
            rows = session.scalars(stmt).all()
            return [self._to_domain(r) for r in rows]

    # ------------------------------------------------------------------
    # Image Identity Validation
    # ------------------------------------------------------------------

    def validate_image_identity(
        self,
        current_image: ImageMetadata,
        *,
        current_fingerprint: str | None = None,
    ) -> ImageIdentityValidationResult:
        """Verify that `current_image` matches the stored image record and geometry snapshots."""
        fp_actual = current_fingerprint
        if fp_actual is None:
            raw_fp = current_image.extra_attributes.get("content_hash")
            fp_actual = str(raw_fp) if raw_fp else None

        with self.db.session_scope() as session:
            img_row = session.get(ImageRecordModel, current_image.image_id)
            if img_row is None:
                return ImageIdentityValidationResult(
                    status=ImageIdentityStatus.UNVERIFIABLE,
                    is_valid=False,
                    message=f"No persisted image record found for image_id '{current_image.image_id}'.",
                    actual_width=current_image.width,
                    actual_height=current_image.height,
                )

            if int(img_row.width) != int(current_image.width) or int(img_row.height) != int(current_image.height):
                return ImageIdentityValidationResult(
                    status=ImageIdentityStatus.DIMENSION_MISMATCH,
                    is_valid=False,
                    message=(
                        f"Image dimensions changed from {img_row.width}x{img_row.height} "
                        f"to {current_image.width}x{current_image.height}."
                    ),
                    expected_width=int(img_row.width),
                    expected_height=int(img_row.height),
                    actual_width=int(current_image.width),
                    actual_height=int(current_image.height),
                )

            # Check stored fingerprint from ImageRecordModel extra_attributes or geometry rows
            stored_fp: str | None = None
            try:
                img_extra = json.loads(img_row.extra_attributes_json or "{}")
                if isinstance(img_extra, dict) and img_extra.get("content_hash"):
                    stored_fp = str(img_extra["content_hash"])
            except json.JSONDecodeError:
                pass

            geom_rows = session.scalars(
                select(GeometryObjectModel).where(GeometryObjectModel.image_id == current_image.image_id)
            ).all()
            for grow in geom_rows:
                if (
                    grow.image_width_snapshot is not None
                    and grow.image_height_snapshot is not None
                    and (
                        int(grow.image_width_snapshot) != int(current_image.width)
                        or int(grow.image_height_snapshot) != int(current_image.height)
                    )
                ):
                    return ImageIdentityValidationResult(
                        status=ImageIdentityStatus.DIMENSION_MISMATCH,
                        is_valid=False,
                        message="Persisted geometry dimension snapshot does not match current image.",
                        expected_width=int(grow.image_width_snapshot),
                        expected_height=int(grow.image_height_snapshot),
                        actual_width=int(current_image.width),
                        actual_height=int(current_image.height),
                    )
                if stored_fp is None and grow.image_fingerprint:
                    stored_fp = grow.image_fingerprint

            if stored_fp is not None and fp_actual is not None and stored_fp != fp_actual:
                return ImageIdentityValidationResult(
                    status=ImageIdentityStatus.IMAGE_REPLACED,
                    is_valid=False,
                    message="Image content fingerprint mismatch; underlying image appears replaced.",
                    expected_width=int(img_row.width),
                    expected_height=int(img_row.height),
                    actual_width=int(current_image.width),
                    actual_height=int(current_image.height),
                )

            saved_path = img_row.file_path
            curr_path = str(current_image.file_path) if current_image.file_path is not None else None
            if saved_path and curr_path and saved_path != curr_path:
                return ImageIdentityValidationResult(
                    status=ImageIdentityStatus.VALID_MOVED_PATH,
                    is_valid=True,
                    message="Image file path changed, but image identity and dimensions match.",
                    expected_width=int(img_row.width),
                    expected_height=int(img_row.height),
                    actual_width=int(current_image.width),
                    actual_height=int(current_image.height),
                )

            return ImageIdentityValidationResult(
                status=ImageIdentityStatus.VALID_UNCHANGED,
                is_valid=True,
                message="Image identity verified.",
                expected_width=int(img_row.width),
                expected_height=int(img_row.height),
                actual_width=int(current_image.width),
                actual_height=int(current_image.height),
            )

    def load_for_image_verified(
        self,
        current_image: ImageMetadata,
        *,
        current_fingerprint: str | None = None,
    ) -> GeometryLoadResult:
        """Validate image identity before returning geometry and definitions; preserves stored rows on failure."""
        validation = self.validate_image_identity(
            current_image, current_fingerprint=current_fingerprint
        )
        if not validation.is_valid:
            return GeometryLoadResult(
                validation=validation, geometries=[], dimension_definitions=[], annotations=[]
            )
        geometries = self.list_by_image(current_image.image_id)
        definitions = self.list_dimension_definitions_by_image(current_image.image_id)
        annotations = self.list_annotations_by_image(current_image.image_id)
        return GeometryLoadResult(
            validation=validation,
            geometries=geometries,
            dimension_definitions=definitions,
            annotations=annotations,
        )

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    def update_geometry(self, image_id: str, geometry: GeometryObject) -> GeometryObject:
        """Update coordinates and all persisted properties of an existing geometry object."""
        data_dict = serialize_geometry_data(geometry)
        with self.db.session_scope() as session:
            row = session.scalar(
                select(GeometryObjectModel).where(
                    GeometryObjectModel.image_id == image_id,
                    GeometryObjectModel.geometry_id == geometry.geometry_id,
                )
            )
            if row is None:
                raise KeyError(
                    f"Geometry '{geometry.geometry_id}' not found for image '{image_id}'."
                )
            row.geometry_type = geometry.geometry_type.value
            row.label = geometry.label
            row.color = geometry.color
            row.is_visible = bool(geometry.visible)
            row.is_locked = bool(geometry.locked)
            row.geometry_data_json = json.dumps(data_dict)
            row.snap_metadata_json = json.dumps(geometry.snap_provenance or {})
            row.updated_at = datetime.now(timezone.utc)
        return geometry

    def update_fields(
        self,
        image_id: str,
        geometry_id: str,
        *,
        label: str | None = None,
        color: str | None = None,
        is_visible: bool | None = None,
        is_locked: bool | None = None,
        snap_provenance: dict[str, Any] | None = None,
    ) -> GeometryObject:
        """Update specific metadata fields of a persisted geometry object."""
        with self.db.session_scope() as session:
            row = session.scalar(
                select(GeometryObjectModel).where(
                    GeometryObjectModel.image_id == image_id,
                    GeometryObjectModel.geometry_id == geometry_id,
                )
            )
            if row is None:
                raise KeyError(f"Geometry '{geometry_id}' not found for image '{image_id}'.")
            if label is not None:
                row.label = str(label)
            if color is not None:
                row.color = str(color)
            if is_visible is not None:
                row.is_visible = bool(is_visible)
            if is_locked is not None:
                row.is_locked = bool(is_locked)
            if snap_provenance is not None:
                row.snap_metadata_json = json.dumps(snap_provenance)
            row.updated_at = datetime.now(timezone.utc)
            session.flush()
            return self._to_domain(row)

    # ------------------------------------------------------------------
    # Delete
    # ------------------------------------------------------------------

    def delete_geometry(self, image_id: str, geometry_id: str) -> bool:
        """Delete a single geometry object by image_id and geometry_id."""
        with self.db.session_scope() as session:
            row = session.scalar(
                select(GeometryObjectModel).where(
                    GeometryObjectModel.image_id == image_id,
                    GeometryObjectModel.geometry_id == geometry_id,
                )
            )
            if row is None:
                return False
            session.delete(row)
            return True

    def delete_all_for_image(self, image_id: str) -> int:
        """Explicitly delete all geometry objects associated with `image_id`."""
        with self.db.session_scope() as session:
            result = session.execute(
                delete(GeometryObjectModel).where(GeometryObjectModel.image_id == image_id)
            )
            return int(result.rowcount or 0)

    # ------------------------------------------------------------------
    # Dimension Definition Persistence & Atomic State Save
    # ------------------------------------------------------------------

    @staticmethod
    def _dim_to_orm(
        image_id: str,
        defn: GeometryDimensionDefinition,
        *,
        sort_order: int | None = None,
    ) -> GeometryDimensionModel:
        return GeometryDimensionModel(
            definition_id=defn.definition_id,
            image_id=image_id,
            dimension_type=defn.dimension_type.value,
            source_geometry_ids_json=json.dumps(list(defn.source_geometry_ids)),
            label=defn.label,
            is_visible=bool(defn.visible),
            sort_order=int(defn.sort_order if sort_order is None else sort_order),
            created_at=_ensure_utc(defn.created_at),
            updated_at=_ensure_utc(defn.updated_at),
        )

    @staticmethod
    def _dim_to_domain(row: GeometryDimensionModel) -> GeometryDimensionDefinition:
        try:
            dtype = GeometryDimensionType(row.dimension_type)
        except ValueError as exc:
            raise GeometrySerializationError(
                f"Unsupported dimension_type: {row.dimension_type!r}"
            ) from exc
        try:
            raw_ids = json.loads(row.source_geometry_ids_json or "[]")
        except json.JSONDecodeError as exc:
            raise GeometrySerializationError("Malformed source_geometry_ids_json.") from exc
        if not isinstance(raw_ids, list):
            raise GeometrySerializationError("source_geometry_ids_json must decode to a list.")
        return GeometryDimensionDefinition(
            definition_id=row.definition_id,
            dimension_type=dtype,
            source_geometry_ids=tuple(str(gid) for gid in raw_ids),
            label=row.label,
            visible=bool(row.is_visible),
            sort_order=int(row.sort_order),
            created_at=_ensure_utc(row.created_at),
            updated_at=_ensure_utc(row.updated_at),
        )

    def save_dimension_definition(
        self, image_id: str, definition: GeometryDimensionDefinition
    ) -> GeometryDimensionDefinition:
        """Persist a single GeometryDimensionDefinition for `image_id`."""
        with self.db.session_scope() as session:
            existing = session.scalar(
                select(GeometryDimensionModel).where(
                    GeometryDimensionModel.image_id == image_id,
                    GeometryDimensionModel.definition_id == definition.definition_id,
                )
            )
            if existing is not None:
                raise ValueError(
                    f"Duplicate definition_id '{definition.definition_id}' for image '{image_id}'."
                )
            session.add(self._dim_to_orm(image_id, definition))
        return definition

    def update_dimension_definition(
        self, image_id: str, definition: GeometryDimensionDefinition
    ) -> GeometryDimensionDefinition:
        """Update an existing persisted GeometryDimensionDefinition."""
        with self.db.session_scope() as session:
            row = session.scalar(
                select(GeometryDimensionModel).where(
                    GeometryDimensionModel.image_id == image_id,
                    GeometryDimensionModel.definition_id == definition.definition_id,
                )
            )
            if row is None:
                raise KeyError(
                    f"Dimension definition '{definition.definition_id}' not found for image '{image_id}'."
                )
            row.dimension_type = definition.dimension_type.value
            row.source_geometry_ids_json = json.dumps(list(definition.source_geometry_ids))
            row.label = definition.label
            row.is_visible = bool(definition.visible)
            row.sort_order = int(definition.sort_order)
            row.updated_at = datetime.now(timezone.utc)
        return definition

    def delete_dimension_definition(self, image_id: str, definition_id: str) -> bool:
        """Delete a single persisted GeometryDimensionDefinition."""
        with self.db.session_scope() as session:
            row = session.scalar(
                select(GeometryDimensionModel).where(
                    GeometryDimensionModel.image_id == image_id,
                    GeometryDimensionModel.definition_id == definition_id,
                )
            )
            if row is None:
                return False
            session.delete(row)
            return True

    def list_dimension_definitions_by_image(
        self, image_id: str
    ) -> list[GeometryDimensionDefinition]:
        """Load all persisted GeometryDimensionDefinitions for `image_id` in sort order."""
        with self.db.session_scope() as session:
            stmt = (
                select(GeometryDimensionModel)
                .where(GeometryDimensionModel.image_id == image_id)
                .order_by(GeometryDimensionModel.sort_order.asc(), GeometryDimensionModel.id.asc())
            )
            rows = session.scalars(stmt).all()
            return [self._dim_to_domain(r) for r in rows]

    def replace_dimension_definitions_for_image(
        self, image_id: str, definitions: list[GeometryDimensionDefinition]
    ) -> list[GeometryDimensionDefinition]:
        """Atomically replace all dimension definitions for `image_id`."""
        seen: set[str] = set()
        for d in definitions:
            if d.definition_id in seen:
                raise ValueError(f"Duplicate definition_id '{d.definition_id}' in batch.")
            seen.add(d.definition_id)
        with self.db.session_scope() as session:
            session.execute(
                delete(GeometryDimensionModel).where(GeometryDimensionModel.image_id == image_id)
            )
            for idx, defn in enumerate(definitions):
                session.add(self._dim_to_orm(image_id, defn, sort_order=idx))
        return list(definitions)

    @staticmethod
    def _ann_to_orm(image_id: str, ann: GeometryDimensionAnnotation) -> GeometryAnnotationModel:
        return GeometryAnnotationModel(
            annotation_id=ann.annotation_id,
            image_id=image_id,
            definition_id=ann.definition_id,
            offset_x=float(ann.offset_x),
            offset_y=float(ann.offset_y),
            text_offset_x=float(ann.text_offset_x),
            text_offset_y=float(ann.text_offset_y),
            leader_angle_deg=ann.leader_angle_deg,
            is_locked=bool(ann.locked),
            is_visible=bool(ann.visible),
            created_at=_ensure_utc(ann.created_at),
            updated_at=_ensure_utc(ann.updated_at),
        )

    @staticmethod
    def _ann_to_domain(row: GeometryAnnotationModel) -> GeometryDimensionAnnotation:
        return GeometryDimensionAnnotation(
            annotation_id=row.annotation_id,
            definition_id=row.definition_id,
            offset_x=float(row.offset_x),
            offset_y=float(row.offset_y),
            text_offset_x=float(row.text_offset_x),
            text_offset_y=float(row.text_offset_y),
            leader_angle_deg=float(row.leader_angle_deg) if row.leader_angle_deg is not None else None,
            locked=bool(row.is_locked),
            visible=bool(row.is_visible),
            created_at=_ensure_utc(row.created_at),
            updated_at=_ensure_utc(row.updated_at),
        )

    def list_annotations_by_image(self, image_id: str) -> list[GeometryDimensionAnnotation]:
        """Load all persisted GeometryDimensionAnnotations for `image_id`."""
        with self.db.session_scope() as session:
            stmt = (
                select(GeometryAnnotationModel)
                .where(GeometryAnnotationModel.image_id == image_id)
                .order_by(GeometryAnnotationModel.id.asc())
            )
            rows = session.scalars(stmt).all()
            return [self._ann_to_domain(r) for r in rows]

    def replace_image_geometry_state(
        self,
        image_id: str,
        geometries: list[GeometryObject],
        dimension_definitions: list[GeometryDimensionDefinition],
        annotations: list[GeometryDimensionAnnotation] | None = None,
        *,
        image_metadata: ImageMetadata | None = None,
        image_fingerprint: str | None = None,
    ) -> None:
        """Atomically persist geometry objects, dimension definitions, and annotations in one transaction."""
        seen_geoms: set[str] = set()
        for g in geometries:
            if g.geometry_id in seen_geoms:
                raise ValueError(f"Duplicate geometry_id '{g.geometry_id}' in collection.")
            seen_geoms.add(g.geometry_id)

        seen_defs: set[str] = set()
        for d in dimension_definitions:
            if d.definition_id in seen_defs:
                raise ValueError(f"Duplicate definition_id '{d.definition_id}' in collection.")
            seen_defs.add(d.definition_id)

        ann_list = list(annotations or ())
        seen_anns: set[str] = set()
        seen_ann_defs: set[str] = set()
        for a in ann_list:
            if a.annotation_id in seen_anns:
                raise ValueError(f"Duplicate annotation_id '{a.annotation_id}' in collection.")
            if a.definition_id in seen_ann_defs:
                raise ValueError(f"Duplicate annotation for definition_id '{a.definition_id}'.")
            if a.definition_id not in seen_defs:
                raise KeyError(
                    f"Annotation '{a.annotation_id}' references unknown definition_id '{a.definition_id}'."
                )
            seen_anns.add(a.annotation_id)
            seen_ann_defs.add(a.definition_id)

        width_snap = int(image_metadata.width) if image_metadata is not None else None
        height_snap = int(image_metadata.height) if image_metadata is not None else None
        fp = image_fingerprint
        if fp is None and image_metadata is not None:
            raw_fp = image_metadata.extra_attributes.get("content_hash")
            fp = str(raw_fp) if raw_fp else None

        with self.db.session_scope() as session:
            if width_snap is None or height_snap is None:
                img_row = session.get(ImageRecordModel, image_id)
                if img_row is not None:
                    width_snap = img_row.width
                    height_snap = img_row.height

            session.execute(
                delete(GeometryObjectModel).where(GeometryObjectModel.image_id == image_id)
            )
            session.execute(
                delete(GeometryDimensionModel).where(GeometryDimensionModel.image_id == image_id)
            )
            session.execute(
                delete(GeometryAnnotationModel).where(GeometryAnnotationModel.image_id == image_id)
            )
            for idx, geometry in enumerate(geometries):
                session.add(
                    self._to_orm(
                        image_id,
                        geometry,
                        sort_order=idx,
                        image_width_snapshot=width_snap,
                        image_height_snapshot=height_snap,
                        image_fingerprint=fp,
                    )
                )
            for idx, defn in enumerate(dimension_definitions):
                session.add(self._dim_to_orm(image_id, defn, sort_order=idx))
            for ann in ann_list:
                session.add(self._ann_to_orm(image_id, ann))
