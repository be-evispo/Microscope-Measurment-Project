"""SQLAlchemy 2.x ORM models for the QC Tolerance & Inspection System (v1.2.0)."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from database.models import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class InspectionProfileORM(Base):
    __tablename__ = "inspection_profiles"

    profile_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    profile_code: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    profile_name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    product_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    active_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="ACTIVE", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )


class InspectionProfileVersionORM(Base):
    __tablename__ = "inspection_profile_versions"
    __table_args__ = (
        UniqueConstraint("profile_id", "version_number", name="uq_profile_version_num"),
    )

    version_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    profile_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("inspection_profiles.profile_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    revision_description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_by: Mapped[str] = mapped_column(String(120), default="Operator", nullable=False)
    approval_status: Mapped[str] = mapped_column(String(32), default="APPROVED", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)


class InspectionCharacteristicORM(Base):
    __tablename__ = "inspection_characteristics"

    characteristic_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    profile_version_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("inspection_profile_versions.version_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    characteristic_code: Mapped[str] = mapped_column(String(64), nullable=False)
    characteristic_name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    measurement_type: Mapped[str] = mapped_column(String(64), nullable=False)
    nominal_value: Mapped[float] = mapped_column(Float, nullable=False)
    lower_tolerance: Mapped[float] = mapped_column(Float, nullable=False)
    upper_tolerance: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class InspectionBatchORM(Base):
    __tablename__ = "inspection_batches"

    batch_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    batch_number: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    product_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    lot_number: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    profile_version_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("inspection_profile_versions.version_id"),
        nullable=False,
        index=True,
    )
    created_by: Mapped[str] = mapped_column(String(120), default="Operator", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="OPEN", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)


class InspectionSampleORM(Base):
    __tablename__ = "inspection_samples"

    sample_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    batch_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("inspection_batches.batch_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sample_number: Mapped[int] = mapped_column(Integer, nullable=False)
    serial_number: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)


class InspectionSessionORM(Base):
    __tablename__ = "inspection_sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    sample_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("inspection_samples.sample_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    inspector: Mapped[str] = mapped_column(String(120), default="Operator", nullable=False)
    inspection_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="IN_PROGRESS", nullable=False)
    reviewer: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    snapshot_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class MeasurementAttemptORM(Base):
    __tablename__ = "inspection_measurement_attempts"
    __table_args__ = (
        UniqueConstraint(
            "inspection_session_id",
            "characteristic_id",
            "attempt_number",
            name="uq_session_char_attempt_num",
        ),
    )

    attempt_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    inspection_session_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("inspection_sessions.session_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    characteristic_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("inspection_characteristics.characteristic_id"),
        nullable=False,
        index=True,
    )
    measurement_record_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    actual_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    created_by: Mapped[str] = mapped_column(String(120), default="Operator", nullable=False)
    selection_status: Mapped[str] = mapped_column(String(24), default="CANDIDATE", nullable=False)
    calibration_reference_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    provenance_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    is_valid_measurement: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    invalid_reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)


class CharacteristicEvaluationORM(Base):
    __tablename__ = "inspection_characteristic_evaluations"
    __table_args__ = (
        UniqueConstraint(
            "inspection_session_id",
            "characteristic_id",
            name="uq_eval_session_char",
        ),
    )

    evaluation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    inspection_session_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("inspection_sessions.session_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    characteristic_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("inspection_characteristics.characteristic_id"),
        nullable=False,
    )
    selected_attempt_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("inspection_measurement_attempts.attempt_id"),
        nullable=True,
    )
    nominal_value_snapshot: Mapped[float] = mapped_column(Float, nullable=False)
    lower_tolerance_snapshot: Mapped[float] = mapped_column(Float, nullable=False)
    upper_tolerance_snapshot: Mapped[float] = mapped_column(Float, nullable=False)
    lower_limit_snapshot: Mapped[float] = mapped_column(Float, nullable=False)
    upper_limit_snapshot: Mapped[float] = mapped_column(Float, nullable=False)
    actual_value_snapshot: Mapped[float | None] = mapped_column(Float, nullable=True)
    deviation_snapshot: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit_snapshot: Mapped[str] = mapped_column(String(16), nullable=False)
    result: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)
