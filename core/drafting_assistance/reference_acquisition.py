"""Read-only Reference Acquisition Domain for Geometry-Aware Measurements (Phase 6.5.2).

Provides a Qt-free, read-only domain representation and acquisition workflow for
geometric references derived from existing Geometry Overlay objects. Reuses
``ObjectSnapEngine`` and ``SnapResolver`` without duplicating geometry math,
enforces source-image identity, and produces deep-copied, serialization-safe
reference snapshots that remain valid if the source geometry is later modified
or deleted.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
import math
from typing import Any, Callable, Collection, Mapping, Sequence
from uuid import uuid4

from core.drafting_assistance.snap_engine import (
    ObjectSnapEngine,
    _rect_corners,
    _rect_edges,
)
from core.drafting_assistance.snap_models import SnapCandidate, SnapMode, SnapResult
from core.drafting_assistance.snap_settings import SnapSettings
from core.geometry_overlay.geometry_models import (
    CircleGeometry,
    GeometryObject,
    GeometryType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from core.measurement.geometry import euclidean_distance, point_to_segment_distance
from database.geometry_repository import (
    deserialize_geometry_object,
    serialize_geometry_data,
)

_FEATURE_TOLERANCE_PX = 1e-5
_DEGENERATE_EPS = 1e-9


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _new_reference_id() -> str:
    return f"GREF-{uuid4().hex[:8].upper()}"


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _parse_iso_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return _ensure_utc(value)
    if isinstance(value, str) and value.strip():
        dt = datetime.fromisoformat(value)
        return _ensure_utc(dt)
    return _utc_now()


class GeometryReferenceError(ValueError):
    """Base error raised when a geometric reference cannot be accessed or acquired."""


class GeometryReferenceImageError(GeometryReferenceError):
    """Raised when an operation violates active source-image identity or lifecycle."""


class GeometryReferenceIdentityError(GeometryReferenceError):
    """Raised when a referenced geometry ID, type, or feature coordinate mismatches."""


class GeometryReferenceEligibilityError(GeometryReferenceError):
    """Raised when a geometry/snap-mode combination or candidate metadata is ineligible."""


# Explicit eligibility matrix grounded in ObjectSnapEngine.generate_candidates()
SUPPORTED_GEOMETRY_SNAP_MODES: Mapping[GeometryType, frozenset[SnapMode]] = {
    GeometryType.POINT: frozenset({SnapMode.ENDPOINT, SnapMode.NEAREST}),
    GeometryType.LINE: frozenset(
        {
            SnapMode.ENDPOINT,
            SnapMode.MIDPOINT,
            SnapMode.PERPENDICULAR,
            SnapMode.INTERSECTION,
            SnapMode.NEAREST,
        }
    ),
    GeometryType.CIRCLE: frozenset(
        {
            SnapMode.CENTER,
            SnapMode.QUADRANT,
            SnapMode.PERPENDICULAR,
            SnapMode.TANGENT,
            SnapMode.INTERSECTION,
            SnapMode.NEAREST,
        }
    ),
    GeometryType.RECTANGLE: frozenset(
        {
            SnapMode.ENDPOINT,
            SnapMode.MIDPOINT,
            SnapMode.CENTER,
            SnapMode.PERPENDICULAR,
            SnapMode.INTERSECTION,
            SnapMode.NEAREST,
        }
    ),
}

UNSUPPORTED_GEOMETRY_SNAP_MODES: Mapping[GeometryType, frozenset[SnapMode]] = {
    gtype: frozenset(mode for mode in SnapMode if mode not in supported)
    for gtype, supported in SUPPORTED_GEOMETRY_SNAP_MODES.items()
}


def is_geometry_snap_mode_supported(
    geometry_type: GeometryType | str,
    snap_mode: SnapMode | str,
) -> bool:
    """Return True if ``(geometry_type, snap_mode)`` is supported by ObjectSnapEngine."""
    try:
        gtype = (
            geometry_type
            if isinstance(geometry_type, GeometryType)
            else GeometryType(str(geometry_type))
        )
        smode = snap_mode if isinstance(snap_mode, SnapMode) else SnapMode(str(snap_mode))
    except ValueError:
        return False
    return smode in SUPPORTED_GEOMETRY_SNAP_MODES.get(gtype, frozenset())


def _validate_finite_point(pt: Point2D, field_name: str) -> Point2D:
    if not isinstance(pt, Point2D):
        raise GeometryReferenceError(f"{field_name} must be a Point2D instance.")
    x = float(pt.x)
    y = float(pt.y)
    if not (math.isfinite(x) and math.isfinite(y)):
        raise GeometryReferenceError(f"{field_name} coordinates must be finite.")
    return Point2D(x, y)


def _point_lies_on_geometry_boundary(pt: Point2D, geom: GeometryObject) -> bool:
    """Return True if ``pt`` lies on the curve/segment boundary of ``geom``."""
    if isinstance(geom, PointGeometry):
        return euclidean_distance(pt, geom.position) <= _FEATURE_TOLERANCE_PX
    if isinstance(geom, LineGeometry):
        if euclidean_distance(geom.start, geom.end) <= _DEGENERATE_EPS:
            return False
        return point_to_segment_distance(pt, geom.start, geom.end) <= _FEATURE_TOLERANCE_PX
    if isinstance(geom, CircleGeometry):
        if geom.radius <= _DEGENERATE_EPS:
            return False
        return abs(euclidean_distance(pt, geom.center) - geom.radius) <= _FEATURE_TOLERANCE_PX
    if isinstance(geom, RectangleGeometry):
        if geom.width <= _DEGENERATE_EPS and geom.height <= _DEGENERATE_EPS:
            return False
        return (
            min(point_to_segment_distance(pt, ea, eb) for ea, eb in _rect_edges(geom))
            <= _FEATURE_TOLERANCE_PX
        )
    return False


def validate_candidate_against_geometry(
    candidate: SnapCandidate,
    source_geometry: GeometryObject,
    *,
    visible_geometries_by_id: Mapping[str, GeometryObject] | None = None,
) -> GeometryObject | None:
    """Validate a ``SnapCandidate`` against its originating ``GeometryObject``.

    Returns the secondary ``GeometryObject`` when ``candidate.snap_mode`` is
    ``SnapMode.INTERSECTION``, or ``None`` for single-geometry snap modes.
    Raises ``GeometryReferenceIdentityError`` or ``GeometryReferenceEligibilityError``
    on any mismatch or invalid metadata.
    """
    if not isinstance(candidate, SnapCandidate):
        raise GeometryReferenceEligibilityError("candidate must be a SnapCandidate instance.")
    if not isinstance(source_geometry, GeometryObject):
        raise GeometryReferenceIdentityError("source_geometry must be a GeometryObject instance.")

    if candidate.geometry_id != source_geometry.geometry_id:
        raise GeometryReferenceIdentityError(
            f"Candidate geometry_id {candidate.geometry_id!r} does not match "
            f"source geometry_id {source_geometry.geometry_id!r}."
        )
    if not source_geometry.visible:
        raise GeometryReferenceEligibilityError(
            f"Geometry {source_geometry.geometry_id!r} is hidden and not eligible for reference acquisition."
        )
    if candidate.source_geometry_type != source_geometry.geometry_type:
        raise GeometryReferenceIdentityError(
            f"Candidate source_geometry_type {candidate.source_geometry_type.value!r} "
            f"mismatches actual geometry_type {source_geometry.geometry_type.value!r} "
            f"for {source_geometry.geometry_id!r}."
        )

    gtype = source_geometry.geometry_type
    mode = candidate.snap_mode
    if not is_geometry_snap_mode_supported(gtype, mode):
        raise GeometryReferenceEligibilityError(
            f"Snap mode {mode.value!r} is not supported for geometry type {gtype.value!r}."
        )

    pos = candidate.position
    meta = candidate.metadata

    if isinstance(source_geometry, PointGeometry):
        # Only ENDPOINT is supported for PointGeometry
        sub = meta.get("sub", "point")
        if sub != "point":
            raise GeometryReferenceEligibilityError(
                f"Invalid PointGeometry endpoint metadata sub={sub!r}; expected 'point'."
            )
        if euclidean_distance(pos, source_geometry.position) > _FEATURE_TOLERANCE_PX:
            raise GeometryReferenceIdentityError(
                f"Candidate position {pos} does not match PointGeometry {source_geometry.geometry_id!r} "
                f"position {source_geometry.position}."
            )
        return None

    if isinstance(source_geometry, LineGeometry):
        seg_len = euclidean_distance(source_geometry.start, source_geometry.end)
        if mode == SnapMode.ENDPOINT:
            sub = meta.get("sub")
            if sub is not None and sub not in ("start", "end"):
                raise GeometryReferenceEligibilityError(
                    f"Invalid LineGeometry endpoint metadata sub={sub!r}; expected 'start' or 'end'."
                )
            if sub == "start":
                if euclidean_distance(pos, source_geometry.start) > _FEATURE_TOLERANCE_PX:
                    raise GeometryReferenceIdentityError(
                        "Candidate position does not match LineGeometry start point."
                    )
            elif sub == "end":
                if euclidean_distance(pos, source_geometry.end) > _FEATURE_TOLERANCE_PX:
                    raise GeometryReferenceIdentityError(
                        "Candidate position does not match LineGeometry end point."
                    )
            else:
                if (
                    min(
                        euclidean_distance(pos, source_geometry.start),
                        euclidean_distance(pos, source_geometry.end),
                    )
                    > _FEATURE_TOLERANCE_PX
                ):
                    raise GeometryReferenceIdentityError(
                        "Candidate position does not match either LineGeometry endpoint."
                    )
            return None

        if mode == SnapMode.MIDPOINT:
            mid = Point2D(
                (source_geometry.start.x + source_geometry.end.x) * 0.5,
                (source_geometry.start.y + source_geometry.end.y) * 0.5,
            )
            if euclidean_distance(pos, mid) > _FEATURE_TOLERANCE_PX:
                raise GeometryReferenceIdentityError(
                    "Candidate position does not match LineGeometry midpoint."
                )
            return None

        if seg_len <= _DEGENERATE_EPS:
            raise GeometryReferenceEligibilityError(
                f"Degenerate LineGeometry {source_geometry.geometry_id!r} cannot provide {mode.value!r}."
            )
        if point_to_segment_distance(pos, source_geometry.start, source_geometry.end) > _FEATURE_TOLERANCE_PX:
            raise GeometryReferenceIdentityError(
                f"Candidate position {pos} does not lie on LineGeometry {source_geometry.geometry_id!r}."
            )

    elif isinstance(source_geometry, CircleGeometry):
        if mode == SnapMode.CENTER:
            if euclidean_distance(pos, source_geometry.center) > _FEATURE_TOLERANCE_PX:
                raise GeometryReferenceIdentityError(
                    f"Candidate position {pos} does not match CircleGeometry center {source_geometry.center}."
                )
            return None

        if source_geometry.radius <= _DEGENERATE_EPS:
            raise GeometryReferenceEligibilityError(
                f"Degenerate CircleGeometry {source_geometry.geometry_id!r} (radius={source_geometry.radius}) "
                f"cannot provide {mode.value!r}."
            )

        if mode == SnapMode.QUADRANT:
            if "angle_deg" not in meta:
                raise GeometryReferenceEligibilityError(
                    "CircleGeometry QUADRANT candidate requires 'angle_deg' metadata."
                )
            raw_deg = meta["angle_deg"]
            if isinstance(raw_deg, bool) or not isinstance(raw_deg, (int, float)):
                raise GeometryReferenceEligibilityError(
                    f"Invalid QUADRANT angle_deg metadata: {raw_deg!r}."
                )
            deg = int(raw_deg)
            if deg != raw_deg or deg not in (0, 90, 180, 270):
                raise GeometryReferenceEligibilityError(
                    f"QUADRANT angle_deg must be one of (0, 90, 180, 270), got {raw_deg!r}."
                )
            cx, cy, r = source_geometry.center.x, source_geometry.center.y, source_geometry.radius
            quadrant_map = {
                0: Point2D(cx + r, cy),
                90: Point2D(cx, cy + r),
                180: Point2D(cx - r, cy),
                270: Point2D(cx, cy - r),
            }
            if euclidean_distance(pos, quadrant_map[deg]) > _FEATURE_TOLERANCE_PX:
                raise GeometryReferenceIdentityError(
                    f"Candidate position {pos} does not match {deg}° quadrant of CircleGeometry."
                )
            return None

        if abs(euclidean_distance(pos, source_geometry.center) - source_geometry.radius) > _FEATURE_TOLERANCE_PX:
            raise GeometryReferenceIdentityError(
                f"Candidate position {pos} does not lie on circumference of CircleGeometry {source_geometry.geometry_id!r}."
            )

    elif isinstance(source_geometry, RectangleGeometry):
        corners = _rect_corners(source_geometry)
        edges = _rect_edges(source_geometry)
        if mode == SnapMode.CENTER:
            if euclidean_distance(pos, source_geometry.center) > _FEATURE_TOLERANCE_PX:
                raise GeometryReferenceIdentityError(
                    "Candidate position does not match RectangleGeometry center."
                )
            return None

        if mode == SnapMode.ENDPOINT:
            if "corner" in meta:
                c_idx = meta["corner"]
                if isinstance(c_idx, bool) or not isinstance(c_idx, int) or not (0 <= c_idx <= 3):
                    raise GeometryReferenceEligibilityError(
                        f"RectangleGeometry ENDPOINT corner index must be 0..3, got {c_idx!r}."
                    )
                if euclidean_distance(pos, corners[c_idx]) > _FEATURE_TOLERANCE_PX:
                    raise GeometryReferenceIdentityError(
                        f"Candidate position does not match corner {c_idx} of RectangleGeometry."
                    )
            else:
                if min(euclidean_distance(pos, c) for c in corners) > _FEATURE_TOLERANCE_PX:
                    raise GeometryReferenceIdentityError(
                        "Candidate position does not match any RectangleGeometry corner."
                    )
            return None

        if mode == SnapMode.MIDPOINT:
            if "edge" in meta:
                e_idx = meta["edge"]
                if isinstance(e_idx, bool) or not isinstance(e_idx, int) or not (0 <= e_idx <= 3):
                    raise GeometryReferenceEligibilityError(
                        f"RectangleGeometry MIDPOINT edge index must be 0..3, got {e_idx!r}."
                    )
                ea, eb = edges[e_idx]
                mid = Point2D((ea.x + eb.x) * 0.5, (ea.y + eb.y) * 0.5)
                if euclidean_distance(pos, mid) > _FEATURE_TOLERANCE_PX:
                    raise GeometryReferenceIdentityError(
                        f"Candidate position does not match midpoint of edge {e_idx} of RectangleGeometry."
                    )
            else:
                mids = [
                    Point2D((ea.x + eb.x) * 0.5, (ea.y + eb.y) * 0.5)
                    for ea, eb in edges
                ]
                if min(euclidean_distance(pos, m) for m in mids) > _FEATURE_TOLERANCE_PX:
                    raise GeometryReferenceIdentityError(
                        "Candidate position does not match any RectangleGeometry edge midpoint."
                    )
            return None

        if mode == SnapMode.PERPENDICULAR and "edge" in meta:
            e_idx = meta["edge"]
            if isinstance(e_idx, bool) or not isinstance(e_idx, int) or not (0 <= e_idx <= 3):
                raise GeometryReferenceEligibilityError(
                    f"RectangleGeometry PERPENDICULAR edge index must be 0..3, got {e_idx!r}."
                )
            ea, eb = edges[e_idx]
            if euclidean_distance(ea, eb) <= _DEGENERATE_EPS:
                raise GeometryReferenceEligibilityError(
                    f"RectangleGeometry edge {e_idx} is degenerate."
                )
            if point_to_segment_distance(pos, ea, eb) > _FEATURE_TOLERANCE_PX:
                raise GeometryReferenceIdentityError(
                    f"Candidate position does not lie on edge {e_idx} of RectangleGeometry."
                )
            return None

        if not _point_lies_on_geometry_boundary(pos, source_geometry):
            raise GeometryReferenceIdentityError(
                f"Candidate position {pos} does not lie on perimeter of RectangleGeometry {source_geometry.geometry_id!r}."
            )

    if mode == SnapMode.INTERSECTION:
        other_id = meta.get("other_geometry_id")
        if not isinstance(other_id, str) or not other_id.strip():
            raise GeometryReferenceEligibilityError(
                "INTERSECTION candidate requires non-empty 'other_geometry_id' metadata."
            )
        if other_id == source_geometry.geometry_id:
            raise GeometryReferenceEligibilityError(
                "INTERSECTION 'other_geometry_id' must be distinct from primary geometry_id."
            )
        if visible_geometries_by_id is None or other_id not in visible_geometries_by_id:
            raise GeometryReferenceIdentityError(
                f"Secondary intersecting geometry {other_id!r} not found in active visible geometries."
            )
        other_geom = visible_geometries_by_id[other_id]
        if not other_geom.visible:
            raise GeometryReferenceEligibilityError(
                f"Secondary intersecting geometry {other_id!r} is hidden."
            )
        if not is_geometry_snap_mode_supported(other_geom.geometry_type, SnapMode.INTERSECTION):
            raise GeometryReferenceEligibilityError(
                f"Secondary geometry {other_id!r} of type {other_geom.geometry_type.value!r} "
                "cannot participate in INTERSECTION."
            )
        if not _point_lies_on_geometry_boundary(pos, other_geom):
            raise GeometryReferenceIdentityError(
                f"Candidate intersection {pos} does not lie on secondary geometry {other_id!r}."
            )
        return other_geom

    return None


@dataclass(frozen=True)
class GeometryObjectSnapshot:
    """Immutable, serialization-safe snapshot of a single GeometryObject's state."""

    geometry_id: str
    image_id: str
    geometry_type: GeometryType
    _geometry_data_json: str = field(repr=False)
    label: str = ""
    color: str = "#38BDF8"
    locked: bool = False
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if not isinstance(self.geometry_id, str) or not self.geometry_id.strip():
            raise GeometryReferenceIdentityError("GeometryObjectSnapshot requires non-empty geometry_id.")
        if not isinstance(self.image_id, str) or not self.image_id.strip():
            raise GeometryReferenceImageError("GeometryObjectSnapshot requires non-empty image_id.")
        gtype = (
            self.geometry_type
            if isinstance(self.geometry_type, GeometryType)
            else GeometryType(str(self.geometry_type))
        )
        object.__setattr__(self, "geometry_type", gtype)
        object.__setattr__(self, "label", str(self.label))
        object.__setattr__(self, "color", str(self.color))
        object.__setattr__(self, "locked", bool(self.locked))
        object.__setattr__(self, "created_at", _ensure_utc(self.created_at))
        object.__setattr__(self, "updated_at", _ensure_utc(self.updated_at))
        # Validate that _geometry_data_json is valid JSON representing this geometry_type
        deserialize_geometry_object(
            geometry_id=self.geometry_id,
            geometry_type=gtype.value,
            geometry_data=self._geometry_data_json,
            label=self.label,
            color=self.color,
            visible=True,
            locked=self.locked,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @property
    def geometry_data(self) -> dict[str, Any]:
        """Return a fresh deep-copied dictionary of the original geometry definition."""
        return json.loads(self._geometry_data_json)

    @property
    def original_geometry_definition(self) -> dict[str, Any]:
        """Return a fresh deep-copied dictionary of the original geometry definition."""
        return json.loads(self._geometry_data_json)

    @classmethod
    def from_geometry(cls, geometry: GeometryObject, *, image_id: str) -> GeometryObjectSnapshot:
        """Create an immutable snapshot from a domain ``GeometryObject``."""
        if not isinstance(geometry, GeometryObject):
            raise GeometryReferenceIdentityError("Expected a GeometryObject instance.")
        if not isinstance(image_id, str) or not image_id.strip():
            raise GeometryReferenceImageError("image_id must be a non-empty string.")
        data_dict = serialize_geometry_data(geometry)
        return cls(
            geometry_id=geometry.geometry_id,
            image_id=image_id,
            geometry_type=geometry.geometry_type,
            _geometry_data_json=json.dumps(data_dict, sort_keys=True),
            label=geometry.label,
            color=geometry.color,
            locked=bool(geometry.locked),
            created_at=_ensure_utc(geometry.created_at),
            updated_at=_ensure_utc(geometry.updated_at),
        )

    def to_geometry_object(self) -> GeometryObject:
        """Reconstruct a fresh detached ``GeometryObject`` from this snapshot."""
        return deserialize_geometry_object(
            geometry_id=self.geometry_id,
            geometry_type=self.geometry_type.value,
            geometry_data=self._geometry_data_json,
            label=self.label,
            color=self.color,
            visible=True,
            locked=self.locked,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-safe dictionary."""
        return {
            "geometry_id": self.geometry_id,
            "image_id": self.image_id,
            "geometry_type": self.geometry_type.value,
            "geometry_data": self.geometry_data,
            "label": self.label,
            "color": self.color,
            "locked": self.locked,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> GeometryObjectSnapshot:
        """Deserialize from a dictionary."""
        if not isinstance(data, Mapping):
            raise GeometryReferenceError("GeometryObjectSnapshot data must be a mapping.")
        try:
            raw_geom_data = data["geometry_data"]
            geom_json = (
                raw_geom_data
                if isinstance(raw_geom_data, str)
                else json.dumps(raw_geom_data, sort_keys=True)
            )
            return cls(
                geometry_id=str(data["geometry_id"]),
                image_id=str(data["image_id"]),
                geometry_type=GeometryType(str(data["geometry_type"])),
                _geometry_data_json=geom_json,
                label=str(data.get("label", "")),
                color=str(data.get("color", "#38BDF8")),
                locked=bool(data.get("locked", False)),
                created_at=_parse_iso_datetime(data.get("created_at")),
                updated_at=_parse_iso_datetime(data.get("updated_at")),
            )
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, GeometryReferenceError):
                raise
            raise GeometryReferenceError(f"Invalid GeometryObjectSnapshot payload: {exc}") from exc


@dataclass(frozen=True)
class GeometryReferenceSnapshot:
    """Serialization-safe, immutable snapshot of an acquired geometric reference.

    Preserves reference ID, source geometry ID, source image ID, geometry type,
    original geometry definition, acquired snap mode, acquired source-image
    coordinate, candidate metadata, and acquisition provenance independently of
    any subsequent modification or deletion of the original GeometryObject.
    """

    reference_id: str
    source_geometry_id: str
    source_image_id: str
    geometry_type: GeometryType
    snap_mode: SnapMode
    acquired_point: Point2D
    source_geometry_snapshot: GeometryObjectSnapshot
    secondary_geometry_snapshot: GeometryObjectSnapshot | None = None
    _metadata_json: str = field(default="{}", repr=False)
    _provenance_json: str = field(default="{}", repr=False)
    acquired_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if not isinstance(self.reference_id, str) or not self.reference_id.strip():
            raise GeometryReferenceIdentityError("reference_id must be a non-empty string.")
        if not isinstance(self.source_geometry_id, str) or not self.source_geometry_id.strip():
            raise GeometryReferenceIdentityError("source_geometry_id must be a non-empty string.")
        if not isinstance(self.source_image_id, str) or not self.source_image_id.strip():
            raise GeometryReferenceImageError("source_image_id must be a non-empty string.")

        gtype = (
            self.geometry_type
            if isinstance(self.geometry_type, GeometryType)
            else GeometryType(str(self.geometry_type))
        )
        smode = (
            self.snap_mode
            if isinstance(self.snap_mode, SnapMode)
            else SnapMode(str(self.snap_mode))
        )
        if not is_geometry_snap_mode_supported(gtype, smode):
            raise GeometryReferenceEligibilityError(
                f"Unsupported geometry/snap combination: ({gtype.value}, {smode.value})."
            )
        pt = _validate_finite_point(self.acquired_point, "acquired_point")

        if not isinstance(self.source_geometry_snapshot, GeometryObjectSnapshot):
            raise GeometryReferenceIdentityError(
                "source_geometry_snapshot must be a GeometryObjectSnapshot."
            )
        if self.source_geometry_snapshot.geometry_id != self.source_geometry_id:
            raise GeometryReferenceIdentityError(
                "source_geometry_snapshot.geometry_id mismatches source_geometry_id."
            )
        if self.source_geometry_snapshot.image_id != self.source_image_id:
            raise GeometryReferenceImageError(
                "source_geometry_snapshot.image_id mismatches source_image_id."
            )
        if self.source_geometry_snapshot.geometry_type != gtype:
            raise GeometryReferenceIdentityError(
                "source_geometry_snapshot.geometry_type mismatches geometry_type."
            )

        if self.secondary_geometry_snapshot is not None:
            if not isinstance(self.secondary_geometry_snapshot, GeometryObjectSnapshot):
                raise GeometryReferenceIdentityError(
                    "secondary_geometry_snapshot must be a GeometryObjectSnapshot or None."
                )
            if self.secondary_geometry_snapshot.image_id != self.source_image_id:
                raise GeometryReferenceImageError(
                    "secondary_geometry_snapshot.image_id mismatches source_image_id."
                )
        elif smode == SnapMode.INTERSECTION:
            raise GeometryReferenceEligibilityError(
                "INTERSECTION reference snapshot requires secondary_geometry_snapshot."
            )

        object.__setattr__(self, "geometry_type", gtype)
        object.__setattr__(self, "snap_mode", smode)
        object.__setattr__(self, "acquired_point", pt)
        object.__setattr__(self, "acquired_at", _ensure_utc(self.acquired_at))

    @property
    def geometry_id(self) -> str:
        """Alias for ``source_geometry_id``."""
        return self.source_geometry_id

    @property
    def image_id(self) -> str:
        """Alias for ``source_image_id``."""
        return self.source_image_id

    @property
    def coordinate(self) -> Point2D:
        """Alias for ``acquired_point`` in source-image space."""
        return self.acquired_point

    @property
    def secondary_geometry_id(self) -> str | None:
        """Return secondary geometry ID for INTERSECTION references, else None."""
        if self.secondary_geometry_snapshot is not None:
            return self.secondary_geometry_snapshot.geometry_id
        return None

    @property
    def original_geometry_definition(self) -> dict[str, Any]:
        """Return a fresh deep copy of the original source geometry definition."""
        return self.source_geometry_snapshot.geometry_data

    @property
    def metadata(self) -> dict[str, Any]:
        """Return a fresh deep copy of the reference candidate metadata."""
        return json.loads(self._metadata_json)

    @property
    def provenance(self) -> dict[str, Any]:
        """Return a fresh deep copy of the acquisition provenance metadata."""
        return json.loads(self._provenance_json)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the reference snapshot into a JSON-safe dictionary."""
        return {
            "version": 1,
            "reference_id": self.reference_id,
            "source_geometry_id": self.source_geometry_id,
            "source_image_id": self.source_image_id,
            "geometry_type": self.geometry_type.value,
            "snap_mode": self.snap_mode.value,
            "acquired_point": {
                "x": float(self.acquired_point.x),
                "y": float(self.acquired_point.y),
            },
            "original_geometry_definition": self.original_geometry_definition,
            "source_geometry_snapshot": self.source_geometry_snapshot.to_dict(),
            "secondary_geometry_snapshot": (
                self.secondary_geometry_snapshot.to_dict()
                if self.secondary_geometry_snapshot is not None
                else None
            ),
            "metadata": self.metadata,
            "provenance": self.provenance,
            "acquired_at": self.acquired_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> GeometryReferenceSnapshot:
        """Deserialize a ``GeometryReferenceSnapshot`` from a dictionary."""
        if not isinstance(data, Mapping):
            raise GeometryReferenceError("GeometryReferenceSnapshot payload must be a mapping.")
        try:
            raw_pt = data["acquired_point"]
            pt = Point2D(float(raw_pt["x"]), float(raw_pt["y"]))
            src_snap = GeometryObjectSnapshot.from_dict(data["source_geometry_snapshot"])
            sec_raw = data.get("secondary_geometry_snapshot")
            sec_snap = (
                GeometryObjectSnapshot.from_dict(sec_raw)
                if isinstance(sec_raw, Mapping)
                else None
            )
            meta_raw = data.get("metadata") or {}
            prov_raw = data.get("provenance") or {}
            if not isinstance(meta_raw, Mapping) or not isinstance(prov_raw, Mapping):
                raise GeometryReferenceError("metadata and provenance must be mappings.")

            # Validate reconstructed geometry against candidate rules
            reconstructed_src = src_snap.to_geometry_object()
            vis_map: dict[str, GeometryObject] = {reconstructed_src.geometry_id: reconstructed_src}
            if sec_snap is not None:
                reconstructed_sec = sec_snap.to_geometry_object()
                vis_map[reconstructed_sec.geometry_id] = reconstructed_sec

            gtype = GeometryType(str(data["geometry_type"]))
            smode = SnapMode(str(data["snap_mode"]))
            cand = SnapCandidate(
                position=pt,
                snap_mode=smode,
                geometry_id=str(data["source_geometry_id"]),
                distance_px=0.0,
                source_geometry_type=gtype,
                metadata=dict(meta_raw),
            )
            validate_candidate_against_geometry(
                cand,
                reconstructed_src,
                visible_geometries_by_id=vis_map,
            )

            return cls(
                reference_id=str(data["reference_id"]),
                source_geometry_id=str(data["source_geometry_id"]),
                source_image_id=str(data["source_image_id"]),
                geometry_type=gtype,
                snap_mode=smode,
                acquired_point=pt,
                source_geometry_snapshot=src_snap,
                secondary_geometry_snapshot=sec_snap,
                _metadata_json=json.dumps(dict(meta_raw), sort_keys=True),
                _provenance_json=json.dumps(dict(prov_raw), sort_keys=True),
                acquired_at=_parse_iso_datetime(data.get("acquired_at")),
            )
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, GeometryReferenceError):
                raise
            raise GeometryReferenceError(f"Invalid GeometryReferenceSnapshot payload: {exc}") from exc


@dataclass(frozen=True)
class AcquiredGeometryReference:
    """Domain representation of a geometric reference acquired for a measurement."""

    snapshot: GeometryReferenceSnapshot

    @property
    def reference_id(self) -> str:
        return self.snapshot.reference_id

    @property
    def source_geometry_id(self) -> str:
        return self.snapshot.source_geometry_id

    @property
    def geometry_id(self) -> str:
        return self.snapshot.source_geometry_id

    @property
    def source_image_id(self) -> str:
        return self.snapshot.source_image_id

    @property
    def image_id(self) -> str:
        return self.snapshot.source_image_id

    @property
    def geometry_type(self) -> GeometryType:
        return self.snapshot.geometry_type

    @property
    def snap_mode(self) -> SnapMode:
        return self.snapshot.snap_mode

    @property
    def acquired_point(self) -> Point2D:
        return self.snapshot.acquired_point

    @property
    def coordinate(self) -> Point2D:
        return self.snapshot.acquired_point

    @property
    def position(self) -> Point2D:
        return self.snapshot.acquired_point

    @property
    def original_geometry_definition(self) -> dict[str, Any]:
        return self.snapshot.original_geometry_definition

    @property
    def source_geometry_snapshot(self) -> GeometryObjectSnapshot:
        return self.snapshot.source_geometry_snapshot

    @property
    def secondary_geometry_id(self) -> str | None:
        return self.snapshot.secondary_geometry_id

    @property
    def secondary_geometry_snapshot(self) -> GeometryObjectSnapshot | None:
        return self.snapshot.secondary_geometry_snapshot

    @property
    def metadata(self) -> dict[str, Any]:
        return self.snapshot.metadata

    @property
    def provenance(self) -> dict[str, Any]:
        return self.snapshot.provenance

    @property
    def acquired_at(self) -> datetime:
        return self.snapshot.acquired_at

    def to_snapshot(self) -> GeometryReferenceSnapshot:
        """Return the immutable ``GeometryReferenceSnapshot``."""
        return self.snapshot

    def to_dict(self) -> dict[str, Any]:
        """Serialize into a JSON-safe dictionary."""
        return self.snapshot.to_dict()

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AcquiredGeometryReference:
        """Deserialize from a dictionary."""
        return cls(snapshot=GeometryReferenceSnapshot.from_dict(data))


def list_eligible_reference_geometries(
    geometries: Sequence[GeometryObject],
    *,
    exclude_locked: bool = False,
    excluded_geometry_ids: Collection[str] = (),
) -> tuple[GeometryObject, ...]:
    """Return an immutable tuple of deep-copied eligible reference geometries.

    - Excludes hidden geometries (``visible=False``).
    - Keeps locked geometries eligible by default (``exclude_locked=False``).
    - Never exposes mutable internal geometry objects or collections.
    """
    excluded = set(excluded_geometry_ids)
    eligible: list[GeometryObject] = []
    for geom in geometries:
        if not geom.visible:
            continue
        if geom.geometry_id in excluded:
            continue
        if exclude_locked and geom.locked:
            continue
        eligible.append(copy.deepcopy(geom))
    return tuple(eligible)


def generate_reference_candidates(
    geometries: Sequence[GeometryObject],
    cursor_img: Point2D,
    settings: SnapSettings,
    *,
    reference_point: Point2D | None = None,
    excluded_geometry_ids: Collection[str] = (),
) -> tuple[SnapCandidate, ...]:
    """Generate eligible OSNAP reference candidates in source-image coordinates."""
    pt = _validate_finite_point(cursor_img, "cursor_img")
    ref_pt = (
        _validate_finite_point(reference_point, "reference_point")
        if reference_point is not None
        else None
    )
    candidates = ObjectSnapEngine.generate_candidates(
        geometries,
        pt,
        settings,
        reference_point=ref_pt,
        excluded_geometry_ids=excluded_geometry_ids,
    )
    return tuple(candidates)


def acquire_geometry_reference(
    candidate: SnapCandidate,
    geometries: Sequence[GeometryObject],
    *,
    active_image_id: str | None,
    expected_image_id: str | None = None,
    provenance: Mapping[str, Any] | None = None,
    reference_id: str | None = None,
) -> AcquiredGeometryReference:
    """Validate ``candidate`` against ``geometries`` and construct an immutable reference."""
    if not isinstance(active_image_id, str) or not active_image_id.strip():
        raise GeometryReferenceImageError(
            "Cannot acquire geometric reference without an active source image."
        )
    if expected_image_id is not None and expected_image_id != active_image_id:
        raise GeometryReferenceImageError(
            f"Source image identity mismatch: requested {expected_image_id!r}, "
            f"active image is {active_image_id!r}."
        )
    if not isinstance(candidate, SnapCandidate):
        raise GeometryReferenceEligibilityError("candidate must be a SnapCandidate instance.")

    by_id: dict[str, GeometryObject] = {g.geometry_id: g for g in geometries}
    if candidate.geometry_id not in by_id:
        raise GeometryReferenceIdentityError(
            f"Referenced geometry {candidate.geometry_id!r} does not exist on active image {active_image_id!r}."
        )
    src_geom = by_id[candidate.geometry_id]
    visible_by_id = {g.geometry_id: g for g in geometries if g.visible}

    secondary_geom = validate_candidate_against_geometry(
        candidate,
        src_geom,
        visible_geometries_by_id=visible_by_id,
    )

    src_snapshot = GeometryObjectSnapshot.from_geometry(src_geom, image_id=active_image_id)
    sec_snapshot = (
        GeometryObjectSnapshot.from_geometry(secondary_geom, image_id=active_image_id)
        if secondary_geom is not None
        else None
    )

    now = _utc_now()
    prov_dict: dict[str, Any] = {
        "distance_image_px": float(candidate.distance_px),
        "acquired_at": now.isoformat(),
    }
    if provenance is not None:
        if not isinstance(provenance, Mapping):
            raise GeometryReferenceError("provenance must be a mapping.")
        prov_dict.update(copy.deepcopy(dict(provenance)))

    try:
        meta_json = json.dumps(copy.deepcopy(candidate.metadata), sort_keys=True)
        prov_json = json.dumps(prov_dict, sort_keys=True)
    except (TypeError, ValueError) as exc:
        raise GeometryReferenceError(
            f"Candidate metadata or provenance is not JSON-serializable: {exc}"
        ) from exc

    ref_snap = GeometryReferenceSnapshot(
        reference_id=reference_id or _new_reference_id(),
        source_geometry_id=src_geom.geometry_id,
        source_image_id=active_image_id,
        geometry_type=src_geom.geometry_type,
        snap_mode=candidate.snap_mode,
        acquired_point=candidate.position,
        source_geometry_snapshot=src_snapshot,
        secondary_geometry_snapshot=sec_snapshot,
        _metadata_json=meta_json,
        _provenance_json=prov_json,
        acquired_at=now,
    )
    return AcquiredGeometryReference(snapshot=ref_snap)


def resolve_geometry_reference(
    geometries: Sequence[GeometryObject],
    cursor_img: Point2D,
    settings: SnapSettings,
    *,
    active_image_id: str | None,
    expected_image_id: str | None = None,
    transform: CoordinateTransform | None = None,
    reference_point: Point2D | None = None,
    excluded_geometry_ids: Collection[str] = (),
    provenance: Mapping[str, Any] | None = None,
) -> AcquiredGeometryReference | None:
    """Resolve the winning OSNAP candidate at ``cursor_img`` and return an ``AcquiredGeometryReference``.

    Uses source-image coordinates via ``ObjectSnapEngine.snap``. When ``transform`` is
    omitted, a 1:1 identity ``CoordinateTransform(zoom=1.0)`` is used so domain callers
    can resolve strictly in source-image pixel space without viewport dependencies.
    """
    if not isinstance(active_image_id, str) or not active_image_id.strip():
        raise GeometryReferenceImageError(
            "Cannot resolve geometric reference without an active source image."
        )
    if expected_image_id is not None and expected_image_id != active_image_id:
        raise GeometryReferenceImageError(
            f"Source image identity mismatch: requested {expected_image_id!r}, "
            f"active image is {active_image_id!r}."
        )
    pt = _validate_finite_point(cursor_img, "cursor_img")
    eff_transform = transform if transform is not None else CoordinateTransform(zoom=1.0)
    snap_res: SnapResult = ObjectSnapEngine.snap(
        geometries,
        pt,
        eff_transform,
        settings,
        reference_point=reference_point,
        excluded_geometry_ids=excluded_geometry_ids,
    )
    if not snap_res.snapped or snap_res.snap_mode is None or not snap_res.geometry_id:
        return None

    by_id = {g.geometry_id: g for g in geometries}
    src_geom = by_id.get(snap_res.geometry_id)
    if src_geom is None:
        raise GeometryReferenceIdentityError(
            f"Resolved geometry {snap_res.geometry_id!r} not found in active image {active_image_id!r}."
        )
    cand = SnapCandidate(
        position=snap_res.resolved_position,
        snap_mode=snap_res.snap_mode,
        geometry_id=snap_res.geometry_id,
        distance_px=euclidean_distance(pt, snap_res.resolved_position),
        source_geometry_type=src_geom.geometry_type,
        metadata=snap_res.metadata,
    )
    merged_prov: dict[str, Any] = {
        "raw_cursor_point": {"x": float(pt.x), "y": float(pt.y)},
        "distance_viewport_px": float(snap_res.distance_viewport_px),
    }
    if provenance is not None:
        merged_prov.update(copy.deepcopy(dict(provenance)))
    return acquire_geometry_reference(
        cand,
        geometries,
        active_image_id=active_image_id,
        expected_image_id=expected_image_id,
        provenance=merged_prov,
    )


class ReferenceAcquisitionContext:
    """Transient, read-only reference acquisition context bound to a single active image.

    Automatically becomes invalid when the active image changes or the context is
    explicitly invalidated. Never persists state and never exposes mutable geometry
    collections.
    """

    def __init__(
        self,
        *,
        image_id: str,
        generation: int,
        geometries_provider: Callable[[], Sequence[GeometryObject]],
        active_state_provider: Callable[[], tuple[str | None, int, bool]],
    ) -> None:
        if not isinstance(image_id, str) or not image_id.strip():
            raise GeometryReferenceImageError(
                "ReferenceAcquisitionContext requires a non-empty active image_id."
            )
        self._image_id = image_id
        self._generation = int(generation)
        self._geometries_provider = geometries_provider
        self._active_state_provider = active_state_provider
        self._manually_invalidated = False

    @property
    def image_id(self) -> str:
        return self._image_id

    @property
    def is_valid(self) -> bool:
        """Return True if this context still matches the active image and generation."""
        if self._manually_invalidated:
            return False
        cur_img_id, cur_gen, identity_ok = self._active_state_provider()
        return (
            identity_ok
            and cur_img_id == self._image_id
            and cur_gen == self._generation
        )

    def invalidate(self) -> None:
        """Explicitly invalidate this temporary acquisition context."""
        self._manually_invalidated = True

    def _ensure_valid(self, expected_image_id: str | None = None) -> None:
        if not self.is_valid:
            cur_img_id, _, _ = self._active_state_provider()
            raise GeometryReferenceImageError(
                f"Reference acquisition context for image {self._image_id!r} is no longer valid "
                f"(current active image: {cur_img_id!r})."
            )
        if expected_image_id is not None and expected_image_id != self._image_id:
            raise GeometryReferenceImageError(
                f"Image identity mismatch: expected {expected_image_id!r}, "
                f"context bound to {self._image_id!r}."
            )

    def list_eligible_geometries(
        self,
        *,
        exclude_locked: bool = False,
        excluded_geometry_ids: Collection[str] = (),
    ) -> tuple[GeometryObject, ...]:
        """Return deep-copied visible geometries for this context's active image."""
        self._ensure_valid()
        return list_eligible_reference_geometries(
            self._geometries_provider(),
            exclude_locked=exclude_locked,
            excluded_geometry_ids=excluded_geometry_ids,
        )

    def generate_candidates(
        self,
        cursor_img: Point2D,
        settings: SnapSettings,
        *,
        reference_point: Point2D | None = None,
        excluded_geometry_ids: Collection[str] = (),
    ) -> tuple[SnapCandidate, ...]:
        """Generate OSNAP candidates in source-image space for this context."""
        self._ensure_valid()
        return generate_reference_candidates(
            self._geometries_provider(),
            cursor_img,
            settings,
            reference_point=reference_point,
            excluded_geometry_ids=excluded_geometry_ids,
        )

    def acquire_reference(
        self,
        candidate: SnapCandidate,
        *,
        provenance: Mapping[str, Any] | None = None,
    ) -> AcquiredGeometryReference:
        """Acquire an immutable ``AcquiredGeometryReference`` from ``candidate``."""
        self._ensure_valid()
        return acquire_geometry_reference(
            candidate,
            self._geometries_provider(),
            active_image_id=self._image_id,
            expected_image_id=self._image_id,
            provenance=provenance,
        )

    def resolve_reference(
        self,
        cursor_img: Point2D,
        settings: SnapSettings,
        *,
        transform: CoordinateTransform | None = None,
        reference_point: Point2D | None = None,
        excluded_geometry_ids: Collection[str] = (),
        provenance: Mapping[str, Any] | None = None,
    ) -> AcquiredGeometryReference | None:
        """Resolve and acquire the best reference at ``cursor_img`` in source-image space."""
        self._ensure_valid()
        return resolve_geometry_reference(
            self._geometries_provider(),
            cursor_img,
            settings,
            active_image_id=self._image_id,
            expected_image_id=self._image_id,
            transform=transform,
            reference_point=reference_point,
            excluded_geometry_ids=excluded_geometry_ids,
            provenance=provenance,
        )


class MeasurementPointAcquisitionMethod(str, Enum):
    """Acquisition method for an individual measurement point."""

    GEOMETRY_REFERENCE = "geometry_reference"
    TRACKING_CONSTRAINT = "tracking_constraint"
    ORTHO_CONSTRAINT = "ortho_constraint"
    EDGE_SNAP = "edge_snap"
    RAW = "raw"


def validate_uncommitted_reference(
    reference: AcquiredGeometryReference | GeometryReferenceSnapshot,
    geometries: Sequence[GeometryObject],
    *,
    active_image_id: str | None,
) -> bool:
    """Return True if an uncommitted ``AcquiredGeometryReference`` is still valid against live state.

    Used during an uncommitted multi-click measurement draft so that if the source
    geometry is deleted, hidden, moved, or resized—or the active image changes—before
    the measurement is committed, the stale draft reference is rejected rather than
    silently committed.
    """
    snap = (
        reference.snapshot
        if isinstance(reference, AcquiredGeometryReference)
        else reference
    )
    if not isinstance(active_image_id, str) or not active_image_id.strip():
        return False
    if snap.source_image_id != active_image_id:
        return False

    by_id = {g.geometry_id: g for g in geometries}
    live_geom = by_id.get(snap.source_geometry_id)
    if live_geom is None or not live_geom.visible:
        return False
    if live_geom.geometry_type != snap.geometry_type:
        return False
    if serialize_geometry_data(live_geom) != snap.original_geometry_definition:
        return False

    if snap.secondary_geometry_snapshot is not None:
        sec_id = snap.secondary_geometry_snapshot.geometry_id
        live_sec = by_id.get(sec_id)
        if live_sec is None or not live_sec.visible:
            return False
        if live_sec.geometry_type != snap.secondary_geometry_snapshot.geometry_type:
            return False
        if serialize_geometry_data(live_sec) != snap.secondary_geometry_snapshot.geometry_data:
            return False

    return True


@dataclass(frozen=True)
class MeasurementPointProvenance:
    """Immutable provenance record for a single acquired point of a MeasurementRecord."""

    point_index: int
    acquisition_method: MeasurementPointAcquisitionMethod
    acquired_point: Point2D
    raw_cursor_point: Point2D
    winning_constraint: str = "raw"
    geometry_reference: AcquiredGeometryReference | None = None
    tracking_reference_ids: tuple[str, ...] = ()
    reference_geometry_ids: tuple[str, ...] = ()
    source_image_id_override: str | None = None
    acquired_at: datetime = field(default_factory=_utc_now)
    _metadata_json: str = field(default="{}", repr=False)

    def __post_init__(self) -> None:
        if isinstance(self.point_index, bool) or not isinstance(self.point_index, int) or self.point_index < 0:
            raise GeometryReferenceError("point_index must be a non-negative integer.")
        method = (
            self.acquisition_method
            if isinstance(self.acquisition_method, MeasurementPointAcquisitionMethod)
            else MeasurementPointAcquisitionMethod(str(self.acquisition_method))
        )
        acq_pt = _validate_finite_point(self.acquired_point, "acquired_point")
        raw_pt = _validate_finite_point(self.raw_cursor_point, "raw_cursor_point")
        if method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE:
            if not isinstance(self.geometry_reference, AcquiredGeometryReference):
                raise GeometryReferenceEligibilityError(
                    "GEOMETRY_REFERENCE provenance requires an AcquiredGeometryReference."
                )
        trk_ids = tuple(str(x) for x in self.tracking_reference_ids if str(x))
        ref_gids = tuple(str(x) for x in self.reference_geometry_ids if str(x))
        if not ref_gids and self.geometry_reference is not None:
            ids = [self.geometry_reference.source_geometry_id]
            if self.geometry_reference.secondary_geometry_id is not None:
                ids.append(self.geometry_reference.secondary_geometry_id)
            ref_gids = tuple(ids)
        object.__setattr__(self, "acquisition_method", method)
        object.__setattr__(self, "acquired_point", acq_pt)
        object.__setattr__(self, "raw_cursor_point", raw_pt)
        object.__setattr__(self, "winning_constraint", str(self.winning_constraint or "raw"))
        object.__setattr__(self, "tracking_reference_ids", trk_ids)
        object.__setattr__(self, "reference_geometry_ids", ref_gids)
        object.__setattr__(self, "acquired_at", _ensure_utc(self.acquired_at))

    @property
    def reference_id(self) -> str | None:
        return self.geometry_reference.reference_id if self.geometry_reference is not None else None

    @property
    def source_geometry_id(self) -> str | None:
        return self.geometry_reference.source_geometry_id if self.geometry_reference is not None else None

    @property
    def geometry_id(self) -> str | None:
        return self.source_geometry_id

    @property
    def source_image_id(self) -> str | None:
        if self.geometry_reference is not None:
            return self.geometry_reference.source_image_id
        return self.source_image_id_override

    @property
    def image_id(self) -> str | None:
        return self.source_image_id

    @property
    def geometry_type(self) -> GeometryType | None:
        return self.geometry_reference.geometry_type if self.geometry_reference is not None else None

    @property
    def snap_mode(self) -> SnapMode | None:
        return self.geometry_reference.snap_mode if self.geometry_reference is not None else None

    @property
    def original_geometry_definition(self) -> dict[str, Any] | None:
        return (
            self.geometry_reference.original_geometry_definition
            if self.geometry_reference is not None
            else None
        )

    @property
    def source_geometry_snapshot(self) -> GeometryObjectSnapshot | None:
        return (
            self.geometry_reference.source_geometry_snapshot
            if self.geometry_reference is not None
            else None
        )

    @property
    def reference_snapshot(self) -> GeometryReferenceSnapshot | None:
        return (
            self.geometry_reference.snapshot
            if self.geometry_reference is not None
            else None
        )

    @property
    def metadata(self) -> dict[str, Any]:
        return json.loads(self._metadata_json)

    @classmethod
    def from_geometry_reference(
        cls,
        *,
        point_index: int,
        raw_cursor_point: Point2D,
        reference: AcquiredGeometryReference,
        metadata: Mapping[str, Any] | None = None,
    ) -> MeasurementPointProvenance:
        merged_meta: dict[str, Any] = dict(reference.metadata)
        if metadata is not None:
            merged_meta.update(copy.deepcopy(dict(metadata)))
        ref_gids = [reference.source_geometry_id]
        if reference.secondary_geometry_id is not None:
            ref_gids.append(reference.secondary_geometry_id)
        return cls(
            point_index=point_index,
            acquisition_method=MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE,
            acquired_point=reference.acquired_point,
            raw_cursor_point=raw_cursor_point,
            winning_constraint="osnap",
            geometry_reference=reference,
            reference_geometry_ids=tuple(ref_gids),
            source_image_id_override=reference.source_image_id,
            acquired_at=reference.acquired_at,
            _metadata_json=json.dumps(merged_meta, sort_keys=True),
        )

    @classmethod
    def from_tracking_constraint(
        cls,
        *,
        point_index: int,
        raw_cursor_point: Point2D,
        acquired_point: Point2D,
        winning_constraint: str,
        tracking_reference_ids: Sequence[str],
        reference_geometry_ids: Sequence[str] = (),
        source_image_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> MeasurementPointProvenance:
        meta_dict = copy.deepcopy(dict(metadata)) if metadata is not None else {}
        return cls(
            point_index=point_index,
            acquisition_method=MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT,
            acquired_point=acquired_point,
            raw_cursor_point=raw_cursor_point,
            winning_constraint=winning_constraint,
            geometry_reference=None,
            tracking_reference_ids=tuple(tracking_reference_ids),
            reference_geometry_ids=tuple(reference_geometry_ids),
            source_image_id_override=source_image_id,
            acquired_at=_utc_now(),
            _metadata_json=json.dumps(meta_dict, sort_keys=True),
        )

    @classmethod
    def from_ortho_constraint(
        cls,
        *,
        point_index: int,
        raw_cursor_point: Point2D,
        acquired_point: Point2D,
        source_image_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> MeasurementPointProvenance:
        meta_dict = copy.deepcopy(dict(metadata)) if metadata is not None else {}
        return cls(
            point_index=point_index,
            acquisition_method=MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT,
            acquired_point=acquired_point,
            raw_cursor_point=raw_cursor_point,
            winning_constraint="ortho",
            geometry_reference=None,
            source_image_id_override=source_image_id,
            acquired_at=_utc_now(),
            _metadata_json=json.dumps(meta_dict, sort_keys=True),
        )

    @classmethod
    def from_edge_snap(
        cls,
        *,
        point_index: int,
        raw_cursor_point: Point2D,
        acquired_point: Point2D,
        source_image_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> MeasurementPointProvenance:
        meta_dict = copy.deepcopy(dict(metadata)) if metadata is not None else {}
        return cls(
            point_index=point_index,
            acquisition_method=MeasurementPointAcquisitionMethod.EDGE_SNAP,
            acquired_point=acquired_point,
            raw_cursor_point=raw_cursor_point,
            winning_constraint="edge_snap",
            geometry_reference=None,
            source_image_id_override=source_image_id,
            acquired_at=_utc_now(),
            _metadata_json=json.dumps(meta_dict, sort_keys=True),
        )

    @classmethod
    def from_raw(
        cls,
        *,
        point_index: int,
        raw_cursor_point: Point2D,
        acquired_point: Point2D | None = None,
        source_image_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> MeasurementPointProvenance:
        meta_dict = copy.deepcopy(dict(metadata)) if metadata is not None else {}
        return cls(
            point_index=point_index,
            acquisition_method=MeasurementPointAcquisitionMethod.RAW,
            acquired_point=acquired_point if acquired_point is not None else raw_cursor_point,
            raw_cursor_point=raw_cursor_point,
            winning_constraint="raw",
            geometry_reference=None,
            source_image_id_override=source_image_id,
            acquired_at=_utc_now(),
            _metadata_json=json.dumps(meta_dict, sort_keys=True),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "point_index": self.point_index,
            "acquisition_method": self.acquisition_method.value,
            "winning_constraint": self.winning_constraint,
            "acquired_point": {
                "x": float(self.acquired_point.x),
                "y": float(self.acquired_point.y),
            },
            "raw_cursor_point": {
                "x": float(self.raw_cursor_point.x),
                "y": float(self.raw_cursor_point.y),
            },
            "reference_id": self.reference_id,
            "source_geometry_id": self.source_geometry_id,
            "reference_geometry_ids": list(self.reference_geometry_ids),
            "tracking_reference_ids": list(self.tracking_reference_ids),
            "source_image_id": self.source_image_id,
            "geometry_type": self.geometry_type.value if self.geometry_type is not None else None,
            "snap_mode": self.snap_mode.value if self.snap_mode is not None else None,
            "original_geometry_definition": self.original_geometry_definition,
            "reference_snapshot": (
                self.geometry_reference.to_dict()
                if self.geometry_reference is not None
                else None
            ),
            "acquired_at": self.acquired_at.isoformat(),
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MeasurementPointProvenance:
        if not isinstance(data, Mapping):
            raise GeometryReferenceError("MeasurementPointProvenance payload must be a mapping.")
        try:
            idx = int(data["point_index"])
            method = MeasurementPointAcquisitionMethod(str(data["acquisition_method"]))
            raw_acq = data["acquired_point"]
            acq_pt = Point2D(float(raw_acq["x"]), float(raw_acq["y"]))
            raw_cur = data.get("raw_cursor_point") or raw_acq
            cur_pt = Point2D(float(raw_cur["x"]), float(raw_cur["y"]))
            ref_raw = data.get("reference_snapshot")
            geom_ref = (
                AcquiredGeometryReference.from_dict(ref_raw)
                if isinstance(ref_raw, Mapping)
                else None
            )
            meta_raw = data.get("metadata") or {}
            win_con = str(data.get("winning_constraint") or "raw")
            trk_ids = tuple(str(x) for x in (data.get("tracking_reference_ids") or ()) if str(x))
            ref_gids = tuple(str(x) for x in (data.get("reference_geometry_ids") or ()) if str(x))
            src_img = data.get("source_image_id")
            acq_at = _parse_iso_datetime(data.get("acquired_at"))
            return cls(
                point_index=idx,
                acquisition_method=method,
                acquired_point=acq_pt,
                raw_cursor_point=cur_pt,
                winning_constraint=win_con,
                geometry_reference=geom_ref,
                tracking_reference_ids=trk_ids,
                reference_geometry_ids=ref_gids,
                source_image_id_override=str(src_img) if src_img else None,
                acquired_at=acq_at,
                _metadata_json=json.dumps(dict(meta_raw), sort_keys=True),
            )
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, GeometryReferenceError):
                raise
            raise GeometryReferenceError(f"Invalid MeasurementPointProvenance payload: {exc}") from exc


def serialize_measurement_geometry_references(
    points_provenance: Sequence[MeasurementPointProvenance],
) -> dict[str, Any]:
    """Serialize per-point measurement provenance into a JSON-safe dict for ``MeasurementRecord.parameters``."""
    pts_dicts = [p.to_dict() for p in points_provenance]
    has_geom_ref = any(
        p.acquisition_method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE
        for p in points_provenance
    )
    return {
        "version": 1,
        "has_geometry_references": has_geom_ref,
        "points": pts_dicts,
    }


def deserialize_measurement_geometry_references(
    data: Mapping[str, Any],
) -> tuple[MeasurementPointProvenance, ...]:
    """Rehydrate a tuple of ``MeasurementPointProvenance`` objects from ``MeasurementRecord.parameters``."""
    if not isinstance(data, Mapping):
        raise GeometryReferenceError("geometry_references payload must be a mapping.")
    pts_raw = data.get("points")
    if not isinstance(pts_raw, Sequence):
        raise GeometryReferenceError("geometry_references['points'] must be a sequence.")
    return tuple(MeasurementPointProvenance.from_dict(item) for item in pts_raw)
