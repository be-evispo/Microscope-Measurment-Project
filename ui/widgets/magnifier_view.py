"""Cursor-following Magnifier Preview Widget for MicroMeasure."""

from __future__ import annotations

import cv2
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from app.constants import Palette
from core.imaging.magnifier_engine import MagnifierROIResult


class MagnifierPreviewWidget(QWidget):
    """Displays the real-time magnified ROI preview with aspect-ratio preservation."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(180)
        self.setMinimumWidth(160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._current_result: MagnifierROIResult | None = None
        self._current_qimage: QImage | None = None
        self._cursor_active: bool = False
        self._keep_visible_when_inactive: bool = False
        self._active_tool_label: str = ""

    @property
    def current_result(self) -> MagnifierROIResult | None:
        """Return the latest rendered MagnifierROIResult, or None."""
        return self._current_result

    @property
    def is_cursor_active(self) -> bool:
        """Return True if the cursor is currently over the microscope image."""
        return self._cursor_active

    @property
    def keep_visible_when_inactive(self) -> bool:
        """Return True if precision selection mode keeps the last magnified frame visible."""
        return self._keep_visible_when_inactive

    def set_keep_visible_when_inactive(self, enabled: bool, tool_label: str = "") -> None:
        """Keep the magnifier preview visible when precision selection mode is active."""
        self._keep_visible_when_inactive = bool(enabled)
        self._active_tool_label = tool_label
        self.update()

    def update_preview(self, result: MagnifierROIResult) -> None:
        """Update the widget with a newly computed MagnifierROIResult."""
        self._current_result = result
        self._cursor_active = True
        preview_bgr = result.preview_image
        rgb = cv2.cvtColor(preview_bgr, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        self._current_qimage = QImage(
            rgb.data, w, h, ch * w, QImage.Format.Format_RGB888
        ).copy()
        self.update()

    def set_cursor_inactive(self) -> None:
        """Mark the cursor as having left the image area."""
        self._cursor_active = False
        self.update()

    def clear_preview(self) -> None:
        """Clear any cached magnified preview frame."""
        self._current_result = None
        self._current_qimage = None
        self._cursor_active = False
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: ARG002
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)

        outer_rect = QRectF(0.5, 0.5, float(self.width() - 1), float(self.height() - 1))
        painter.fillRect(outer_rect, QColor(Palette.VIEWPORT_BG))

        show_frame = self._current_qimage is not None and (
            self._cursor_active or self._keep_visible_when_inactive
        )

        if show_frame and self._current_qimage is not None and self._current_result is not None:
            # Preserve source ROI aspect ratio inside the widget
            avail_w = max(10.0, float(self.width() - 8))
            avail_h = max(10.0, float(self.height() - 8))
            img_w = float(self._current_qimage.width())
            img_h = float(self._current_qimage.height())
            scale = min(avail_w / img_w, avail_h / img_h)
            draw_w = img_w * scale
            draw_h = img_h * scale
            dx = (float(self.width()) - draw_w) * 0.5
            dy = (float(self.height()) - draw_h) * 0.5
            target_rect = QRectF(dx, dy, draw_w, draw_h)

            painter.drawImage(target_rect, self._current_qimage)
            painter.setPen(QPen(QColor("#3E4451"), 1.0))
            painter.drawRect(target_rect)

            # HUD Coordinate & Magnification readout
            pt = self._current_result.clamped_image_point
            mag = self._current_result.magnification
            hud_text = f"X:{pt.x:.1f} Y:{pt.y:.1f} px | {mag}×"
            if self._active_tool_label:
                hud_text = f"{self._active_tool_label} | {hud_text}"

            hud_rect = QRectF(dx + 4.0, dy + draw_h - 22.0, min(draw_w - 8.0, 220.0), 18.0)
            painter.fillRect(hud_rect, QColor(18, 22, 28, 215))
            painter.setPen(QColor("#00E5FF"))
            painter.setFont(QFont("Consolas", 8))
            painter.drawText(hud_rect, Qt.AlignmentFlag.AlignCenter, hud_text)
        else:
            # Inactive state when cursor is outside the viewport and selection mode is off
            painter.setPen(QColor("#8C96A6"))
            painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            msg = (
                "MAGNIFIED IMAGE\n"
                "Move cursor over viewport\n"
                "or activate Target ⊕"
            )
            painter.drawText(outer_rect, Qt.AlignmentFlag.AlignCenter, msg)
            # Subtle inactive center reticle
            cx = float(self.width()) * 0.5
            cy = float(self.height()) * 0.5
            painter.setPen(QPen(QColor(140, 150, 166, 60), 1.0, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(cx - 24.0, cy), QPointF(cx + 24.0, cy))
            painter.drawLine(QPointF(cx, cy - 24.0), QPointF(cx, cy + 24.0))

        border_color = "#00E5FF" if self._keep_visible_when_inactive else "#9AA1AC"
        painter.setPen(QPen(QColor(border_color), 1.2 if self._keep_visible_when_inactive else 1.0))
        painter.drawRect(outer_rect)
        painter.end()
