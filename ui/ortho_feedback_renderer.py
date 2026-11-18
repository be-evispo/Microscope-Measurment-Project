"""Stateless QPainter renderer for Ortho Tracking visual feedback (Phase 6.2)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from core.drafting_assistance.ortho_models import OrthoAxis, OrthoResult
from core.measurement.coordinate_transform import CoordinateTransform


class OrthoFeedbackRenderer:
    """Draws fixed-viewport-size orthogonal guide lines and ORTHO: H/V badges."""

    GUIDE_COLOR: str = "#34D399"  # Emerald green distinct from OSNAP amber

    @classmethod
    def render(
        cls,
        painter: QPainter,
        ortho_result: OrthoResult | None,
        transform: CoordinateTransform,
        *,
        show_guide_line: bool = True,
    ) -> None:
        """Render active Ortho guide and badge; no-op when inactive or suspended by OSNAP."""
        if (
            ortho_result is None
            or not ortho_result.active
            or ortho_result.suspended_by_osnap
            or ortho_result.reference_point is None
            or ortho_result.axis is None
        ):
            return

        vp_ref = transform.image_to_viewport(
            ortho_result.reference_point.x, ortho_result.reference_point.y
        )
        vp_end = transform.image_to_viewport(
            ortho_result.constrained_position.x, ortho_result.constrained_position.y
        )
        color = QColor(cls.GUIDE_COLOR)

        painter.save()
        if show_guide_line:
            pen = QPen(color, 1.2, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawLine(QPointF(vp_ref.x, vp_ref.y), QPointF(vp_end.x, vp_end.y))

        label = "ORTHO: H" if ortho_result.axis == OrthoAxis.HORIZONTAL else "ORTHO: V"
        font = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        w = fm.horizontalAdvance(label) + 10
        h = fm.height() + 4
        bx = vp_end.x + 10.0
        by = vp_end.y + 8.0
        vp_rect = painter.viewport()
        if vp_rect.isValid():
            if by + h > vp_rect.height() - 2.0:
                by = max(2.0, vp_end.y - h - 8.0)
            if bx + w > vp_rect.width() - 2.0:
                bx = max(2.0, vp_end.x - w - 10.0)

        badge_rect = QRectF(bx, by, float(w), float(h))
        painter.fillRect(badge_rect, QColor(20, 23, 28, 220))
        painter.setPen(QPen(color, 1.0))
        painter.drawRect(badge_rect)
        painter.setPen(QColor("#F8FAFC"))
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, label)
        painter.restore()
