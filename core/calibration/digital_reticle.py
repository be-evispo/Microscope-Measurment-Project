"""Digital Reticle Renderer and Dynamic Physical Scaling Engine (Section 6).

Generates a non-destructive, software-rendered measurement reference overlay
driven strictly by the active validated CalibrationSnapshot. Supports 5 reticle
types (Crosshair, Horizontal Ruler, Vertical Ruler, Cartesian Grid, Full Reticle),
anisotropic X/Y scales, rotation, opacity, major/minor physical divisions, and
both image-coordinate and screen-coordinate alignment.

Never modifies the underlying microscope image buffer.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from app.constants import MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, unit_to_um_factor
from core.measurement.coordinate_transform import CoordinateTransform, Point2D


class ReticleType(StrEnum):
    """Supported digital reticle overlay geometries."""

    CROSSHAIR = "crosshair"
    HORIZONTAL_RULER = "horizontal_ruler"
    VERTICAL_RULER = "vertical_ruler"
    CARTESIAN_GRID = "cartesian_grid"
    FULL_RETICLE = "full_reticle"


class ReticleAlignment(StrEnum):
    """Coordinate reference frame for anchoring the digital reticle."""

    IMAGE = "image"
    SCREEN = "screen"


@dataclass
class DigitalReticleConfig:
    """Configuration state for the Digital Reticle overlay."""

    enabled: bool = False
    reticle_type: ReticleType = ReticleType.FULL_RETICLE
    unit: MeasurementUnit = MeasurementUnit.MICROMETER
    major_division: float = 100.0
    minor_division: float = 10.0
    line_thickness: float = 1.2
    opacity: float = 0.78
    rotation_deg: float = 0.0
    center_position: Point2D | None = None
    offset_x_px: float = 0.0
    offset_y_px: float = 0.0
    show_labels: bool = True
    show_minor_ticks: bool = True
    alignment: ReticleAlignment = ReticleAlignment.IMAGE
    color_hex: str = "#00E5FF"

    def __post_init__(self) -> None:
        if isinstance(self.reticle_type, str):
            self.reticle_type = ReticleType(self.reticle_type)
        if isinstance(self.unit, str):
            self.unit = MeasurementUnit(self.unit)
        if self.unit not in (MeasurementUnit.MICROMETER, MeasurementUnit.MILLIMETER):
            self.unit = MeasurementUnit.MICROMETER
        if isinstance(self.alignment, str):
            self.alignment = ReticleAlignment(self.alignment)
        self.major_division = max(0.001, float(self.major_division))
        self.minor_division = max(0.0001, min(self.major_division, float(self.minor_division)))
        self.line_thickness = max(0.5, min(6.0, float(self.line_thickness)))
        self.opacity = max(0.05, min(1.0, float(self.opacity)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "reticle_type": self.reticle_type.value,
            "unit": self.unit.value,
            "major_division": float(self.major_division),
            "minor_division": float(self.minor_division),
            "line_thickness": float(self.line_thickness),
            "opacity": float(self.opacity),
            "rotation_deg": float(self.rotation_deg),
            "center_position": (
                {"x": self.center_position.x, "y": self.center_position.y}
                if self.center_position is not None
                else None
            ),
            "offset_x_px": float(self.offset_x_px),
            "offset_y_px": float(self.offset_y_px),
            "show_labels": bool(self.show_labels),
            "show_minor_ticks": bool(self.show_minor_ticks),
            "alignment": self.alignment.value,
            "color_hex": self.color_hex,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DigitalReticleConfig:
        cp_raw = data.get("center_position")
        cp = (
            Point2D(float(cp_raw["x"]), float(cp_raw["y"]))
            if isinstance(cp_raw, dict) and "x" in cp_raw and "y" in cp_raw
            else None
        )
        return cls(
            enabled=bool(data.get("enabled", False)),
            reticle_type=ReticleType(data.get("reticle_type", ReticleType.FULL_RETICLE.value)),
            unit=MeasurementUnit(data.get("unit", MeasurementUnit.MICROMETER.value)),
            major_division=float(data.get("major_division", 100.0)),
            minor_division=float(data.get("minor_division", 10.0)),
            line_thickness=float(data.get("line_thickness", 1.2)),
            opacity=float(data.get("opacity", 0.78)),
            rotation_deg=float(data.get("rotation_deg", 0.0)),
            center_position=cp,
            offset_x_px=float(data.get("offset_x_px", 0.0)),
            offset_y_px=float(data.get("offset_y_px", 0.0)),
            show_labels=bool(data.get("show_labels", True)),
            show_minor_ticks=bool(data.get("show_minor_ticks", True)),
            alignment=ReticleAlignment(data.get("alignment", ReticleAlignment.IMAGE.value)),
            color_hex=str(data.get("color_hex", "#00E5FF")),
        )


@dataclass(frozen=True)
class ReticleSpacingMetrics:
    """Computed pixel and viewport spacing for major and minor reticle divisions."""

    is_calibrated_valid: bool
    unit: MeasurementUnit
    major_division_phys: float
    minor_division_phys: float
    major_step_x_image_px: float
    major_step_y_image_px: float
    minor_step_x_image_px: float
    minor_step_y_image_px: float
    major_step_x_viewport_px: float
    major_step_y_viewport_px: float
    minor_step_x_viewport_px: float
    minor_step_y_viewport_px: float
    center_viewport: Point2D
    center_image: Point2D


class DigitalReticleRenderer:
    """Computes calibrated physical reticle geometry and renders it via QPainter."""

    @staticmethod
    def compute_spacing(
        config: DigitalReticleConfig,
        snapshot: CalibrationSnapshot | None,
        transform: CoordinateTransform,
        image_dimensions: tuple[int, int],
        viewport_dimensions: tuple[int, int] = (800, 600),
    ) -> ReticleSpacingMetrics:
        """Compute exact image-space and viewport-space division intervals from active calibration.

        Example (Section 6):
            Calibration: 1 pixel = 2 µm
            Minor division: 10 µm -> 5.0 image pixels
            Major division: 100 µm -> 50.0 image pixels
        """
        img_w, img_h = image_dimensions
        vp_w, vp_h = viewport_dimensions

        if config.alignment == ReticleAlignment.IMAGE:
            base_cx = config.center_position.x if config.center_position is not None else (img_w * 0.5)
            base_cy = config.center_position.y if config.center_position is not None else (img_h * 0.5)
            center_img = Point2D(base_cx + config.offset_x_px, base_cy + config.offset_y_px)
            center_vp = transform.image_to_viewport(center_img.x, center_img.y)
        else:
            base_vx = config.center_position.x if config.center_position is not None else (vp_w * 0.5)
            base_vy = config.center_position.y if config.center_position is not None else (vp_h * 0.5)
            center_vp = Point2D(base_vx + config.offset_x_px, base_vy + config.offset_y_px)
            center_img = transform.viewport_to_image(center_vp.x, center_vp.y)

        if snapshot is None or not snapshot.is_valid:
            return ReticleSpacingMetrics(
                is_calibrated_valid=False,
                unit=config.unit,
                major_division_phys=config.major_division,
                minor_division_phys=config.minor_division,
                major_step_x_image_px=0.0,
                major_step_y_image_px=0.0,
                minor_step_x_image_px=0.0,
                minor_step_y_image_px=0.0,
                major_step_x_viewport_px=0.0,
                major_step_y_viewport_px=0.0,
                minor_step_x_viewport_px=0.0,
                minor_step_y_viewport_px=0.0,
                center_viewport=center_vp,
                center_image=center_img,
            )

        um_per_unit = unit_to_um_factor(config.unit)
        major_um = config.major_division * um_per_unit
        minor_um = config.minor_division * um_per_unit

        sx_um = snapshot.scale_x_um_per_pixel
        sy_um = snapshot.scale_y_um_per_pixel

        maj_x_img = major_um / sx_um
        maj_y_img = major_um / sy_um
        min_x_img = minor_um / sx_um
        min_y_img = minor_um / sy_um

        zoom = transform.zoom
        return ReticleSpacingMetrics(
            is_calibrated_valid=True,
            unit=config.unit,
            major_division_phys=config.major_division,
            minor_division_phys=config.minor_division,
            major_step_x_image_px=maj_x_img,
            major_step_y_image_px=maj_y_img,
            minor_step_x_image_px=min_x_img,
            minor_step_y_image_px=min_y_img,
            major_step_x_viewport_px=maj_x_img * zoom,
            major_step_y_viewport_px=maj_y_img * zoom,
            minor_step_x_viewport_px=min_x_img * zoom,
            minor_step_y_viewport_px=min_y_img * zoom,
            center_viewport=center_vp,
            center_image=center_img,
        )

    @classmethod
    def render(
        cls,
        painter: QPainter,
        *,
        config: DigitalReticleConfig,
        snapshot: CalibrationSnapshot | None,
        transform: CoordinateTransform,
        image_dimensions: tuple[int, int],
        viewport_dimensions: tuple[int, int],
    ) -> ReticleSpacingMetrics | None:
        """Render the digital reticle onto `painter` without mutating any image buffer."""
        if not config.enabled:
            return None

        metrics = cls.compute_spacing(
            config=config,
            snapshot=snapshot,
            transform=transform,
            image_dimensions=image_dimensions,
            viewport_dimensions=viewport_dimensions,
        )

        if not metrics.is_calibrated_valid:
            cls._draw_uncalibrated_reticle_notice(painter, viewport_dimensions)
            return metrics

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Clip to image bounds when using IMAGE alignment and an image is loaded
        img_w, img_h = image_dimensions
        if config.alignment == ReticleAlignment.IMAGE and img_w > 0 and img_h > 0:
            tl = transform.image_to_viewport(0.0, 0.0)
            br = transform.image_to_viewport(float(img_w), float(img_h))
            painter.setClipRect(QRectF(QPointF(tl.x, tl.y), QPointF(br.x, br.y)))

        # Translate to reticle center in viewport space and apply rotation
        cx, cy = metrics.center_viewport.x, metrics.center_viewport.y
        painter.translate(QPointF(cx, cy))
        if abs(config.rotation_deg) > 1e-4:
            painter.rotate(config.rotation_deg)

        base_color = QColor(config.color_hex)
        alpha_main = int(round(config.opacity * 235))
        alpha_grid = int(round(config.opacity * 85))
        alpha_minor = int(round(config.opacity * 155))

        col_main = QColor(base_color.red(), base_color.green(), base_color.blue(), alpha_main)
        col_minor = QColor(base_color.red(), base_color.green(), base_color.blue(), alpha_minor)
        col_grid = QColor(base_color.red(), base_color.green(), base_color.blue(), alpha_grid)

        pen_main = QPen(col_main, config.line_thickness, Qt.PenStyle.SolidLine)
        pen_minor = QPen(col_minor, max(0.8, config.line_thickness * 0.75), Qt.PenStyle.SolidLine)
        pen_grid = QPen(col_grid, max(0.8, config.line_thickness * 0.65), Qt.PenStyle.DashLine)

        vp_w, vp_h = viewport_dimensions
        span = float(math.hypot(vp_w, vp_h) + 200.0)

        rtype = config.reticle_type
        if rtype == ReticleType.CROSSHAIR:
            painter.setPen(pen_main)
            painter.drawLine(QPointF(-span, 0.0), QPointF(span, 0.0))
            painter.drawLine(QPointF(0.0, -span), QPointF(0.0, span))
            painter.drawEllipse(QPointF(0.0, 0.0), 5.0, 5.0)

        elif rtype == ReticleType.HORIZONTAL_RULER:
            cls._draw_graduated_axis(
                painter,
                horizontal=True,
                span=span,
                metrics=metrics,
                config=config,
                pen_main=pen_main,
                pen_minor=pen_minor,
                col_main=col_main,
            )

        elif rtype == ReticleType.VERTICAL_RULER:
            cls._draw_graduated_axis(
                painter,
                horizontal=False,
                span=span,
                metrics=metrics,
                config=config,
                pen_main=pen_main,
                pen_minor=pen_minor,
                col_main=col_main,
            )

        elif rtype == ReticleType.CARTESIAN_GRID:
            cls._draw_cartesian_grid(
                painter,
                span=span,
                metrics=metrics,
                config=config,
                pen_main=pen_main,
                pen_grid=pen_grid,
                col_main=col_main,
            )

        elif rtype == ReticleType.FULL_RETICLE:
            cls._draw_cartesian_grid(
                painter,
                span=span,
                metrics=metrics,
                config=config,
                pen_main=pen_main,
                pen_grid=pen_grid,
                col_main=col_main,
                draw_labels=False,
            )
            cls._draw_graduated_axis(
                painter,
                horizontal=True,
                span=span,
                metrics=metrics,
                config=config,
                pen_main=pen_main,
                pen_minor=pen_minor,
                col_main=col_main,
            )
            cls._draw_graduated_axis(
                painter,
                horizontal=False,
                span=span,
                metrics=metrics,
                config=config,
                pen_main=pen_main,
                pen_minor=pen_minor,
                col_main=col_main,
            )
            # Concentric major rings at 1x, 2x, and 3x major division
            maj_rx = metrics.major_step_x_viewport_px
            maj_ry = metrics.major_step_y_viewport_px
            if maj_rx >= 8.0 and maj_ry >= 8.0:
                painter.setPen(pen_minor)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for ring_mult in (1, 2, 3):
                    painter.drawEllipse(
                        QPointF(0.0, 0.0),
                        maj_rx * ring_mult,
                        maj_ry * ring_mult,
                    )

        painter.restore()
        return metrics

    @classmethod
    def _draw_graduated_axis(
        cls,
        painter: QPainter,
        *,
        horizontal: bool,
        span: float,
        metrics: ReticleSpacingMetrics,
        config: DigitalReticleConfig,
        pen_main: QPen,
        pen_minor: QPen,
        col_main: QColor,
    ) -> None:
        painter.setPen(pen_main)
        if horizontal:
            painter.drawLine(QPointF(-span, 0.0), QPointF(span, 0.0))
            maj_step = metrics.major_step_x_viewport_px
            min_step = metrics.minor_step_x_viewport_px
        else:
            painter.drawLine(QPointF(0.0, -span), QPointF(0.0, span))
            maj_step = metrics.major_step_y_viewport_px
            min_step = metrics.minor_step_y_viewport_px

        # Minor ticks (skip if visually denser than 3 viewport pixels)
        if config.show_minor_ticks and min_step >= 3.0:
            painter.setPen(pen_minor)
            max_minor_steps = min(600, int(span / min_step) + 1)
            for idx in range(-max_minor_steps, max_minor_steps + 1):
                if idx == 0:
                    continue
                pos = idx * min_step
                if horizontal:
                    painter.drawLine(QPointF(pos, -4.0), QPointF(pos, 4.0))
                else:
                    painter.drawLine(QPointF(-4.0, pos), QPointF(4.0, pos))

        # Major ticks and physical unit labels
        if maj_step >= 8.0:
            painter.setPen(pen_main)
            font = QFont("Consolas", 7, QFont.Weight.DemiBold)
            painter.setFont(font)
            max_major_steps = min(200, int(span / maj_step) + 1)
            label_stride = 1 if maj_step >= 38.0 else max(1, int(math.ceil(38.0 / maj_step)))

            for idx in range(-max_major_steps, max_major_steps + 1):
                if idx == 0:
                    continue
                pos = idx * maj_step
                if horizontal:
                    painter.drawLine(QPointF(pos, -8.5), QPointF(pos, 8.5))
                else:
                    painter.drawLine(QPointF(-8.5, pos), QPointF(8.5, pos))

                if config.show_labels and (abs(idx) % label_stride == 0):
                    phys_val = abs(idx) * metrics.major_division_phys
                    lbl = f"{phys_val:g}{metrics.unit.value}"
                    painter.setPen(col_main)
                    if horizontal:
                        painter.drawText(QPointF(pos - 14.0, 20.0), lbl)
                    else:
                        painter.drawText(QPointF(11.0, pos + 4.0), lbl)
                    painter.setPen(pen_main)

    @classmethod
    def _draw_cartesian_grid(
        cls,
        painter: QPainter,
        *,
        span: float,
        metrics: ReticleSpacingMetrics,
        config: DigitalReticleConfig,
        pen_main: QPen,
        pen_grid: QPen,
        col_main: QColor,
        draw_labels: bool = True,
    ) -> None:
        maj_x = metrics.major_step_x_viewport_px
        maj_y = metrics.major_step_y_viewport_px

        painter.setPen(pen_grid)
        if maj_x >= 8.0:
            nx = min(150, int(span / maj_x) + 1)
            for idx in range(-nx, nx + 1):
                if idx == 0:
                    continue
                x = idx * maj_x
                painter.drawLine(QPointF(x, -span), QPointF(x, span))

        if maj_y >= 8.0:
            ny = min(150, int(span / maj_y) + 1)
            for idx in range(-ny, ny + 1):
                if idx == 0:
                    continue
                y = idx * maj_y
                painter.drawLine(QPointF(-span, y), QPointF(span, y))

        painter.setPen(pen_main)
        painter.drawLine(QPointF(-span, 0.0), QPointF(span, 0.0))
        painter.drawLine(QPointF(0.0, -span), QPointF(0.0, span))

        if draw_labels and config.show_labels and maj_x >= 25.0:
            font = QFont("Consolas", 7, QFont.Weight.DemiBold)
            painter.setFont(font)
            painter.setPen(col_main)
            painter.drawText(
                QPointF(8.0, -8.0),
                f"Grid: {metrics.major_division_phys:g} {metrics.unit.value}/div",
            )

    @staticmethod
    def _draw_uncalibrated_reticle_notice(
        painter: QPainter,
        viewport_dimensions: tuple[int, int],
    ) -> None:
        painter.save()
        vw, _ = viewport_dimensions
        rect = QRectF(max(30.0, vw * 0.5 - 190.0), 32.0, 380.0, 24.0)
        painter.fillRect(rect, QColor(28, 22, 16, 225))
        painter.setPen(QPen(QColor("#F59E0B"), 1.2))
        painter.drawRect(rect)
        painter.setPen(QColor("#FDE68A"))
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        painter.drawText(
            rect,
            Qt.AlignmentFlag.AlignCenter,
            "DIGITAL RETICLE STANDBY — VALID CALIBRATION REQUIRED",
        )
        painter.restore()
