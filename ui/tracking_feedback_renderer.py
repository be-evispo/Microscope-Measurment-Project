"""Stateless QPainter renderer for Object Snap Tracking (OST) visual feedback (Phase 6.3)."""

from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from core.drafting_assistance.tracking_models import (
    TrackingAxis,
    TrackingReference,
    TrackingResult,
)
from core.measurement.coordinate_transform import CoordinateTransform


class TrackingFeedbackRenderer:
    """Draws acquired OST reference markers, dashed alignment guides, and OST badges."""

    GUIDE_COLOR: str = "#22D3EE"  # Crisp cyan distinct from OSNAP amber and Ortho emerald

    @classmethod
    def render(
        cls,
        painter: QPainter,
        references: Sequence[TrackingReference],
        tracking_result: TrackingResult | None,
        transform: CoordinateTransform,
    ) -> None:
        """Render acquired reference markers and active OST guides/badges."""
        if not references and (tracking_result is None or not tracking_result.active):
            return

        color = QColor(cls.GUIDE_COLOR)
        vp_rect = painter.viewport()
        vp_w = float(vp_rect.width()) if vp_rect.isValid() else 4000.0
        vp_h = float(vp_rect.height()) if vp_rect.isValid() else 4000.0

        painter.save()

        # 1. Acquired reference '+' markers (small, fixed logical viewport size)
        ref_pen = QPen(color, 1.4, Qt.PenStyle.SolidLine)
        painter.setPen(ref_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        r = 4.5
        for ref in references:
            vp = transform.image_to_viewport(ref.position.x, ref.position.y)
            painter.drawLine(QPointF(vp.x - r, vp.y), QPointF(vp.x + r, vp.y))
            painter.drawLine(QPointF(vp.x, vp.y - r), QPointF(vp.x, vp.y + r))

        # 2. Active alignment guides and badge (suppressed when OSNAP overrides)
        if (
            tracking_result is not None
            and tracking_result.active
            and not tracking_result.suspended_by_osnap
        ):
            guide_pen = QPen(QColor(34, 211, 238, 170), 1.0, Qt.PenStyle.DashLine)
            painter.setPen(guide_pen)
            for guide in tracking_result.guides:
                vp_a = transform.image_to_viewport(guide.anchor.x, guide.anchor.y)
                if guide.axis == TrackingAxis.HORIZONTAL:
                    painter.drawLine(QPointF(0.0, vp_a.y), QPointF(vp_w, vp_a.y))
                else:
                    painter.drawLine(QPointF(vp_a.x, 0.0), QPointF(vp_a.x, vp_h))

            vp_res = transform.image_to_viewport(
                tracking_result.resolved_position.x,
                tracking_result.resolved_position.y,
            )
            if tracking_result.axis == TrackingAxis.INTERSECTION:
                painter.setPen(QPen(color, 1.6, Qt.PenStyle.SolidLine))
                painter.drawEllipse(QPointF(vp_res.x, vp_res.y), 4.5, 4.5)

            if tracking_result.axis == TrackingAxis.INTERSECTION:
                label = "OST: INT"
            elif tracking_result.axis == TrackingAxis.HORIZONTAL:
                label = "OST: H"
            else:
                label = "OST: V"

            font = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
            painter.setFont(font)
            fm = painter.fontMetrics()
            w = fm.horizontalAdvance(label) + 10
            h = fm.height() + 4
            bx = vp_res.x + 10.0
            by = vp_res.y + 8.0
            if vp_rect.isValid():
                if by + h > vp_h - 2.0:
                    by = max(2.0, vp_res.y - h - 8.0)
                if bx + w > vp_w - 2.0:
                    bx = max(2.0, vp_res.x - w - 10.0)
            badge_rect = QRectF(bx, by, float(w), float(h))
            painter.fillRect(badge_rect, QColor(20, 23, 28, 220))
            painter.setPen(QPen(color, 1.0))
            painter.drawRect(badge_rect)
            painter.setPen(QColor("#F8FAFC"))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, label)

        painter.restore()
