"""Domain models, enums, unit helpers, and immutable snapshots for QC Inspection (v1.2.0)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
import math
from typing import Any
from uuid import uuid4

from app.constants import MeasurementToolType, MeasurementUnit, UNIT_TO_MM_FACTOR


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


SUPPORTED_INSPECTION_UNITS: tuple[MeasurementUnit, ...] = (
    MeasurementUnit.MILLIMETER,
    MeasurementUnit.MICROMETER,
    MeasurementUnit.INCH,
)


def normalize_inspection_unit(unit: MeasurementUnit | str) -> MeasurementUnit:
    """Normalize a string or MeasurementUnit to one of the supported dimensional QC units."""
    if isinstance(unit, MeasurementUnit):
        u = unit
    else:
        raw = str(unit).strip()
        lower = raw.lower()
        if lower in ("um", "µm", "micrometer", "micrometers"):
            u = MeasurementUnit.MICROMETER
        elif lower in ("mm", "millimeter", "millimeters"):
            u = MeasurementUnit.MILLIMETER
        elif lower in ("in", "inch", "inches"):
            u = MeasurementUnit.INCH
        else:
            u = MeasurementUnit(raw)
    if u not in SUPPORTED_INSPECTION_UNITS:
        raise ValueError(
            f"Unsupported QC inspection unit '{u.value}'. Supported units: mm, µm, in."
        )
    return u


def to_canonical_mm(value: float, unit: MeasurementUnit | str) -> float:
    """Convert a dimensional value in `unit` into canonical millimeters (mm)."""
    if not math.isfinite(value):
        raise ValueError("Dimensional value must be finite (cannot be NaN or Inf).")
    u = normalize_inspection_unit(unit)
    return float(value) * float(UNIT_TO_MM_FACTOR[u])


def from_canonical_mm(value_mm: float, target_unit: MeasurementUnit | str) -> float:
    """Convert a canonical millimeter (mm) value into `target_unit`."""
    if not math.isfinite(value_mm):
        raise ValueError("Millimeter value must be finite.")
    u = normalize_inspection_unit(target_unit)
    return float(value_mm) / float(UNIT_TO_MM_FACTOR[u])


def convert_inspection_unit(
    value: float,
    from_unit: MeasurementUnit | str,
    to_unit: MeasurementUnit | str,
) -> float:
    """Convert a dimensional value between supported QC units via canonical millimeters."""
    u_from = normalize_inspection_unit(from_unit)
    u_to = normalize_inspection_unit(to_unit)
    if u_from == u_to:
        if not math.isfinite(value):
            raise ValueError("Dimensional value must be finite.")
        return float(value)
    return from_canonical_mm(to_canonical_mm(value, u_from), u_to)


class InspectionProfileStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    ARCHIVED = "ARCHIVED"


class InspectionSessionStatus(StrEnum):
    DRAFT = "DRAFT"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class AttemptSelectionStatus(StrEnum):
    CANDIDATE = "CANDIDATE"
    SELECTED = "SELECTED"
    REJECTED = "REJECTED"


class EvaluationResult(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    PENDING = "PENDING"
    INVALID = "INVALID"


class OverallInspectionResult(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCOMPLETE = "INCOMPLETE"
    INVALID = "INVALID"


@dataclass
class InspectionProfile:
    """Reusable dimensional inspection specification supporting immutable versioned revisions."""

    profile_code: str
    profile_name: str
    product_name: str = ""
    description: str = ""
    id: str = field(default_factory=lambda: f"IPRF-{uuid4().hex[:8].upper()}")
    active_version_id: str | None = None
    status: InspectionProfileStatus = InspectionProfileStatus.ACTIVE
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)


@dataclass
class InspectionProfileVersion:
    """Immutable specification revision referenced by inspection batches and snapshots."""

    profile_id: str
    version_number: int
    revision_description: str = "Initial release"
    created_by: str = "System"
    approval_status: str = "APPROVED"
    id: str = field(default_factory=lambda: f"IPVER-{uuid4().hex[:8].upper()}")
    created_at: datetime = field(default_factory=_utc_now)
    characteristics: list[InspectionCharacteristic] = field(default_factory=list)


@dataclass
class InspectionCharacteristic:
    """Individual dimensional requirement with nominal dimension and asymmetric tolerances."""

    profile_version_id: str
    characteristic_code: str
    characteristic_name: str
    measurement_type: MeasurementToolType
    nominal_value: float
    lower_tolerance: float
    upper_tolerance: float
    unit: MeasurementUnit = MeasurementUnit.MILLIMETER
    description: str = ""
    required: bool = True
    sequence: int = 1
    active: bool = True
    id: str = field(default_factory=lambda: f"ICHAR-{uuid4().hex[:8].upper()}")

    def __post_init__(self) -> None:
        if isinstance(self.measurement_type, str):
            self.measurement_type = MeasurementToolType(self.measurement_type)
        self.unit = normalize_inspection_unit(self.unit)
        self.nominal_value = float(self.nominal_value)
        self.lower_tolerance = float(self.lower_tolerance)
        self.upper_tolerance = float(self.upper_tolerance)
        if not (
            math.isfinite(self.nominal_value)
            and math.isfinite(self.lower_tolerance)
            and math.isfinite(self.upper_tolerance)
        ):
            raise ValueError("Nominal value and tolerances must be finite numbers.")
        if self.lower_limit > self.upper_limit:
            raise ValueError(
                f"Invalid tolerance range for '{self.characteristic_name}': "
                f"lower limit ({self.lower_limit}) exceeds upper limit ({self.upper_limit})."
            )

    @property
    def lower_limit(self) -> float:
        return self.nominal_value + self.lower_tolerance

    @property
    def upper_limit(self) -> float:
        return self.nominal_value + self.upper_tolerance

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "profile_version_id": self.profile_version_id,
            "characteristic_code": self.characteristic_code,
            "characteristic_name": self.characteristic_name,
            "description": self.description,
            "measurement_type": self.measurement_type.value,
            "nominal_value": float(self.nominal_value),
            "lower_tolerance": float(self.lower_tolerance),
            "upper_tolerance": float(self.upper_tolerance),
            "lower_limit": float(self.lower_limit),
            "upper_limit": float(self.upper_limit),
            "unit": self.unit.value,
            "required": bool(self.required),
            "sequence": int(self.sequence),
            "active": bool(self.active),
        }


@dataclass
class InspectionBatch:
    """Groups one (single-part) or multiple physical samples under a pinned profile version."""

    batch_number: str
    profile_version_id: str
    product_name: str = ""
    lot_number: str = ""
    created_by: str = "Operator"
    status: str = "OPEN"
    id: str = field(default_factory=lambda: f"IBAT-{uuid4().hex[:8].upper()}")
    created_at: datetime = field(default_factory=_utc_now)


@dataclass
class InspectionSample:
    """Represents a single physical specimen within an InspectionBatch."""

    batch_id: str
    sample_number: int
    serial_number: str = ""
    status: str = "PENDING"
    id: str = field(default_factory=lambda: f"ISMP-{uuid4().hex[:8].upper()}")
    created_at: datetime = field(default_factory=_utc_now)


@dataclass
class InspectionSession:
    """Represents the inspection execution lifecycle for a single InspectionSample."""

    sample_id: str
    inspector: str = "Operator"
    inspection_date: datetime = field(default_factory=_utc_now)
    started_at: datetime = field(default_factory=_utc_now)
    completed_at: datetime | None = None
    status: InspectionSessionStatus = InspectionSessionStatus.IN_PROGRESS
    reviewer: str = ""
    approved_at: datetime | None = None
    id: str = field(default_factory=lambda: f"ISES-{uuid4().hex[:8].upper()}")
    snapshot: InspectionSnapshot | None = None

    @property
    def is_locked(self) -> bool:
        """Completed, approved, or rejected sessions are immutable."""
        return self.status in (
            InspectionSessionStatus.COMPLETED,
            InspectionSessionStatus.APPROVED,
            InspectionSessionStatus.REJECTED,
            InspectionSessionStatus.CANCELLED,
        )


@dataclass
class MeasurementAttempt:
    """Links an existing MeasurementRecord to an inspection characteristic without duplicating geometry."""

    inspection_session_id: str
    characteristic_id: str
    measurement_record_id: str
    attempt_number: int
    actual_value: float | None
    unit: str
    created_by: str = "Operator"
    selection_status: AttemptSelectionStatus = AttemptSelectionStatus.CANDIDATE
    calibration_reference: dict[str, Any] = field(default_factory=dict)
    provenance: dict[str, Any] = field(default_factory=dict)
    is_valid_measurement: bool = True
    invalid_reason: str = ""
    id: str = field(default_factory=lambda: f"IATT-{uuid4().hex[:8].upper()}")
    created_at: datetime = field(default_factory=_utc_now)


@dataclass
class CharacteristicEvaluation:
    """Snapshot evaluation of the explicitly selected MeasurementAttempt against specification limits."""

    inspection_session_id: str
    characteristic_id: str
    selected_attempt_id: str | None
    nominal_value_snapshot: float
    lower_tolerance_snapshot: float
    upper_tolerance_snapshot: float
    lower_limit_snapshot: float
    upper_limit_snapshot: float
    actual_value_snapshot: float | None
    deviation_snapshot: float | None
    unit_snapshot: str
    result: EvaluationResult = EvaluationResult.PENDING
    reason: str = ""
    id: str = field(default_factory=lambda: f"IEVAL-{uuid4().hex[:8].upper()}")
    evaluated_at: datetime = field(default_factory=_utc_now)


@dataclass(frozen=True)
class InspectionSnapshot:
    """Immutable historical record captured when an InspectionSession completes."""

    inspection_id: str
    batch_id: str
    batch_number: str
    sample_id: str
    sample_number: int
    serial_number: str
    profile_id: str
    profile_code: str
    profile_name: str
    profile_version_id: str
    version_number: int
    inspector: str
    overall_result: str
    characteristics: tuple[dict[str, Any], ...]
    evaluations: tuple[dict[str, Any], ...]
    attempts: tuple[dict[str, Any], ...]
    calibration_references: tuple[dict[str, Any], ...]
    completed_at: datetime = field(default_factory=_utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "inspection_id": self.inspection_id,
            "batch_id": self.batch_id,
            "batch_number": self.batch_number,
            "sample_id": self.sample_id,
            "sample_number": int(self.sample_number),
            "serial_number": self.serial_number,
            "profile_id": self.profile_id,
            "profile_code": self.profile_code,
            "profile_name": self.profile_name,
            "profile_version_id": self.profile_version_id,
            "version_number": int(self.version_number),
            "inspector": self.inspector,
            "overall_result": self.overall_result,
            "characteristics": list(self.characteristics),
            "evaluations": list(self.evaluations),
            "attempts": list(self.attempts),
            "calibration_references": list(self.calibration_references),
            "completed_at": self.completed_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> InspectionSnapshot:
        raw_dt = data.get("completed_at")
        dt = (
            datetime.fromisoformat(str(raw_dt))
            if raw_dt
            else _utc_now()
        )
        return cls(
            inspection_id=str(data["inspection_id"]),
            batch_id=str(data["batch_id"]),
            batch_number=str(data["batch_number"]),
            sample_id=str(data["sample_id"]),
            sample_number=int(data["sample_number"]),
            serial_number=str(data.get("serial_number", "")),
            profile_id=str(data["profile_id"]),
            profile_code=str(data.get("profile_code", "")),
            profile_name=str(data.get("profile_name", "")),
            profile_version_id=str(data["profile_version_id"]),
            version_number=int(data["version_number"]),
            inspector=str(data.get("inspector", "")),
            overall_result=str(data["overall_result"]),
            characteristics=tuple(data.get("characteristics", [])),
            evaluations=tuple(data.get("evaluations", [])),
            attempts=tuple(data.get("attempts", [])),
            calibration_references=tuple(data.get("calibration_references", [])),
            completed_at=dt,
        )
