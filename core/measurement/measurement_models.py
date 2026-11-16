"""Data models for geometric measurements in MicroMeasure."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import uuid4

from app.constants import MeasurementToolType, MeasurementUnit, Palette
from core.calibration.calibration_models import CalibrationSnapshot
from core.measurement.coordinate_transform import Point2D


class QuantityKind(StrEnum):
    """Dimensional category of a measurement's primary quantity."""

    COORDINATE = "coordinate"
    LENGTH = "length"
    AREA = "area"
    ANGLE = "angle"


TOOL_QUANTITY_KIND: dict[MeasurementToolType, QuantityKind] = {
    MeasurementToolType.POINT: QuantityKind.COORDINATE,
    MeasurementToolType.DISTANCE: QuantityKind.LENGTH,
    MeasurementToolType.POLYLINE: QuantityKind.LENGTH,
    MeasurementToolType.HORIZONTAL_DISTANCE: QuantityKind.LENGTH,
    MeasurementToolType.VERTICAL_DISTANCE: QuantityKind.LENGTH,
    MeasurementToolType.PARALLEL_LINE: QuantityKind.LENGTH,
    MeasurementToolType.ANGLE: QuantityKind.ANGLE,
    MeasurementToolType.RECTANGLE: QuantityKind.AREA,
    MeasurementToolType.CIRCLE_CENTER: QuantityKind.LENGTH,
    MeasurementToolType.CIRCLE_THREE_POINT: QuantityKind.LENGTH,
    MeasurementToolType.RADIUS: QuantityKind.LENGTH,
    MeasurementToolType.DIAMETER: QuantityKind.LENGTH,
    MeasurementToolType.ELLIPSE: QuantityKind.AREA,
    MeasurementToolType.POLYGON: QuantityKind.AREA,
    MeasurementToolType.ARC: QuantityKind.LENGTH,
    MeasurementToolType.FREEHAND_AREA: QuantityKind.AREA,
}


@dataclass
class MeasurementRecord:
    """Complete record of a single geometric measurement in image coordinates.

    Raw floating-point coordinates and unrounded pixel/physical quantities are
    stored so calculations remain exact and reproducible across zoom, pan, or
    unit changes. Preserves an immutable CalibrationSnapshot when created with
    a valid calibration.
    """

    measurement_type: MeasurementToolType
    points: list[Point2D]
    pixel_value: float
    label: str = ""
    measurement_id: str = field(default_factory=lambda: f"M-{uuid4().hex[:6].upper()}")
    quantity_kind: QuantityKind = QuantityKind.LENGTH
    secondary_pixel_values: dict[str, float] = field(default_factory=dict)
    physical_value: float | None = None
    secondary_physical_values: dict[str, float] = field(default_factory=dict)
    unit: MeasurementUnit = MeasurementUnit.PIXEL
    calibration_profile_id: str | None = None
    calibration_snapshot: CalibrationSnapshot | None = None
    associated_image_id: str | None = None
    color: str = Palette.OVERLAY_DEFAULT
    visible: bool = True
    selected: bool = False
    is_automated: bool = False
    notes: str = ""
    label_offset: Point2D = field(default_factory=lambda: Point2D(10.0, -10.0))
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    parameters: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Hydrate calibration_snapshot from parameters if deserialized from legacy JSON
        if self.calibration_snapshot is None and isinstance(self.parameters, dict):
            snap_raw = self.parameters.get("calibration_snapshot")
            if isinstance(snap_raw, dict):
                try:
                    self.calibration_snapshot = CalibrationSnapshot.from_dict(snap_raw)
                except Exception:
                    pass
        elif self.calibration_snapshot is not None and isinstance(self.parameters, dict):
            self.parameters["calibration_snapshot"] = self.calibration_snapshot.to_dict()

    @property
    def is_calibrated(self) -> bool:
        """Return True if this measurement has an associated physical calibration."""
        if self.quantity_kind == QuantityKind.ANGLE:
            return True
        return self.physical_value is not None and self.unit != MeasurementUnit.PIXEL

    def unit_display_string(self) -> str:
        """Return appropriate unit string (e.g. 'deg', 'px', 'px²', 'mm', 'mm²')."""
        if self.quantity_kind == QuantityKind.ANGLE:
            return "deg"
        base = self.unit.value if self.is_calibrated else MeasurementUnit.PIXEL.value
        if self.quantity_kind == QuantityKind.AREA:
            return f"{base}²"
        return base

    def formatted_primary_value(self, decimals: int = 2) -> str:
        """Format the primary value and unit for display in UI tables or labels."""
        if self.quantity_kind == QuantityKind.COORDINATE and self.points:
            p = self.points[0]
            if self.is_calibrated and "phys_x" in self.secondary_physical_values:
                px = self.secondary_physical_values["phys_x"]
                py = self.secondary_physical_values["phys_y"]
                return f"({px:.{decimals}f}, {py:.{decimals}f}) {self.unit.value}"
            return f"({p.x:.{decimals}f}, {p.y:.{decimals}f}) px"

        if self.quantity_kind == QuantityKind.ANGLE:
            return f"{self.pixel_value:.{decimals}f}°"

        u_str = self.unit_display_string()
        if self.is_calibrated and self.physical_value is not None:
            return f"{self.physical_value:.{decimals}f} {u_str}"
        return f"{self.pixel_value:.{decimals}f} {u_str}"

    def formatted_overlay_summary(self, decimals: int = 2) -> str:
        """Return compact overlay label text combining label name and primary/secondary values."""
        prefix = f"{self.label}: " if self.label else ""
        primary = self.formatted_primary_value(decimals)

        if self.measurement_type in (
            MeasurementToolType.CIRCLE_CENTER,
            MeasurementToolType.CIRCLE_THREE_POINT,
        ):
            r_val = (
                self.secondary_physical_values.get("radius", 0.0)
                if self.is_calibrated
                else self.secondary_pixel_values.get("radius", 0.0)
            )
            u_lin = self.unit.value if self.is_calibrated else "px"
            return f"{prefix}D={primary} (R={r_val:.{decimals}f} {u_lin})"

        if self.measurement_type == MeasurementToolType.RECTANGLE:
            w_val = (
                self.secondary_physical_values.get("width", 0.0)
                if self.is_calibrated
                else self.secondary_pixel_values.get("width", 0.0)
            )
            h_val = (
                self.secondary_physical_values.get("height", 0.0)
                if self.is_calibrated
                else self.secondary_pixel_values.get("height", 0.0)
            )
            u_lin = self.unit.value if self.is_calibrated else "px"
            return f"{prefix}{w_val:.{decimals}f}×{h_val:.{decimals}f} {u_lin} (A={primary})"

        if self.measurement_type in (
            MeasurementToolType.POLYGON,
            MeasurementToolType.FREEHAND_AREA,
            MeasurementToolType.ELLIPSE,
        ):
            p_val = (
                self.secondary_physical_values.get("perimeter", 0.0)
                if self.is_calibrated
                else self.secondary_pixel_values.get("perimeter", 0.0)
            )
            u_lin = self.unit.value if self.is_calibrated else "px"
            return f"{prefix}A={primary} (P={p_val:.{decimals}f} {u_lin})"

        if self.measurement_type == MeasurementToolType.ARC:
            ang = self.secondary_pixel_values.get("central_angle_deg", 0.0)
            return f"{prefix}L={primary} ({ang:.1f}°)"

        return f"{prefix}{primary}"
