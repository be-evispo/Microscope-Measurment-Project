"""SQLAlchemy 2.x ORM models for Projects, Images, Measurements, CalibrationProfiles, History, and Settings."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Declarative base for all MicroMeasure SQLite persistence models."""


class ProjectModel(Base):
    """Represents a saved microscope inspection project session."""

    __tablename__ = "projects"

    project_id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
        default=lambda: f"PRJ-{uuid4().hex[:6].upper()}",
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    part_number: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    operator_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    active_calibration_profile_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )

    images: Mapped[list[ImageRecordModel]] = relationship(
        "ImageRecordModel",
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="ImageRecordModel.capture_timestamp",
    )
    measurements: Mapped[list[MeasurementRecordModel]] = relationship(
        "MeasurementRecordModel",
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="MeasurementRecordModel.sort_order",
    )


class ImageRecordModel(Base):
    """Stores metadata and file path reference for an inspection image linked to a project."""

    __tablename__ = "image_records"

    image_id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        default=lambda: f"IMG-{uuid4().hex[:8].upper()}",
    )
    project_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    filename: Mapped[str] = mapped_column(String(260), nullable=False)
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    channels: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    camera_identifier: Mapped[str] = mapped_column(
        String(160), default="Static File", nullable=False
    )
    capture_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    extra_attributes_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)

    project: Mapped[ProjectModel | None] = relationship(
        "ProjectModel", back_populates="images"
    )


class MeasurementRecordModel(Base):
    """Stores a single geometric measurement in exact floating-point image coordinates."""

    __tablename__ = "measurement_records"

    measurement_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    associated_image_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    measurement_type: Mapped[str] = mapped_column(String(64), nullable=False)
    quantity_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    label: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    points_json: Mapped[str] = mapped_column(Text, nullable=False)
    pixel_value: Mapped[float] = mapped_column(Float, nullable=False)
    secondary_pixel_values_json: Mapped[str] = mapped_column(
        Text, default="{}", nullable=False
    )
    physical_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    secondary_physical_values_json: Mapped[str] = mapped_column(
        Text, default="{}", nullable=False
    )
    unit: Mapped[str] = mapped_column(String(16), default="px", nullable=False)
    calibration_profile_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    calibration_snapshot_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    color: Mapped[str] = mapped_column(String(16), default="#00E5FF", nullable=False)
    visible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_automated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    label_offset_json: Mapped[str] = mapped_column(
        Text, default='{"x": 10.0, "y": -10.0}', nullable=False
    )
    parameters_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )

    project: Mapped[ProjectModel] = relationship(
        "ProjectModel", back_populates="measurements"
    )


class CalibrationProfileModel(Base):
    """Stores a physical-to-pixel calibration profile in SQLite."""

    __tablename__ = "calibration_profiles"

    profile_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    profile_name: Mapped[str] = mapped_column(String(200), nullable=False)
    camera_identifier: Mapped[str] = mapped_column(
        String(160), default="Unknown", nullable=False
    )
    resolution_width: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    resolution_height: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    working_distance_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    reference_distance: Mapped[float] = mapped_column(Float, nullable=False)
    pixel_distance: Mapped[float] = mapped_column(Float, nullable=False)
    calibration_factor: Mapped[float] = mapped_column(Float, nullable=False)
    scale_x_um_per_pixel: Mapped[float | None] = mapped_column(Float, nullable=True)
    scale_y_um_per_pixel: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    magnification: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    calibration_method: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    reference_type: Mapped[str] = mapped_column(String(64), default="stage_micrometer", nullable=False)
    reference_dimensions_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    validation_status: Mapped[str] = mapped_column(String(32), default="valid", nullable=False)
    validation_error: Mapped[float | None] = mapped_column(Float, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    transformation_matrix_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    calibration_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="Valid", nullable=False)


class CalibrationHistoryModel(Base):
    """Append-only versioned calibration record history (Section 12).

    Historical calibration records are never overwritten when creating a new calibration.
    """

    __tablename__ = "calibration_history"

    history_id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        default=lambda: f"CHIST-{uuid4().hex[:8].upper()}",
    )
    calibration_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    profile_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    camera_id: Mapped[str] = mapped_column(String(160), default="Unknown", nullable=False)
    resolution_width: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    resolution_height: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    working_distance_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    scale_x_um_per_pixel: Mapped[float] = mapped_column(Float, nullable=False)
    scale_y_um_per_pixel: Mapped[float] = mapped_column(Float, nullable=False)
    calibration_method: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    calibration_status: Mapped[str] = mapped_column(String(32), default="valid", nullable=False)
    reference_quality: Mapped[float | None] = mapped_column(Float, nullable=True)
    snapshot_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )


class CalibrationValidationLogModel(Base):
    """Stores calibration validation and fusion audit records in SQLite."""

    __tablename__ = "calibration_validation_logs"

    validation_id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        default=lambda: f"CVAL-{uuid4().hex[:8].upper()}",
    )
    calibration_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    expected_scale_um: Mapped[float | None] = mapped_column(Float, nullable=True)
    measured_scale_um: Mapped[float | None] = mapped_column(Float, nullable=True)
    percentage_error: Mapped[float | None] = mapped_column(Float, nullable=True)
    warnings_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )


class ReferenceDetectionLogModel(Base):
    """Stores multi-reference detection results in SQLite."""

    __tablename__ = "reference_detection_logs"

    detection_id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        default=lambda: f"RDET-{uuid4().hex[:8].upper()}",
    )
    camera_id: Mapped[str] = mapped_column(String(160), default="Unknown", nullable=False)
    detected_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    accepted_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rejected_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    scale_x_um_per_pixel: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    scale_y_um_per_pixel: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    scale_variation_cv: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    residual_error_um: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )


class ApplicationSettingModel(Base):
    """Key-value store for persistent application settings in SQLite."""

    __tablename__ = "application_settings"

    setting_key: Mapped[str] = mapped_column(String(120), primary_key=True)
    setting_value_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )
