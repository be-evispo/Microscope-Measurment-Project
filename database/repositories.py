"""Repository classes for structured SQLite CRUD operations (Phase 8 & Hybrid Calibration)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import delete, select

from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot
from core.calibration.calibration_profile import CalibrationProfile
from core.calibration.multi_reference_detector import MultiReferenceDetectionResult
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_models import MeasurementRecord, QuantityKind
from database.database import DatabaseSessionManager
from database.models import (
    ApplicationSettingModel,
    CalibrationHistoryModel,
    CalibrationProfileModel,
    CalibrationValidationLogModel,
    ImageRecordModel,
    MeasurementRecordModel,
    ProjectModel,
    ReferenceDetectionLogModel,
)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


@dataclass
class ProjectSummary:
    """Lightweight value object representing a persisted project and its record counts."""

    project_id: str
    name: str
    part_number: str = ""
    operator_name: str = ""
    description: str = ""
    notes: str = ""
    active_calibration_profile_id: str | None = None
    image_count: int = 0
    measurement_count: int = 0
    primary_image_filename: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class ProjectSnapshot:
    """Complete hydrated state of an inspection project loaded from SQLite."""

    project: ProjectSummary
    images: list[ImageMetadata]
    measurements: list[MeasurementRecord]


class CalibrationProfileRepository:
    """CRUD repository for CalibrationProfile persistence in SQLite."""

    def __init__(self, db_manager: DatabaseSessionManager) -> None:
        self.db = db_manager

    @staticmethod
    def _to_domain(row: CalibrationProfileModel) -> CalibrationProfile:
        try:
            ref_dims = json.loads(row.reference_dimensions_json or "{}")
        except json.JSONDecodeError:
            ref_dims = {}
        try:
            t_mat = (
                json.loads(row.transformation_matrix_json)
                if row.transformation_matrix_json
                else None
            )
        except json.JSONDecodeError:
            t_mat = None

        return CalibrationProfile(
            profile_id=row.profile_id,
            profile_name=row.profile_name,
            camera_identifier=row.camera_identifier,
            resolution=(int(row.resolution_width), int(row.resolution_height)),
            working_distance_mm=(
                float(row.working_distance_mm) if row.working_distance_mm is not None else None
            ),
            reference_distance=float(row.reference_distance),
            pixel_distance=float(row.pixel_distance),
            scale_x_um_per_pixel=(
                float(row.scale_x_um_per_pixel) if row.scale_x_um_per_pixel is not None else None
            ),
            scale_y_um_per_pixel=(
                float(row.scale_y_um_per_pixel) if row.scale_y_um_per_pixel is not None else None
            ),
            unit=MeasurementUnit(row.unit),
            magnification=row.magnification,
            calibration_method=row.calibration_method or "manual",
            reference_type=row.reference_type or "stage_micrometer",
            reference_dimensions=ref_dims if isinstance(ref_dims, dict) else {},
            validation_status=row.validation_status or "valid",
            validation_error=(
                float(row.validation_error) if row.validation_error is not None else None
            ),
            version=int(row.version or 1),
            transformation_matrix=t_mat,
            calibration_date=_ensure_utc(row.calibration_date),
            notes=row.notes,
            status=row.status,
        )

    @staticmethod
    def _populate_orm_fields(row: CalibrationProfileModel, profile: CalibrationProfile) -> None:
        row.profile_name = profile.profile_name
        row.camera_identifier = profile.camera_identifier
        row.resolution_width = int(profile.resolution[0])
        row.resolution_height = int(profile.resolution[1])
        row.working_distance_mm = (
            float(profile.working_distance_mm) if profile.working_distance_mm is not None else None
        )
        row.reference_distance = float(profile.reference_distance)
        row.pixel_distance = float(profile.pixel_distance)
        row.calibration_factor = float(profile.calibration_factor)
        row.scale_x_um_per_pixel = float(profile.effective_scale_x_um_per_pixel)
        row.scale_y_um_per_pixel = float(profile.effective_scale_y_um_per_pixel)
        row.unit = profile.unit.value
        row.magnification = profile.magnification
        row.calibration_method = profile.calibration_method
        row.reference_type = profile.reference_type
        row.reference_dimensions_json = json.dumps(profile.reference_dimensions or {})
        row.validation_status = profile.validation_status
        row.validation_error = (
            float(profile.validation_error) if profile.validation_error is not None else None
        )
        row.version = int(profile.version)
        row.transformation_matrix_json = (
            json.dumps(profile.transformation_matrix)
            if profile.transformation_matrix is not None
            else None
        )
        row.calibration_date = _ensure_utc(profile.calibration_date)
        row.notes = profile.notes
        row.status = profile.status

    def upsert(self, profile: CalibrationProfile) -> CalibrationProfile:
        """Insert or update a calibration profile in SQLite."""
        with self.db.session_scope() as session:
            existing = session.get(CalibrationProfileModel, profile.profile_id)
            if existing is None:
                existing = CalibrationProfileModel(profile_id=profile.profile_id)
                session.add(existing)
            self._populate_orm_fields(existing, profile)
        return profile

    def sync_profiles(self, profiles: list[CalibrationProfile]) -> None:
        """Synchronize a list of CalibrationProfiles into the SQLite table."""
        with self.db.session_scope() as session:
            for profile in profiles:
                existing = session.get(CalibrationProfileModel, profile.profile_id)
                if existing is None:
                    existing = CalibrationProfileModel(profile_id=profile.profile_id)
                    session.add(existing)
                self._populate_orm_fields(existing, profile)

    def get_by_id(self, profile_id: str) -> CalibrationProfile | None:
        """Retrieve a CalibrationProfile by ID, or None if not found."""
        with self.db.session_scope() as session:
            row = session.get(CalibrationProfileModel, profile_id)
            if row is None:
                return None
            return self._to_domain(row)

    def list_all(self) -> list[CalibrationProfile]:
        """List all stored CalibrationProfiles ordered by calibration date."""
        with self.db.session_scope() as session:
            stmt = select(CalibrationProfileModel).order_by(
                CalibrationProfileModel.calibration_date.asc()
            )
            rows = session.scalars(stmt).all()
            return [self._to_domain(r) for r in rows]

    def delete(self, profile_id: str) -> bool:
        """Delete a CalibrationProfile by ID."""
        with self.db.session_scope() as session:
            row = session.get(CalibrationProfileModel, profile_id)
            if row is None:
                return False
            session.delete(row)
            return True


class CalibrationHistoryRepository:
    """Append-only repository for versioned CalibrationSnapshot records in SQLite (Section 12).

    Never overwrites historical calibration records when creating a new calibration.
    """

    def __init__(self, db_manager: DatabaseSessionManager) -> None:
        self.db = db_manager

    def append_snapshot(self, snapshot: CalibrationSnapshot) -> str:
        """Append a versioned CalibrationSnapshot to `calibration_history`."""
        history_id = f"CHIST-{uuid4().hex[:8].upper()}"
        with self.db.session_scope() as session:
            row = CalibrationHistoryModel(
                history_id=history_id,
                calibration_id=snapshot.calibration_id,
                version=int(snapshot.version),
                profile_id=snapshot.profile_id,
                camera_id=snapshot.camera_id,
                resolution_width=int(snapshot.image_resolution[0]),
                resolution_height=int(snapshot.image_resolution[1]),
                working_distance_mm=snapshot.working_distance_mm,
                scale_x_um_per_pixel=float(snapshot.scale_x_um_per_pixel),
                scale_y_um_per_pixel=float(snapshot.scale_y_um_per_pixel),
                calibration_method=snapshot.calibration_method,
                calibration_status=snapshot.calibration_status,
                reference_quality=snapshot.reference_quality,
                snapshot_json=json.dumps(snapshot.to_dict()),
                created_at=_ensure_utc(snapshot.timestamp),
            )
            session.add(row)
        return history_id

    def list_history(self) -> list[CalibrationSnapshot]:
        """Return all persisted historical CalibrationSnapshots in chronological order."""
        with self.db.session_scope() as session:
            stmt = select(CalibrationHistoryModel).order_by(
                CalibrationHistoryModel.created_at.asc(),
                CalibrationHistoryModel.version.asc(),
            )
            rows = session.scalars(stmt).all()
            snapshots: list[CalibrationSnapshot] = []
            for r in rows:
                try:
                    data = json.loads(r.snapshot_json)
                    snapshots.append(CalibrationSnapshot.from_dict(data))
                except Exception:
                    snapshots.append(
                        CalibrationSnapshot(
                            calibration_id=r.calibration_id,
                            version=int(r.version),
                            scale_x_um_per_pixel=float(r.scale_x_um_per_pixel),
                            scale_y_um_per_pixel=float(r.scale_y_um_per_pixel),
                            calibration_method=r.calibration_method,
                            calibration_status=r.calibration_status,
                            camera_id=r.camera_id,
                            image_resolution=(int(r.resolution_width), int(r.resolution_height)),
                            working_distance_mm=r.working_distance_mm,
                            reference_quality=r.reference_quality,
                            timestamp=_ensure_utc(r.created_at),
                            profile_id=r.profile_id,
                        )
                    )
            return snapshots


class CalibrationValidationRepository:
    """Append-only repository for calibration validation and fusion audit records."""

    def __init__(self, db_manager: DatabaseSessionManager) -> None:
        self.db = db_manager

    def record_validation(
        self,
        calibration_id: str,
        *,
        status: str,
        is_valid: bool,
        expected_scale_um: float | None = None,
        measured_scale_um: float | None = None,
        percentage_error: float | None = None,
        warnings: tuple[str, ...] | list[str] = (),
    ) -> str:
        val_id = f"CVAL-{uuid4().hex[:8].upper()}"
        with self.db.session_scope() as session:
            row = CalibrationValidationLogModel(
                validation_id=val_id,
                calibration_id=calibration_id,
                status=status,
                is_valid=bool(is_valid),
                expected_scale_um=expected_scale_um,
                measured_scale_um=measured_scale_um,
                percentage_error=percentage_error,
                warnings_json=json.dumps(list(warnings)),
                created_at=datetime.now(timezone.utc),
            )
            session.add(row)
        return val_id

    def list_all(self) -> list[dict[str, Any]]:
        with self.db.session_scope() as session:
            rows = session.scalars(
                select(CalibrationValidationLogModel).order_by(
                    CalibrationValidationLogModel.created_at.asc()
                )
            ).all()
            return [
                {
                    "validation_id": r.validation_id,
                    "calibration_id": r.calibration_id,
                    "status": r.status,
                    "is_valid": bool(r.is_valid),
                    "expected_scale_um": r.expected_scale_um,
                    "measured_scale_um": r.measured_scale_um,
                    "percentage_error": r.percentage_error,
                    "warnings": json.loads(r.warnings_json or "[]"),
                    "created_at": _ensure_utc(r.created_at),
                }
                for r in rows
            ]


class ReferenceDetectionRepository:
    """Repository for logging multi-reference detection runs in SQLite."""

    def __init__(self, db_manager: DatabaseSessionManager) -> None:
        self.db = db_manager

    def record_detection(
        self,
        result: MultiReferenceDetectionResult,
        camera_id: str = "Unknown",
    ) -> str:
        det_id = f"RDET-{uuid4().hex[:8].upper()}"
        q = result.quality
        with self.db.session_scope() as session:
            row = ReferenceDetectionLogModel(
                detection_id=det_id,
                camera_id=camera_id,
                detected_count=int(q.detected_count),
                accepted_count=int(q.accepted_count),
                rejected_count=int(q.rejected_count),
                scale_x_um_per_pixel=float(result.scale_x_um_per_pixel),
                scale_y_um_per_pixel=float(result.scale_y_um_per_pixel),
                scale_variation_cv=float(q.scale_variation_cv),
                residual_error_um=float(q.residual_error_um),
                confidence=float(q.detection_confidence),
                is_valid=bool(q.is_valid),
                created_at=_ensure_utc(q.timestamp),
            )
            session.add(row)
        return det_id


class ImageRecordRepository:
    """CRUD repository for ImageMetadata records in SQLite."""

    def __init__(self, db_manager: DatabaseSessionManager) -> None:
        self.db = db_manager

    @staticmethod
    def _to_domain(row: ImageRecordModel) -> ImageMetadata:
        try:
            extra = json.loads(row.extra_attributes_json or "{}")
        except json.JSONDecodeError:
            extra = {}
        return ImageMetadata(
            image_id=row.image_id,
            filename=row.filename,
            width=int(row.width),
            height=int(row.height),
            channels=int(row.channels),
            file_path=Path(row.file_path) if row.file_path else None,
            camera_identifier=row.camera_identifier,
            capture_timestamp=_ensure_utc(row.capture_timestamp),
            extra_attributes=extra if isinstance(extra, dict) else {},
        )

    def upsert(
        self,
        metadata: ImageMetadata,
        project_id: str | None = None,
    ) -> ImageMetadata:
        """Insert or update an ImageMetadata record."""
        with self.db.session_scope() as session:
            row = session.get(ImageRecordModel, metadata.image_id)
            if row is None:
                row = ImageRecordModel(image_id=metadata.image_id)
                session.add(row)
            row.project_id = project_id
            row.filename = metadata.filename
            row.file_path = str(metadata.file_path) if metadata.file_path is not None else None
            row.width = int(metadata.width)
            row.height = int(metadata.height)
            row.channels = int(metadata.channels)
            row.camera_identifier = metadata.camera_identifier
            row.capture_timestamp = _ensure_utc(metadata.capture_timestamp)
            row.extra_attributes_json = json.dumps(metadata.extra_attributes or {})
        return metadata

    def get_by_id(self, image_id: str) -> ImageMetadata | None:
        """Retrieve an ImageMetadata record by ID."""
        with self.db.session_scope() as session:
            row = session.get(ImageRecordModel, image_id)
            if row is None:
                return None
            return self._to_domain(row)

    def list_by_project(self, project_id: str) -> list[ImageMetadata]:
        """List all ImageMetadata records associated with `project_id`."""
        with self.db.session_scope() as session:
            stmt = (
                select(ImageRecordModel)
                .where(ImageRecordModel.project_id == project_id)
                .order_by(ImageRecordModel.capture_timestamp.asc())
            )
            rows = session.scalars(stmt).all()
            return [self._to_domain(r) for r in rows]

    def delete(self, image_id: str) -> bool:
        """Delete an ImageRecordModel by ID."""
        with self.db.session_scope() as session:
            row = session.get(ImageRecordModel, image_id)
            if row is None:
                return False
            session.delete(row)
            return True


class MeasurementRepository:
    """CRUD repository for MeasurementRecord persistence in SQLite."""

    def __init__(self, db_manager: DatabaseSessionManager) -> None:
        self.db = db_manager

    @staticmethod
    def to_orm(
        rec: MeasurementRecord,
        project_id: str,
        sort_order: int = 0,
    ) -> MeasurementRecordModel:
        """Serialize a domain MeasurementRecord to a MeasurementRecordModel."""
        pts_data = [{"x": float(p.x), "y": float(p.y)} for p in rec.points]
        offset_data = {"x": float(rec.label_offset.x), "y": float(rec.label_offset.y)}
        params = dict(rec.parameters or {})
        snap_json: str | None = None
        if rec.calibration_snapshot is not None:
            snap_dict = rec.calibration_snapshot.to_dict()
            params["calibration_snapshot"] = snap_dict
            snap_json = json.dumps(snap_dict)

        return MeasurementRecordModel(
            measurement_id=rec.measurement_id,
            project_id=project_id,
            sort_order=int(sort_order),
            associated_image_id=rec.associated_image_id,
            measurement_type=rec.measurement_type.value,
            quantity_kind=rec.quantity_kind.value,
            label=rec.label,
            points_json=json.dumps(pts_data),
            pixel_value=float(rec.pixel_value),
            secondary_pixel_values_json=json.dumps(rec.secondary_pixel_values or {}),
            physical_value=float(rec.physical_value) if rec.physical_value is not None else None,
            secondary_physical_values_json=json.dumps(rec.secondary_physical_values or {}),
            unit=rec.unit.value,
            calibration_profile_id=rec.calibration_profile_id,
            calibration_snapshot_json=snap_json,
            color=rec.color,
            visible=bool(rec.visible),
            is_automated=bool(rec.is_automated),
            notes=rec.notes,
            label_offset_json=json.dumps(offset_data),
            parameters_json=json.dumps(params),
            timestamp=_ensure_utc(rec.timestamp),
        )

    @staticmethod
    def to_domain(row: MeasurementRecordModel) -> MeasurementRecord:
        """Hydrate a domain MeasurementRecord from a MeasurementRecordModel."""
        pts_raw = json.loads(row.points_json or "[]")
        points = [Point2D(float(item["x"]), float(item["y"])) for item in pts_raw]

        sec_px_raw = json.loads(row.secondary_pixel_values_json or "{}")
        sec_px = {str(k): float(v) for k, v in sec_px_raw.items()}

        sec_phys_raw = json.loads(row.secondary_physical_values_json or "{}")
        sec_phys = {str(k): float(v) for k, v in sec_phys_raw.items()}

        offset_raw = json.loads(row.label_offset_json or '{"x": 10.0, "y": -10.0}')
        label_offset = Point2D(
            float(offset_raw.get("x", 10.0)),
            float(offset_raw.get("y", -10.0)),
        )
        params_raw = json.loads(row.parameters_json or "{}")
        params = params_raw if isinstance(params_raw, dict) else {}

        snap: CalibrationSnapshot | None = None
        if getattr(row, "calibration_snapshot_json", None):
            try:
                snap = CalibrationSnapshot.from_dict(json.loads(row.calibration_snapshot_json))  # type: ignore[arg-type]
            except Exception:
                snap = None
        elif isinstance(params.get("calibration_snapshot"), dict):
            try:
                snap = CalibrationSnapshot.from_dict(params["calibration_snapshot"])
            except Exception:
                snap = None

        return MeasurementRecord(
            measurement_id=row.measurement_id,
            measurement_type=MeasurementToolType(row.measurement_type),
            points=points,
            pixel_value=float(row.pixel_value),
            label=row.label,
            quantity_kind=QuantityKind(row.quantity_kind),
            secondary_pixel_values=sec_px,
            physical_value=float(row.physical_value) if row.physical_value is not None else None,
            secondary_physical_values=sec_phys,
            unit=MeasurementUnit(row.unit),
            calibration_profile_id=row.calibration_profile_id,
            calibration_snapshot=snap,
            associated_image_id=row.associated_image_id,
            color=row.color,
            visible=bool(row.visible),
            selected=False,
            is_automated=bool(row.is_automated),
            notes=row.notes,
            label_offset=label_offset,
            timestamp=_ensure_utc(row.timestamp),
            parameters=params,
        )

    def save_for_project(
        self,
        project_id: str,
        records: list[MeasurementRecord],
    ) -> None:
        """Replace all measurements for `project_id` with `records` in an atomic transaction."""
        with self.db.session_scope() as session:
            session.execute(
                delete(MeasurementRecordModel).where(
                    MeasurementRecordModel.project_id == project_id
                )
            )
            for idx, rec in enumerate(records):
                orm_obj = self.to_orm(rec, project_id=project_id, sort_order=idx)
                existing_other = session.get(MeasurementRecordModel, orm_obj.measurement_id)
                if existing_other is not None and existing_other.project_id != project_id:
                    orm_obj.measurement_id = f"M-{uuid4().hex[:6].upper()}"
                session.add(orm_obj)

    def list_by_project(self, project_id: str) -> list[MeasurementRecord]:
        """Return all MeasurementRecords belonging to `project_id` in sort order."""
        with self.db.session_scope() as session:
            stmt = (
                select(MeasurementRecordModel)
                .where(MeasurementRecordModel.project_id == project_id)
                .order_by(MeasurementRecordModel.sort_order.asc())
            )
            rows = session.scalars(stmt).all()
            return [self.to_domain(r) for r in rows]

    def delete_by_id(self, measurement_id: str) -> bool:
        """Delete a single MeasurementRecordModel by ID."""
        with self.db.session_scope() as session:
            row = session.get(MeasurementRecordModel, measurement_id)
            if row is None:
                return False
            session.delete(row)
            return True


class ApplicationSettingRepository:
    """Key-value repository for application settings stored in SQLite."""

    def __init__(self, db_manager: DatabaseSessionManager) -> None:
        self.db = db_manager

    def set_value(self, key: str, value: Any) -> None:
        """Serialize and store a JSON-compatible setting value."""
        payload = json.dumps(value)
        with self.db.session_scope() as session:
            row = session.get(ApplicationSettingModel, key)
            if row is None:
                row = ApplicationSettingModel(
                    setting_key=key, setting_value_json=payload
                )
                session.add(row)
            else:
                row.setting_value_json = payload
                row.updated_at = datetime.now(timezone.utc)

    def get_value(self, key: str, default: Any = None) -> Any:
        """Retrieve a setting value by key, or return `default`."""
        with self.db.session_scope() as session:
            row = session.get(ApplicationSettingModel, key)
            if row is None:
                return default
            try:
                return json.loads(row.setting_value_json)
            except json.JSONDecodeError:
                return default

    def list_all(self) -> dict[str, Any]:
        """Return all stored settings as a dictionary."""
        result: dict[str, Any] = {}
        with self.db.session_scope() as session:
            rows = session.scalars(select(ApplicationSettingModel)).all()
            for r in rows:
                try:
                    result[r.setting_key] = json.loads(r.setting_value_json)
                except json.JSONDecodeError:
                    result[r.setting_key] = r.setting_value_json
        return result

    def delete_key(self, key: str) -> bool:
        """Delete a setting key."""
        with self.db.session_scope() as session:
            row = session.get(ApplicationSettingModel, key)
            if row is None:
                return False
            session.delete(row)
            return True


class ProjectRepository:
    """High-level repository for creating, saving, loading, and deleting inspection projects."""

    def __init__(self, db_manager: DatabaseSessionManager) -> None:
        self.db = db_manager

    @staticmethod
    def _to_summary(row: ProjectModel) -> ProjectSummary:
        primary_img = row.images[0].filename if row.images else ""
        return ProjectSummary(
            project_id=row.project_id,
            name=row.name,
            part_number=row.part_number,
            operator_name=row.operator_name,
            description=row.description,
            notes=row.notes,
            active_calibration_profile_id=row.active_calibration_profile_id,
            image_count=len(row.images),
            measurement_count=len(row.measurements),
            primary_image_filename=primary_img,
            created_at=_ensure_utc(row.created_at),
            updated_at=_ensure_utc(row.updated_at),
        )

    def create_project(
        self,
        name: str,
        *,
        part_number: str = "",
        operator_name: str = "",
        description: str = "",
        notes: str = "",
        active_calibration_profile_id: str | None = None,
        project_id: str | None = None,
    ) -> ProjectSummary:
        """Create a new inspection project in SQLite."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Project name cannot be empty.")

        pid = project_id or f"PRJ-{uuid4().hex[:6].upper()}"
        now = datetime.now(timezone.utc)
        with self.db.session_scope() as session:
            proj = ProjectModel(
                project_id=pid,
                name=clean_name,
                part_number=part_number.strip(),
                operator_name=operator_name.strip(),
                description=description.strip(),
                notes=notes.strip(),
                active_calibration_profile_id=active_calibration_profile_id,
                created_at=now,
                updated_at=now,
            )
            session.add(proj)
            session.flush()
            return self._to_summary(proj)

    def update_project_metadata(
        self,
        project_id: str,
        *,
        name: str | None = None,
        part_number: str | None = None,
        operator_name: str | None = None,
        description: str | None = None,
        notes: str | None = None,
        active_calibration_profile_id: str | None = None,
    ) -> ProjectSummary:
        """Update editable project metadata fields."""
        with self.db.session_scope() as session:
            proj = session.get(ProjectModel, project_id)
            if proj is None:
                raise KeyError(f"Project not found: {project_id}")
            if name is not None:
                if not name.strip():
                    raise ValueError("Project name cannot be empty.")
                proj.name = name.strip()
            if part_number is not None:
                proj.part_number = part_number.strip()
            if operator_name is not None:
                proj.operator_name = operator_name.strip()
            if description is not None:
                proj.description = description.strip()
            if notes is not None:
                proj.notes = notes.strip()
            if active_calibration_profile_id is not None:
                proj.active_calibration_profile_id = active_calibration_profile_id
            proj.updated_at = datetime.now(timezone.utc)
            session.flush()
            return self._to_summary(proj)

    def save_workspace_to_project(
        self,
        project_id: str,
        *,
        image_metadata: ImageMetadata | None,
        measurements: list[MeasurementRecord],
        active_calibration_profile_id: str | None = None,
    ) -> ProjectSummary:
        """Persist active workspace image metadata and measurements into `project_id`."""
        with self.db.session_scope() as session:
            proj = session.get(ProjectModel, project_id)
            if proj is None:
                raise KeyError(f"Project not found: {project_id}")

            proj.active_calibration_profile_id = active_calibration_profile_id
            proj.updated_at = datetime.now(timezone.utc)

            session.execute(
                delete(ImageRecordModel).where(ImageRecordModel.project_id == project_id)
            )
            assoc_img_id: str | None = None
            if image_metadata is not None:
                img_id = image_metadata.image_id
                existing_img = session.get(ImageRecordModel, img_id)
                if existing_img is not None and existing_img.project_id != project_id:
                    img_id = f"IMG-{uuid4().hex[:8].upper()}"
                assoc_img_id = img_id
                img_row = ImageRecordModel(
                    image_id=img_id,
                    project_id=project_id,
                    filename=image_metadata.filename,
                    file_path=str(image_metadata.file_path)
                    if image_metadata.file_path is not None
                    else None,
                    width=int(image_metadata.width),
                    height=int(image_metadata.height),
                    channels=int(image_metadata.channels),
                    camera_identifier=image_metadata.camera_identifier,
                    capture_timestamp=_ensure_utc(image_metadata.capture_timestamp),
                    extra_attributes_json=json.dumps(image_metadata.extra_attributes or {}),
                )
                session.add(img_row)

            session.execute(
                delete(MeasurementRecordModel).where(
                    MeasurementRecordModel.project_id == project_id
                )
            )
            for idx, rec in enumerate(measurements):
                orm_meas = MeasurementRepository.to_orm(
                    rec, project_id=project_id, sort_order=idx
                )
                if orm_meas.associated_image_id is None and assoc_img_id is not None:
                    orm_meas.associated_image_id = assoc_img_id
                existing_meas = session.get(
                    MeasurementRecordModel, orm_meas.measurement_id
                )
                if existing_meas is not None and existing_meas.project_id != project_id:
                    orm_meas.measurement_id = f"M-{uuid4().hex[:6].upper()}"
                session.add(orm_meas)

            session.flush()
            session.refresh(proj)
            return self._to_summary(proj)

    def load_project_snapshot(self, project_id: str) -> ProjectSnapshot:
        """Load a complete ProjectSnapshot (metadata, images, measurements) from SQLite."""
        with self.db.session_scope() as session:
            proj = session.get(ProjectModel, project_id)
            if proj is None:
                raise KeyError(f"Project not found: {project_id}")
            summary = self._to_summary(proj)
            images = [ImageRecordRepository._to_domain(img) for img in proj.images]
            measurements = [
                MeasurementRepository.to_domain(m) for m in proj.measurements
            ]
            return ProjectSnapshot(
                project=summary,
                images=images,
                measurements=measurements,
            )

    def get_summary(self, project_id: str) -> ProjectSummary | None:
        """Return ProjectSummary for `project_id`, or None if not found."""
        with self.db.session_scope() as session:
            proj = session.get(ProjectModel, project_id)
            if proj is None:
                return None
            return self._to_summary(proj)

    def list_summaries(self) -> list[ProjectSummary]:
        """List all saved projects ordered by most recently updated first."""
        with self.db.session_scope() as session:
            stmt = select(ProjectModel).order_by(ProjectModel.updated_at.desc())
            rows = session.scalars(stmt).all()
            return [self._to_summary(r) for r in rows]

    def delete_project(self, project_id: str) -> bool:
        """Delete a project and cascade-delete its image and measurement records."""
        with self.db.session_scope() as session:
            proj = session.get(ProjectModel, project_id)
            if proj is None:
                return False
            session.delete(proj)
            return True
