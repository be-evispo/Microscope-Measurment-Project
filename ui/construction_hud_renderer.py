"""Stateless QPainter Construction HUD Renderer for interactive geometry creation (Phase 6.10.6C.2).

Renders a compact, read-only live dimensional readout near the cursor during
interactive Point, Line, Circle, and Rectangle construction. Reuses
``GeometryCalculator`` and the viewport's already-resolved ``DraftingPointResolution``
without duplicating constraint resolution or mutating any domain/database state.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from app.constants import MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot
from core.drafting_assistance.ortho_models import DraftingPointResolution, WinningConstraint
from core.drafting_assistance.snap_models import SnapMode
from core.geometry_overlay.geometry_calculator import GeometryCalculator
from core.geometry_overlay.geometry_models import (
    CircleGeometry,
    DimensionStatus,
    GeometryDimension,
    LineGeometry,
    RectangleGeometry,
)
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from ui.geometry_overlay_renderer import GeometryToolMode

_CALCULATOR = GeometryCalculator()

_SNAP_MODE_NAMES: dict[SnapMode, str] = {
    SnapMode.ENDPOINT: "Endpoint",
    SnapMode.MIDPOINT: "Midpoint",
    SnapMode.CENTER: "Center",
    SnapMode.QUADRANT: "Quadrant",
    SnapMode.INTERSECTION: "Intersection",
    SnapMode.PERPENDICULAR: "Perpendicular",
    SnapMode.TANGENT: "Tangent",
    SnapMode.NEAREST: "Nearest",
}


@dataclass(frozen=True)
class ConstructionHudState:
    """Immutable, transient presentation model for the interactive construction HUD."""

    tool_mode: GeometryToolMode
    lines: tuple[str, ...]
    anchor_img: Point2D
    constraint_label: str | None = None
    calibration_note: str | None = None
    is_constrained: bool = False


def format_constraint_label(resolution: DraftingPointResolution | None) -> str | None:
    """Derive a concise constraint tag solely from an existing DraftingPointResolution."""
    if resolution is None:
        return None
    winner = resolution.winning_constraint
    if winner == WinningConstraint.OSNAP:
        mode = resolution.snap_result.snap_mode
        mode_name = _SNAP_MODE_NAMES.get(mode, mode.value.capitalize()) if mode is not None else "Snap"
        return f"OSNAP: {mode_name}"
    if winner == WinningConstraint.OST_INTERSECTION:
        return "OST: Intersection"
    if winner == WinningConstraint.OST_GUIDE:
        return "OST"
    if winner == WinningConstraint.ORTHO:
        return "ORTHO"
    return "Raw"


def _fmt_dim_line(prefix: str, dim: GeometryDimension, dp: int) -> str:
    if dim.status == DimensionStatus.VALID and dim.physical_value is not None:
        return f"{prefix}: {dim.physical_value:.{dp}f} {dim.unit} ({dim.pixel_value:.{dp}f} px)"
    if dim.status == DimensionStatus.ANISOTROPIC_AMBIGUOUS:
        return f"{prefix}: {dim.pixel_value:.{dp}f} px (anisotropic)"
    return f"{prefix}: {dim.pixel_value:.{dp}f} px"


def build_construction_hud_state(
    *,
    tool_mode: GeometryToolMode,
    draft_points: Sequence[Point2D],
    resolution: DraftingPointResolution | None,
    calibration: CalibrationSnapshot | None = None,
    target_unit: MeasurementUnit = MeasurementUnit.MICROMETER,
    decimal_places: int = 2,
) -> ConstructionHudState | None:
    """Build a read-only ``ConstructionHudState`` using ``GeometryCalculator`` and resolved coordinates."""
    if resolution is None or tool_mode not in (
        GeometryToolMode.POINT,
        GeometryToolMode.LINE,
        GeometryToolMode.CIRCLE,
        GeometryToolMode.RECTANGLE,
    ):
        return None

    dp = max(0, int(decimal_places))
    pt = resolution.resolved_position
    cal = calibration if (calibration is not None and calibration.is_valid) else None
    unit_val = target_unit.value if isinstance(target_unit, MeasurementUnit) else str(target_unit)
    constraint_label = format_constraint_label(resolution)
    is_constrained = bool(resolution.is_constrained)
    cal_note: str | None = None

    # Point tool OR before first click of Line / Circle / Rectangle: show image coordinates
    if tool_mode == GeometryToolMode.POINT or not draft_points:
        lines = (
            f"Image X: {pt.x:.{dp}f} px",
            f"Image Y: {pt.y:.{dp}f} px",
        )
        return ConstructionHudState(
            tool_mode=tool_mode,
            lines=lines,
            anchor_img=pt,
            constraint_label=constraint_label,
            calibration_note=None,
            is_constrained=is_constrained,
        )

    p0 = draft_points[0]

    if tool_mode == GeometryToolMode.LINE:
        length_px = p0.distance_to(pt)
        if length_px <= 1e-12:
            len_line = (
                f"L: {0.0:.{dp}f} {unit_val} ({0.0:.{dp}f} px)"
                if cal is not None
                else f"L: {0.0:.{dp}f} px"
            )
            ang_line = f"∠: {0.0:.{dp}f}°"
        else:
            temp_line = LineGeometry(start=p0, end=pt)
            dim_len = _CALCULATOR.line_length(temp_line, cal, target_unit)
            dim_ang = _CALCULATOR.line_orientation(temp_line)
            len_line = _fmt_dim_line("L", dim_len, dp)
            ang_line = f"∠: {dim_ang.pixel_value:.{dp}f}°"
        return ConstructionHudState(
            tool_mode=tool_mode,
            lines=(len_line, ang_line),
            anchor_img=pt,
            constraint_label=constraint_label,
            calibration_note=cal_note,
            is_constrained=is_constrained,
        )

    if tool_mode == GeometryToolMode.CIRCLE:
        r_px = math.hypot(pt.x - p0.x, pt.y - p0.y)
        if r_px <= 1e-12:
            if cal is not None and cal.is_anisotropic:
                r_line = f"R: {0.0:.{dp}f} px (anisotropic)"
                d_line = f"Ø: {0.0:.{dp}f} px (anisotropic)"
                cal_note = "Anisotropic: px only"
            elif cal is not None:
                r_line = f"R: {0.0:.{dp}f} {unit_val} ({0.0:.{dp}f} px)"
                d_line = f"Ø: {0.0:.{dp}f} {unit_val} ({0.0:.{dp}f} px)"
            else:
                r_line = f"R: {0.0:.{dp}f} px"
                d_line = f"Ø: {0.0:.{dp}f} px"
        else:
            temp_circle = CircleGeometry(center=p0, radius=r_px)
            dim_r = _CALCULATOR.circle_radius(temp_circle, cal, target_unit)
            dim_d = _CALCULATOR.circle_diameter(temp_circle, cal, target_unit)
            r_line = _fmt_dim_line("R", dim_r, dp)
            d_line = _fmt_dim_line("Ø", dim_d, dp)
            if dim_r.status == DimensionStatus.ANISOTROPIC_AMBIGUOUS:
                cal_note = "Anisotropic: px only"
        return ConstructionHudState(
            tool_mode=tool_mode,
            lines=(r_line, d_line),
            anchor_img=pt,
            constraint_label=constraint_label,
            calibration_note=cal_note,
            is_constrained=is_constrained,
        )

    if tool_mode == GeometryToolMode.RECTANGLE:
        w_px = abs(pt.x - p0.x)
        h_px = abs(pt.y - p0.y)
        if w_px <= 1e-12 or h_px <= 1e-12:
            if cal is not None:
                w_phys = (
                    cal.distance_between_points(p0, Point2D(p0.x + w_px, p0.y), target_unit)
                    if w_px > 1e-12
                    else 0.0
                )
                h_phys = (
                    cal.distance_between_points(p0, Point2D(p0.x, p0.y + h_px), target_unit)
                    if h_px > 1e-12
                    else 0.0
                )
                w_line = f"W: {w_phys:.{dp}f} {unit_val} ({w_px:.{dp}f} px)"
                h_line = f"H: {h_phys:.{dp}f} {unit_val} ({h_px:.{dp}f} px)"
            else:
                w_line = f"W: {w_px:.{dp}f} px"
                h_line = f"H: {h_px:.{dp}f} px"
        else:
            temp_rect = RectangleGeometry(
                origin=Point2D(min(p0.x, pt.x), min(p0.y, pt.y)),
                width=w_px,
                height=h_px,
            )
            dim_w = _CALCULATOR.rectangle_width(temp_rect, cal, target_unit)
            dim_h = _CALCULATOR.rectangle_height(temp_rect, cal, target_unit)
            w_line = _fmt_dim_line("W", dim_w, dp)
            h_line = _fmt_dim_line("H", dim_h, dp)
        return ConstructionHudState(
            tool_mode=tool_mode,
            lines=(w_line, h_line),
            anchor_img=pt,
            constraint_label=constraint_label,
            calibration_note=cal_note,
            is_constrained=is_constrained,
        )

    return None


class ConstructionHudRenderer:
    """Stateless QPainter renderer for the interactive geometry construction HUD."""

    CURSOR_OFFSET_PX: float = 16.0
    EDGE_MARGIN_PX: float = 4.0
    PAD_X: float = 8.0
    PAD_Y: float = 5.0
    LINE_GAP: float = 2.0

    @classmethod
    def compute_hud_rect(
        cls,
        cursor_vp: Point2D,
        box_width: float,
        box_height: float,
        viewport_size: tuple[float, float],
    ) -> QRectF:
        """Position HUD 16 logical px below-right of cursor, flipping/clamping at edges."""
        vp_w, vp_h = float(viewport_size[0]), float(viewport_size[1])
        margin = cls.EDGE_MARGIN_PX
        offset = cls.CURSOR_OFFSET_PX

        bx = cursor_vp.x + offset
        by = cursor_vp.y + offset

        if vp_w > 0.0 and bx + box_width > vp_w - margin:
            bx = cursor_vp.x - offset - box_width
        if vp_h > 0.0 and by + box_height > vp_h - margin:
            by = cursor_vp.y - offset - box_height

        if vp_w > 0.0:
            bx = max(margin, min(bx, max(margin, vp_w - margin - box_width)))
        if vp_h > 0.0:
            by = max(margin, min(by, max(margin, vp_h - margin - box_height)))

        return QRectF(bx, by, box_width, box_height)

    @classmethod
    def render(
        cls,
        painter: QPainter,
        state: ConstructionHudState | None,
        transform: CoordinateTransform,
        viewport_size: tuple[float, float],
    ) -> QRectF | None:
        """Paint the read-only construction HUD in logical viewport coordinates."""
        if state is None or not state.lines:
            return None

        display_lines = list(state.lines)
        if state.constraint_label:
            display_lines.append(state.constraint_label)

        painter.save()
        font = QFont("Segoe UI", 8)
        painter.setFont(font)
        fm = painter.fontMetrics()

        max_w = max(fm.horizontalAdvance(line) for line in display_lines)
        line_h = float(fm.height())
        box_w = float(max_w) + 2.0 * cls.PAD_X
        box_h = len(display_lines) * line_h + max(0, len(display_lines) - 1) * cls.LINE_GAP + 2.0 * cls.PAD_Y

        cursor_vp = transform.image_to_viewport(state.anchor_img.x, state.anchor_img.y)
        rect = cls.compute_hud_rect(cursor_vp, box_w, box_h, viewport_size)

        border_color = QColor("#FACC15") if state.is_constrained else QColor("#38BDF8")
        painter.setPen(QPen(border_color, 1.0))
        painter.setBrush(QColor(18, 22, 28, 225))
        painter.drawRoundedRect(rect, 3.0, 3.0)

        y = rect.top() + cls.PAD_Y
        for idx, text in enumerate(display_lines):
            is_footer = state.constraint_label is not None and idx == len(display_lines) - 1
            if is_footer:
                painter.setPen(QColor("#FACC15") if state.is_constrained else QColor("#94A3B8"))
            else:
                painter.setPen(QColor("#F8FAFC"))
            line_rect = QRectF(rect.left() + cls.PAD_X, y, rect.width() - 2.0 * cls.PAD_X, line_h)
            painter.drawText(line_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
            y += line_h + cls.LINE_GAP

        painter.restore()
        return rect
