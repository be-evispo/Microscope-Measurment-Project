"""Calibration profile data structures and serialization helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
from typing import Any
from uuid import uuid4

from app.constants import UNIT_TO_MM_FACTOR, MeasurementUnit
from core.calibration.calibration_models import (
    CalibrationMode,
    CalibrationSnapshot,
    CalibrationStatus,
    um_to_unit_factor,
)
from core.calibration.optical_configuration import OpticalConfiguration
from core.measurement.coordinate_transform import Point2D


@dataclass
class CalibrationProfile:
    """Represents a physical-to-pixel calibration profile for a specific optical setup."""

    profile_name: str
    reference_distance: float = 1.0
    pixel_distance: float = 100.0
    unit: MeasurementUnit = MeasurementUnit.MILLIMETER
    camera_identifier: str = "Unknown"
    resolution: tuple[int, int] = (0, 0)
    magnification: str = ""
    notes: str = ""
    status: str = "Valid"
    profile_id: str = field(default_factory=lambda: f"CAL-{uuid4().hex[:6].upper()}")
    calibration_date: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    # Hybrid Calibration System extended fields (Section 4.3)
    camera_id: str | None = None
    working_distance_mm: float | None = None
    scale_x_um_per_pixel: float | None = None
    scale_y_um_per_pixel: float | None = None
    calibration_method: str = CalibrationMode.MANUAL.value
    reference_type: str = "stage_micrometer"
    reference_dimensions: dict[str, Any] = field(default_factory=dict)
    validation_status: str = CalibrationStatus.VALID.value
    validation_error: float | None = None
    version: int = 1
    transformation_matrix: list[list[float]] | None = None

    def __post_init__(self) -> None:
        if isinstance(self.unit, str):
            self.unit = MeasurementUnit(self.unit)
        self.resolution = (int(self.resolution[0]), int(self.resolution[1]))

        # Synchronize camera_id <-> camera_identifier
        if self.camera_id and (not self.camera_identifier or self.camera_identifier == "Unknown"):
            self.camera_identifier = str(self.camera_id)
        else:
            self.camera_id = self.camera_identifier

        # Derive X/Y µm/px scales from reference_distance/pixel_distance if not explicitly set
        if (
            self.scale_x_um_per_pixel is None
            and self.pixel_distance > 0
            and self.reference_distance > 0
            and self.unit != MeasurementUnit.PIXEL
        ):
            um_scale = self.factor_in_unit(MeasurementUnit.MICROMETER)
            self.scale_x_um_per_pixel = um_scale
            if self.scale_y_um_per_pixel is None:
                self.scale_y_um_per_pixel = um_scale
        elif self.scale_x_um_per_pixel is not None and self.scale_y_um_per_pixel is None:
            self.scale_y_um_per_pixel = float(self.scale_x_um_per_pixel)

    @property
    def calibration_factor(self) -> float:
        """Return scale factor (Physical Units per Pixel): Scale = Reference / Pixel Distance."""
        if self.pixel_distance <= 0:
            raise ValueError("Pixel distance must be strictly positive.")
        if self.reference_distance <= 0:
            raise ValueError("Reference physical distance must be strictly positive.")
        return self.reference_distance / self.pixel_distance

    @property
    def effective_scale_x_um_per_pixel(self) -> float:
        """Return validated X-axis physical scale in µm/pixel."""
        if self.scale_x_um_per_pixel is not None and self.scale_x_um_per_pixel > 0:
            return float(self.scale_x_um_per_pixel)
        return self.factor_in_unit(MeasurementUnit.MICROMETER)

    @property
    def effective_scale_y_um_per_pixel(self) -> float:
        """Return validated Y-axis physical scale in µm/pixel."""
        if self.scale_y_um_per_pixel is not None and self.scale_y_um_per_pixel > 0:
            return float(self.scale_y_um_per_pixel)
        return self.effective_scale_x_um_per_pixel

    @property
    def is_anisotropic(self) -> bool:
        """Return True if X and Y physical scales differ."""
        return not math.isclose(
            self.effective_scale_x_um_per_pixel,
            self.effective_scale_y_um_per_pixel,
            rel_tol=1e-6,
            abs_tol=1e-9,
        )

    def factor_in_unit(self, target_unit: MeasurementUnit) -> float:
        """Return scale factor expressed in `target_unit` per pixel."""
        base_factor = self.calibration_factor
        if target_unit == self.unit or target_unit == MeasurementUnit.PIXEL:
            return base_factor
        if self.unit == MeasurementUnit.PIXEL:
            raise ValueError("Calibration profile cannot have PIXEL as its physical reference unit.")
        mm_per_px = base_factor * UNIT_TO_MM_FACTOR[self.unit]
        return mm_per_px / UNIT_TO_MM_FACTOR[target_unit]

    def factor_x_in_unit(self, target_unit: MeasurementUnit) -> float:
        """Return X-axis scale factor expressed in `target_unit` per pixel."""
        if target_unit == MeasurementUnit.PIXEL:
            return 1.0
        if not self.is_anisotropic:
            return self.factor_in_unit(target_unit)
        return self.effective_scale_x_um_per_pixel * um_to_unit_factor(target_unit)

    def factor_y_in_unit(self, target_unit: MeasurementUnit) -> float:
        """Return Y-axis scale factor expressed in `target_unit` per pixel."""
        if target_unit == MeasurementUnit.PIXEL:
            return 1.0
        if not self.is_anisotropic:
            return self.factor_in_unit(target_unit)
        return self.effective_scale_y_um_per_pixel * um_to_unit_factor(target_unit)

    def pixels_to_physical(self, pixels: float, target_unit: MeasurementUnit | None = None) -> float:
        """Convert a linear pixel distance into physical units."""
        scale = self.factor_in_unit(target_unit) if target_unit is not None else self.calibration_factor
        return pixels * scale

    def pixel_area_to_physical(self, pixel_area: float, target_unit: MeasurementUnit | None = None) -> float:
        """Convert a 2D pixel area into squared physical units."""
        eff_unit = target_unit if target_unit is not None else self.unit
        if self.is_anisotropic and eff_unit != MeasurementUnit.PIXEL:
            sx = self.factor_x_in_unit(eff_unit)
            sy = self.factor_y_in_unit(eff_unit)
            return pixel_area * (sx * sy)
        scale = self.factor_in_unit(target_unit) if target_unit is not None else self.calibration_factor
        return pixel_area * (scale * scale)

    def segment_to_physical(
        self,
        p1: Point2D,
        p2: Point2D,
        target_unit: MeasurementUnit | None = None,
    ) -> float:
        """Convert a 2D segment in image pixels into physical length, accounting for X/Y anisotropy or affine transform."""
        eff_unit = target_unit if target_unit is not None else self.unit
        if eff_unit == MeasurementUnit.PIXEL:
            return p1.distance_to(p2)
        if not self.is_anisotropic and self.transformation_matrix is None:
            return self.pixels_to_physical(p1.distance_to(p2), eff_unit)
        snap = self.to_snapshot()
        return snap.distance_between_points(p1, p2, eff_unit)

    def optical_configuration(self, digital_zoom: float = 1.0) -> OpticalConfiguration:
        """Build an OpticalConfiguration fingerprint corresponding to this profile."""
        return OpticalConfiguration(
            camera_id=self.camera_identifier,
            resolution_width=self.resolution[0],
            resolution_height=self.resolution[1],
            digital_zoom=digital_zoom,
            crop_region=None,
            working_distance_mm=self.working_distance_mm,
            calibration_profile_id=self.profile_id,
            calibration_scale_um_per_pixel=self.effective_scale_x_um_per_pixel,
        )

    def to_snapshot(
        self,
        *,
        version: int | None = None,
        calibration_status: str | CalibrationStatus | None = None,
        reference_quality: float | None = None,
        is_profile_estimated: bool = False,
    ) -> CalibrationSnapshot:
        """Create an immutable CalibrationSnapshot from this profile."""
        status_str = (
            calibration_status.value
            if isinstance(calibration_status, CalibrationStatus)
            else str(calibration_status or self.validation_status or CalibrationStatus.VALID.value)
        )
        mat = (
            tuple(tuple(float(v) for v in row) for row in self.transformation_matrix)
            if self.transformation_matrix is not None
            else None
        )
        return CalibrationSnapshot(
            calibration_id=self.profile_id,
            version=int(version if version is not None else self.version),
            scale_x_um_per_pixel=self.effective_scale_x_um_per_pixel,
            scale_y_um_per_pixel=self.effective_scale_y_um_per_pixel,
            transformation_matrix=mat,
            calibration_method=self.calibration_method,
            calibration_status=status_str,
            camera_id=self.camera_identifier,
            image_resolution=self.resolution,
            working_distance_mm=self.working_distance_mm,
            reference_quality=reference_quality,
            timestamp=self.calibration_date,
            profile_id=self.profile_id,
            is_profile_estimated=is_profile_estimated,
        )

    def formatted_scale(
        self,
        target_unit_or_decimals: MeasurementUnit | int | None = None,
        decimals: int = 5,
    ) -> str:
        """Return human-readable scale summary (e.g., '0.00125 mm/px')."""
        if isinstance(target_unit_or_decimals, int):
            decimals = target_unit_or_decimals
            unit = self.unit
            factor = self.calibration_factor
        elif isinstance(target_unit_or_decimals, MeasurementUnit) and target_unit_or_decimals != MeasurementUnit.PIXEL:
            unit = target_unit_or_decimals
            factor = self.factor_in_unit(unit)
        else:
            unit = self.unit
            factor = self.calibration_factor
        if self.is_anisotropic:
            fx = self.factor_x_in_unit(unit)
            fy = self.factor_y_in_unit(unit)
            return f"X:{fx:.{decimals}f} Y:{fy:.{decimals}f} {unit.value}/px"
        return f"{factor:.{decimals}f} {unit.value}/px"

    def to_dict(self) -> dict[str, Any]:
        """Serialize CalibrationProfile to a JSON-compatible dictionary."""
        return {
            "profile_id": self.profile_id,
            "profile_name": self.profile_name,
            "camera_identifier": self.camera_identifier,
            "camera_id": self.camera_identifier,
            "resolution": [self.resolution[0], self.resolution[1]],
            "reference_distance": float(self.reference_distance),
            "pixel_distance": float(self.pixel_distance),
            "calibration_factor": float(self.calibration_factor),
            "unit": self.unit.value,
            "magnification": self.magnification,
            "calibration_date": self.calibration_date.isoformat(),
            "notes": self.notes,
            "status": self.status,
            "working_distance_mm": (
                float(self.working_distance_mm) if self.working_distance_mm is not None else None
            ),
            "scale_x_um_per_pixel": float(self.effective_scale_x_um_per_pixel),
            "scale_y_um_per_pixel": float(self.effective_scale_y_um_per_pixel),
            "calibration_method": self.calibration_method,
            "reference_type": self.reference_type,
            "reference_dimensions": dict(self.reference_dimensions),
            "validation_status": self.validation_status,
            "validation_error": (
                float(self.validation_error) if self.validation_error is not None else None
            ),
            "version": int(self.version),
            "transformation_matrix": self.transformation_matrix,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CalibrationProfile:
        """Hydrate a CalibrationProfile from a dictionary."""
        res_raw = data.get("resolution", [0, 0])
        res_tuple = (int(res_raw[0]), int(res_raw[1])) if len(res_raw) >= 2 else (0, 0)
        date_raw = data.get("calibration_date")
        try:
            cal_date = datetime.fromisoformat(str(date_raw)) if date_raw else datetime.now(timezone.utc)
        except ValueError:
            cal_date = datetime.now(timezone.utc)

        unit_val = MeasurementUnit(data.get("unit", MeasurementUnit.MILLIMETER.value))
        cam_ident = str(data.get("camera_identifier") or data.get("camera_id") or "Unknown")
        wd = data.get("working_distance_mm")
        sx = data.get("scale_x_um_per_pixel")
        sy = data.get("scale_y_um_per_pixel")
        val_err = data.get("validation_error")

        return cls(
            profile_id=str(data.get("profile_id") or f"CAL-{uuid4().hex[:6].upper()}"),
            profile_name=str(data["profile_name"]),
            camera_identifier=cam_ident,
            camera_id=cam_ident,
            resolution=res_tuple,
            reference_distance=float(data.get("reference_distance", 1.0)),
            pixel_distance=float(data.get("pixel_distance", 100.0)),
            unit=unit_val,
            magnification=str(data.get("magnification", "")),
            calibration_date=cal_date,
            notes=str(data.get("notes", "")),
            status=str(data.get("status", "Valid")),
            working_distance_mm=float(wd) if wd is not None else None,
            scale_x_um_per_pixel=float(sx) if sx is not None else None,
            scale_y_um_per_pixel=float(sy) if sy is not None else None,
            calibration_method=str(data.get("calibration_method", CalibrationMode.MANUAL.value)),
            reference_type=str(data.get("reference_type", "stage_micrometer")),
            reference_dimensions=dict(data.get("reference_dimensions") or {}),
            validation_status=str(data.get("validation_status", CalibrationStatus.VALID.value)),
            validation_error=float(val_err) if val_err is not None else None,
            version=int(data.get("version", 1)),
            transformation_matrix=data.get("transformation_matrix"),
        )
