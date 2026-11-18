"""Stateless QPainter renderer and text formatter for Dimension Annotations (Phase 5C.4.4).

Consumes prepared ``GeneratedAnnotationGeometry`` and ``GeometryDimension``
results, converting source-image coordinates via ``CoordinateTransform`` while
keeping text, arrowheads, markers, and stroke widths fixed in logical viewport pixels.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPolygonF

from core.geometry_overlay.annotation_geometry import (
    AnnotationArc,
    AnnotationGeometryStatus,
    AnnotationMarker,
    AnnotationMarkerType,
    AnnotationSegment,
    AnnotationSegmentRole,
    GeneratedAnnotationGeometry,
)
from core.geometry_overlay.geometry_models import DimensionStatus, GeometryDimension
from core.measurement.coordinate_transform import CoordinateTransform


@dataclass(frozen=True)
class PreparedDimensionAnnotation:
    """Immutable bundle prepared by controller/coordinator for stateless viewport painting."""

    generated: GeneratedAnnotationGeometry
    dimension: GeometryDimension
    definition_visible: bool = True
    annotation_visible: bool = True
    color: str = "#38BDF8"
    is_selected: bool = False
    is_locked: bool = False


def format_dimension_annotation_text(
    dimension: GeometryDimension,
    decimal_places: int = 2,
) -> str:
    """Format a GeometryDimension result for viewport annotation display."""
    dp = max(0, int(decimal_places))
    prefix = f"{dimension.label}: " if dimension.label else ""

    if dimension.status == DimensionStatus.INVALID_REFERENCE:
        return f"{prefix}Invalid reference"
    if dimension.status == DimensionStatus.NON_PARALLEL:
        return f"{prefix}Not parallel"
    if dimension.status == DimensionStatus.DEGENERATE:
        return f"{prefix}Degenerate"

    px = dimension.pixel_value
    if px is None or not math.isfinite(px):
        return f"{prefix}—"

    if dimension.status == DimensionStatus.ANISOTROPIC_AMBIGUOUS:
        return f"{prefix}{px:.{dp}f} px (anisotropic)"

    phys = dimension.physical_value
    if phys is not None and math.isfinite(phys):
        return f"{prefix}{phys:.{dp}f} {dimension.unit}"

    return f"{prefix}{px:.{dp}f} px (uncalibrated)"


class DimensionAnnotationRenderer:
    """Stateless QPainter renderer for prepared dimension annotations."""

    ARROW_LENGTH_PX: float = 8.5
    ARROW_HALF_WIDTH_PX: float = 3.5
    MARKER_RADIUS_PX: float = 3.5

    @classmethod
    def render(
        cls,
        painter: QPainter,
        annotations: Sequence[PreparedDimensionAnnotation],
        transform: CoordinateTransform,
        *,
        decimal_places: int = 2,
    ) -> None:
        """Paint all visible prepared dimension annotations onto `painter`."""
        if not annotations:
            return

        painter.save()
        for item in annotations:
            if not item.annotation_visible or not item.definition_visible:
                continue

            gen = item.generated
            dim = item.dimension
            base_color = QColor(item.color)
            if not base_color.isValid():
                base_color = QColor("#38BDF8")

            if (
                dim.status == DimensionStatus.INVALID_REFERENCE
                or gen.status == AnnotationGeometryStatus.INVALID_REFERENCE
            ):
                if gen.text_anchor is not None:
                    vp_anchor = transform.image_to_viewport(gen.text_anchor.x, gen.text_anchor.y)
                    cls._draw_label_badge(
                        painter,
                        vp_anchor.x,
                        vp_anchor.y,
                        format_dimension_annotation_text(dim, decimal_places),
                        QColor("#F87171"),
                    )
                continue

            if gen.status in (
                AnnotationGeometryStatus.VALID,
                AnnotationGeometryStatus.DEGENERATE,
                AnnotationGeometryStatus.NON_PARALLEL,
            ):
                for seg in gen.segments:
                    cls._draw_segment(
                        painter,
                        seg,
                        transform,
                        base_color,
                        is_selected=item.is_selected,
                        is_locked=item.is_locked,
                    )
                for arc in gen.arcs:
                    cls._draw_arc(
                        painter, arc, transform, base_color, is_selected=item.is_selected
                    )
                for marker in gen.markers:
                    cls._draw_marker(painter, marker, transform, base_color)

                if gen.text_anchor is not None:
                    vp_anchor = transform.image_to_viewport(gen.text_anchor.x, gen.text_anchor.y)
                    text = format_dimension_annotation_text(dim, decimal_places)
                    if item.is_locked:
                        text = f"{text} [LOCK]"
                    cls._draw_label_badge(
                        painter,
                        vp_anchor.x,
                        vp_anchor.y,
                        text,
                        base_color,
                        is_selected=item.is_selected,
                    )

        painter.restore()

    @classmethod
    def _draw_segment(
        cls,
        painter: QPainter,
        seg: AnnotationSegment,
        transform: CoordinateTransform,
        color: QColor,
        *,
        is_selected: bool = False,
        is_locked: bool = False,
    ) -> None:
        p1 = transform.image_to_viewport(seg.start.x, seg.start.y)
        p2 = transform.image_to_viewport(seg.end.x, seg.end.y)

        if seg.role == AnnotationSegmentRole.DIMENSION_LINE:
            style = Qt.PenStyle.DashLine if is_locked else Qt.PenStyle.SolidLine
            pen = QPen(color, 2.3 if is_selected else 1.5, style)
        elif seg.role == AnnotationSegmentRole.EXTENSION_LINE:
            ext_color = QColor(color)
            ext_color.setAlpha(175)
            pen = QPen(ext_color, 1.0, Qt.PenStyle.SolidLine)
        elif seg.role == AnnotationSegmentRole.LEADER_LINE:
            pen = QPen(color, 1.2, Qt.PenStyle.SolidLine)
        elif seg.role == AnnotationSegmentRole.REFERENCE_LINE:
            ref_color = QColor(color)
            ref_color.setAlpha(185)
            pen = QPen(ref_color, 1.1, Qt.PenStyle.DashLine)
        else:  # AUXILIARY_LINE
            aux_color = QColor(color)
            aux_color.setAlpha(185)
            pen = QPen(aux_color, 1.2, Qt.PenStyle.DashLine)

        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(QPointF(p1.x, p1.y), QPointF(p2.x, p2.y))

    @classmethod
    def _draw_arc(
        cls,
        painter: QPainter,
        arc: AnnotationArc,
        transform: CoordinateTransform,
        color: QColor,
        *,
        is_selected: bool = False,
    ) -> None:
        c_vp = transform.image_to_viewport(arc.center.x, arc.center.y)
        r_vp = transform.image_distance_to_viewport(arc.radius)
        if r_vp <= 0.5:
            return

        rect = QRectF(c_vp.x - r_vp, c_vp.y - r_vp, 2.0 * r_vp, 2.0 * r_vp)
        span_deg = (arc.end_angle_deg - arc.start_angle_deg) % 360.0
        # Image +Y is downward, whereas Qt drawArc angles are CCW from +X (upward is +).
        qt_start = int(round(-arc.start_angle_deg * 16.0))
        qt_span = int(round((span_deg if arc.clockwise else -span_deg) * 16.0))

        painter.setPen(QPen(color, 2.2 if is_selected else 1.4, Qt.PenStyle.SolidLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(rect, qt_start, qt_span)

    @classmethod
    def _draw_marker(
        cls,
        painter: QPainter,
        marker: AnnotationMarker,
        transform: CoordinateTransform,
        color: QColor,
    ) -> None:
        vp = transform.image_to_viewport(marker.position.x, marker.position.y)
        x, y = vp.x, vp.y
        r = cls.MARKER_RADIUS_PX

        if marker.marker_type == AnnotationMarkerType.ARROW:
            ang = math.radians(marker.angle_deg or 0.0)
            ux, uy = math.cos(ang), math.sin(ang)
            nx, ny = -uy, ux
            tip = QPointF(x, y)
            base_x = x - ux * cls.ARROW_LENGTH_PX
            base_y = y - uy * cls.ARROW_LENGTH_PX
            p_left = QPointF(base_x + nx * cls.ARROW_HALF_WIDTH_PX, base_y + ny * cls.ARROW_HALF_WIDTH_PX)
            p_right = QPointF(base_x - nx * cls.ARROW_HALF_WIDTH_PX, base_y - ny * cls.ARROW_HALF_WIDTH_PX)
            painter.setPen(QPen(color, 1.0))
            painter.setBrush(QBrush(color))
            painter.drawPolygon(QPolygonF([tip, p_left, p_right]))
            return

        if marker.marker_type == AnnotationMarkerType.ENDPOINT:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(color))
            painter.drawEllipse(QPointF(x, y), 2.5, 2.5)
            return

        if marker.marker_type == AnnotationMarkerType.CENTER:
            painter.setPen(QPen(color, 1.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawLine(QPointF(x - r, y), QPointF(x + r, y))
            painter.drawLine(QPointF(x, y - r), QPointF(x, y + r))
            return

        if marker.marker_type == AnnotationMarkerType.PROJECTION:
            painter.setPen(QPen(color, 1.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(x - r, y - r, 2.0 * r, 2.0 * r))
            return

        if marker.marker_type == AnnotationMarkerType.INTERSECTION:
            painter.setPen(QPen(color, 1.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawLine(QPointF(x - r, y - r), QPointF(x + r, y + r))
            painter.drawLine(QPointF(x - r, y + r), QPointF(x + r, y - r))
            return

        # ORIGIN
        painter.setPen(QPen(color, 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(x, y), r, r)

    @staticmethod
    def _draw_label_badge(
        painter: QPainter,
        anchor_x: float,
        anchor_y: float,
        text: str,
        color: QColor,
        *,
        is_selected: bool = False,
    ) -> None:
        font = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        w = fm.horizontalAdvance(text) + 12
        h = fm.height() + 6
        rect = QRectF(anchor_x - w * 0.5, anchor_y - h * 0.5, float(w), float(h))

        painter.fillRect(rect, QColor(28, 34, 44, 235) if is_selected else QColor(20, 23, 28, 220))
        painter.setPen(QPen(QColor("#FFFFFF") if is_selected else color, 1.8 if is_selected else 1.1))
        painter.drawRect(rect)
        painter.setPen(QColor("#FFFFFF") if is_selected else QColor("#F0F6FC"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
