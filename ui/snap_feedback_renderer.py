"""Stateless QPainter renderer for Object Snap (OSNAP) visual feedback (Phase 6.1)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF

from core.drafting_assistance.snap_models import SnapMode, SnapResult
from core.measurement.coordinate_transform import CoordinateTransform

_SNAP_MODE_LABELS: dict[SnapMode, str] = {
    SnapMode.ENDPOINT: "Endpoint",
    SnapMode.MIDPOINT: "Midpoint",
    SnapMode.CENTER: "Center",
    SnapMode.QUADRANT: "Quadrant",
    SnapMode.INTERSECTION: "Intersection",
    SnapMode.PERPENDICULAR: "Perpendicular",
    SnapMode.TANGENT: "Tangent",
    SnapMode.NEAREST: "Nearest",
}


class SnapFeedbackRenderer:
    """Draws fixed-viewport-size CAD OSNAP markers and mode labels."""

    MARKER_HALF_SIZE_PX: float = 5.5
    MARKER_COLOR: str = "#FACC15"  # High-visibility CAD amber

    @classmethod
    def render(
        cls,
        painter: QPainter,
        snap_result: SnapResult | None,
        transform: CoordinateTransform,
    ) -> None:
        """Render active OSNAP marker and label; no-op when unsnapped."""
        if snap_result is None or not snap_result.snapped or snap_result.snap_mode is None:
            return

        vp = transform.image_to_viewport(
            snap_result.resolved_position.x,
            snap_result.resolved_position.y,
        )
        cx, cy = vp.x, vp.y
        r = cls.MARKER_HALF_SIZE_PX
        color = QColor(cls.MARKER_COLOR)

        painter.save()
        painter.setPen(QPen(color, 1.8))
        painter.setBrush(Qt.BrushStyle.NoBrush)

        mode = snap_result.snap_mode
        if mode == SnapMode.ENDPOINT:
            painter.drawRect(QRectF(cx - r, cy - r, 2.0 * r, 2.0 * r))
        elif mode == SnapMode.MIDPOINT:
            poly = QPolygonF([
                QPointF(cx, cy - r),
                QPointF(cx + r, cy + r),
                QPointF(cx - r, cy + r),
            ])
            painter.drawPolygon(poly)
        elif mode == SnapMode.CENTER:
            painter.drawEllipse(QPointF(cx, cy), r, r)
        elif mode == SnapMode.QUADRANT:
            poly = QPolygonF([
                QPointF(cx, cy - r),
                QPointF(cx + r, cy),
                QPointF(cx, cy + r),
                QPointF(cx - r, cy),
            ])
            painter.drawPolygon(poly)
        elif mode == SnapMode.INTERSECTION:
            painter.drawLine(QPointF(cx - r, cy - r), QPointF(cx + r, cy + r))
            painter.drawLine(QPointF(cx - r, cy + r), QPointF(cx + r, cy - r))
        elif mode == SnapMode.PERPENDICULAR:
            painter.drawLine(QPointF(cx - r, cy - r), QPointF(cx - r, cy + r))
            painter.drawLine(QPointF(cx - r, cy + r), QPointF(cx + r, cy + r))
            painter.drawLine(QPointF(cx - r, cy), QPointF(cx, cy))
            painter.drawLine(QPointF(cx, cy), QPointF(cx, cy + r))
        elif mode == SnapMode.TANGENT:
            painter.drawEllipse(QPointF(cx, cy + 1.0), r * 0.78, r * 0.78)
            painter.drawLine(QPointF(cx - r, cy - r + 1.0), QPointF(cx + r, cy - r + 1.0))
        else:  # NEAREST
            painter.drawLine(QPointF(cx - r, cy), QPointF(cx + r, cy))
            painter.drawLine(QPointF(cx, cy - r), QPointF(cx, cy + r))

        label = _SNAP_MODE_LABELS.get(mode, mode.value.capitalize())
        font = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        w = fm.horizontalAdvance(label) + 10
        h = fm.height() + 4
        bx = cx + r + 6.0
        by = cy - h - 4.0
        vp_rect = painter.viewport()
        if vp_rect.isValid():
            if by < 2.0:
                by = cy + r + 4.0
            if bx + w > vp_rect.width() - 2.0:
                bx = max(2.0, cx - r - 6.0 - w)
        badge_rect = QRectF(bx, by, float(w), float(h))
        painter.fillRect(badge_rect, QColor(20, 23, 28, 220))
        painter.setPen(QPen(color, 1.0))
        painter.drawRect(badge_rect)
        painter.setPen(QColor("#F8FAFC"))
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, label)
        painter.restore()
