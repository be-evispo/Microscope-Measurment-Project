"""Core data models, states, modes, and immutable snapshots for Hybrid Calibration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
import math
from typing import Any
from uuid import uuid4

from app.constants import UNIT_TO_MM_FACTOR, MeasurementUnit
from core.measurement.coordinate_transform import Point2D


class CalibrationStatus(StrEnum):
    """Lifecycle and validation states of the microscope calibration subsystem."""

    UNCALIBRATED = "uncalibrated"
    DETECTING = "detecting"
    CALIBRATING = "calibrating"
    VALID = "valid"
    SUSPECTED_CHANGE = "suspected_change"
    INVALID = "invalid"
    REVALIDATION_REQUIRED = "revalidation_required"


class CalibrationMode(StrEnum):
    """Operating modes of the Hybrid Calibration Engine."""

    MANUAL = "manual"
    AUTOMATIC = "automatic"
    PROFILE = "profile"
    HYBRID = "hybrid"


def um_to_unit_factor(target_unit: MeasurementUnit) -> float:
    """Return conversion multiplier from micrometers (µm) to `target_unit`."""
    if target_unit == MeasurementUnit.MICROMETER:
        return 1.0
    if target_unit == MeasurementUnit.PIXEL:
        raise ValueError("Cannot convert physical micrometers to PIXEL without a pixel scale.")
    mm_per_um = UNIT_TO_MM_FACTOR[MeasurementUnit.MICROMETER]
    target_mm = UNIT_TO_MM_FACTOR[target_unit]
    return mm_per_um / target_mm


def unit_to_um_factor(source_unit: MeasurementUnit) -> float:
    """Return conversion multiplier from `source_unit` to micrometers (µm)."""
    if source_unit == MeasurementUnit.MICROMETER:
        return 1.0
    if source_unit == MeasurementUnit.PIXEL:
        raise ValueError("Cannot convert PIXEL to physical micrometers without a calibration scale.")
    return UNIT_TO_MM_FACTOR[source_unit] / UNIT_TO_MM_FACTOR[MeasurementUnit.MICROMETER]


@dataclass(frozen=True)
class CalibrationSnapshot:
    """Immutable calibration record captured and attached to each physical measurement.

    Guarantees that historical measurements retain their exact physical values and
    calibration provenance even if the microscope's optical configuration or active
    calibration changes later.
    """

    calibration_id: str = field(default_factory=lambda: f"CSNAP-{uuid4().hex[:8].upper()}")
    version: int = 1
    scale_x_um_per_pixel: float = 1.0
    scale_y_um_per_pixel: float = 1.0
    transformation_matrix: tuple[tuple[float, ...], ...] | None = None
    calibration_method: str = CalibrationMode.MANUAL.value
    calibration_status: str = CalibrationStatus.VALID.value
    camera_id: str = "Unknown"
    image_resolution: tuple[int, int] = (0, 0)
    working_distance_mm: float | None = None
    reference_quality: float | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    profile_id: str | None = None
    is_profile_estimated: bool = False

    def __post_init__(self) -> None:
        if self.scale_x_um_per_pixel <= 0 or self.scale_y_um_per_pixel <= 0:
            raise ValueError("CalibrationSnapshot X and Y scales (µm/pixel) must be strictly positive.")
        if self.transformation_matrix is not None:
            normalized = tuple(tuple(float(v) for v in row) for row in self.transformation_matrix)
            object.__setattr__(self, "transformation_matrix", normalized)
        res = (int(self.image_resolution[0]), int(self.image_resolution[1]))
        object.__setattr__(self, "image_resolution", res)

    @property
    def is_valid(self) -> bool:
        """Return True only if this snapshot represents a verified VALID calibration."""
        return (
            self.calibration_status == CalibrationStatus.VALID.value
            and self.scale_x_um_per_pixel > 0.0
            and self.scale_y_um_per_pixel > 0.0
        )

    @property
    def is_anisotropic(self) -> bool:
        """Return True if X and Y physical scales differ significantly."""
        return not math.isclose(
            self.scale_x_um_per_pixel,
            self.scale_y_um_per_pixel,
            rel_tol=1e-6,
            abs_tol=1e-9,
        )

    @property
    def isotropic_scale_um_per_pixel(self) -> float:
        """Return mean physical scale in µm/pixel."""
        return 0.5 * (self.scale_x_um_per_pixel + self.scale_y_um_per_pixel)

    def factor_x_in_unit(self, target_unit: MeasurementUnit) -> float:
        """Return X-axis scale factor in `target_unit` per pixel."""
        if target_unit == MeasurementUnit.PIXEL:
            return 1.0
        return self.scale_x_um_per_pixel * um_to_unit_factor(target_unit)

    def factor_y_in_unit(self, target_unit: MeasurementUnit) -> float:
        """Return Y-axis scale factor in `target_unit` per pixel."""
        if target_unit == MeasurementUnit.PIXEL:
            return 1.0
        return self.scale_y_um_per_pixel * um_to_unit_factor(target_unit)

    def factor_in_unit(self, target_unit: MeasurementUnit) -> float:
        """Return isotropic scale factor in `target_unit` per pixel."""
        if target_unit == MeasurementUnit.PIXEL:
            return 1.0
        return self.isotropic_scale_um_per_pixel * um_to_unit_factor(target_unit)

    def area_factor_in_unit(self, target_unit: MeasurementUnit) -> float:
        """Return 2D area scale factor in squared `target_unit` per pixel²."""
        if target_unit == MeasurementUnit.PIXEL:
            return 1.0
        conv = um_to_unit_factor(target_unit)
        if (
            self.transformation_matrix is not None
            and len(self.transformation_matrix) >= 2
            and len(self.transformation_matrix[0]) >= 2
            and len(self.transformation_matrix[1]) >= 2
        ):
            a00, a01 = self.transformation_matrix[0][0], self.transformation_matrix[0][1]
            a10, a11 = self.transformation_matrix[1][0], self.transformation_matrix[1][1]
            det_um2 = abs(a00 * a11 - a01 * a10)
            if det_um2 > 0:
                return det_um2 * (conv * conv)
        return (self.scale_x_um_per_pixel * conv) * (self.scale_y_um_per_pixel * conv)

    def point_to_physical_um(self, pt: Point2D) -> Point2D:
        """Transform an image-space pixel coordinate into calibrated physical coordinates (µm)."""
        if self.transformation_matrix is not None:
            mat = self.transformation_matrix
            if len(mat) == 2 and len(mat[0]) == 3:
                x_um = mat[0][0] * pt.x + mat[0][1] * pt.y + mat[0][2]
                y_um = mat[1][0] * pt.x + mat[1][1] * pt.y + mat[1][2]
                return Point2D(x_um, y_um)
            if len(mat) == 3 and len(mat[0]) == 3:
                denom = mat[2][0] * pt.x + mat[2][1] * pt.y + mat[2][2]
                if abs(denom) > 1e-12:
                    x_um = (mat[0][0] * pt.x + mat[0][1] * pt.y + mat[0][2]) / denom
                    y_um = (mat[1][0] * pt.x + mat[1][1] * pt.y + mat[1][2]) / denom
                    return Point2D(x_um, y_um)
        return Point2D(pt.x * self.scale_x_um_per_pixel, pt.y * self.scale_y_um_per_pixel)

    def point_to_unit(self, pt: Point2D, target_unit: MeasurementUnit) -> Point2D:
        """Transform an image-space pixel coordinate into `target_unit` coordinates."""
        if target_unit == MeasurementUnit.PIXEL:
            return pt
        pt_um = self.point_to_physical_um(pt)
        conv = um_to_unit_factor(target_unit)
        return Point2D(pt_um.x * conv, pt_um.y * conv)

    def distance_between_points(
        self,
        p1: Point2D,
        p2: Point2D,
        target_unit: MeasurementUnit = MeasurementUnit.MICROMETER,
    ) -> float:
        """Compute calibrated physical Euclidean distance between two image points."""
        if target_unit == MeasurementUnit.PIXEL:
            return p1.distance_to(p2)
        q1 = self.point_to_unit(p1, target_unit)
        q2 = self.point_to_unit(p2, target_unit)
        return q1.distance_to(q2)

    def to_dict(self) -> dict[str, Any]:
        """Serialize CalibrationSnapshot to a JSON-compatible dictionary."""
        return {
            "calibration_id": self.calibration_id,
            "version": int(self.version),
            "scale_x_um_per_pixel": float(self.scale_x_um_per_pixel),
            "scale_y_um_per_pixel": float(self.scale_y_um_per_pixel),
            "transformation_matrix": (
                [list(row) for row in self.transformation_matrix]
                if self.transformation_matrix is not None
                else None
            ),
            "calibration_method": self.calibration_method,
            "calibration_status": self.calibration_status,
            "camera_id": self.camera_id,
            "image_resolution": [self.image_resolution[0], self.image_resolution[1]],
            "working_distance_mm": (
                float(self.working_distance_mm) if self.working_distance_mm is not None else None
            ),
            "reference_quality": (
                float(self.reference_quality) if self.reference_quality is not None else None
            ),
            "timestamp": self.timestamp.isoformat(),
            "profile_id": self.profile_id,
            "is_profile_estimated": bool(self.is_profile_estimated),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CalibrationSnapshot:
        """Reconstruct an immutable CalibrationSnapshot from a dictionary."""
        res_raw = data.get("image_resolution", [0, 0])
        res = (int(res_raw[0]), int(res_raw[1])) if len(res_raw) >= 2 else (0, 0)
        ts_raw = data.get("timestamp")
        try:
            ts = datetime.fromisoformat(str(ts_raw)) if ts_raw else datetime.now(timezone.utc)
        except ValueError:
            ts = datetime.now(timezone.utc)
        mat_raw = data.get("transformation_matrix")
        mat = tuple(tuple(float(v) for v in row) for row in mat_raw) if mat_raw else None
        wd = data.get("working_distance_mm")
        rq = data.get("reference_quality")
        return cls(
            calibration_id=str(data.get("calibration_id") or f"CSNAP-{uuid4().hex[:8].upper()}"),
            version=int(data.get("version", 1)),
            scale_x_um_per_pixel=float(data.get("scale_x_um_per_pixel", 1.0)),
            scale_y_um_per_pixel=float(data.get("scale_y_um_per_pixel", data.get("scale_x_um_per_pixel", 1.0))),
            transformation_matrix=mat,
            calibration_method=str(data.get("calibration_method", CalibrationMode.MANUAL.value)),
            calibration_status=str(data.get("calibration_status", CalibrationStatus.VALID.value)),
            camera_id=str(data.get("camera_id", "Unknown")),
            image_resolution=res,
            working_distance_mm=float(wd) if wd is not None else None,
            reference_quality=float(rq) if rq is not None else None,
            timestamp=ts,
            profile_id=data.get("profile_id"),
            is_profile_estimated=bool(data.get("is_profile_estimated", False)),
        )
