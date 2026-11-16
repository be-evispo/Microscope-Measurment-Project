"""Reusable Magnifier Coordinator bridging MicroscopeViewport, MagnifierEngine, and UI Panels."""

from __future__ import annotations

import time

from PySide6.QtCore import QObject

from app.constants import MeasurementToolType
from core.imaging.magnifier_engine import (
    MagnifierEngine,
    MagnifierFilterParams,
    MagnifierROIResult,
)
from core.measurement.coordinate_transform import Point2D
from ui.viewport import MicroscopeViewport
from ui.widgets.calibration_panel import CalibrationMagnifierPanel

PRECISION_SELECTION_TOOLS: frozenset[MeasurementToolType] = frozenset(
    {
        MeasurementToolType.CALIBRATE,
        MeasurementToolType.POINT,
        MeasurementToolType.DISTANCE,
        MeasurementToolType.HORIZONTAL_DISTANCE,
        MeasurementToolType.VERTICAL_DISTANCE,
        MeasurementToolType.PARALLEL_LINE,
        MeasurementToolType.POLYLINE,
        MeasurementToolType.ANGLE,
        MeasurementToolType.RECTANGLE,
        MeasurementToolType.CIRCLE_CENTER,
        MeasurementToolType.CIRCLE_THREE_POINT,
        MeasurementToolType.RADIUS,
        MeasurementToolType.DIAMETER,
        MeasurementToolType.ELLIPSE,
        MeasurementToolType.POLYGON,
        MeasurementToolType.ARC,
        MeasurementToolType.FREEHAND_AREA,
    }
)


class CalibrationMagnifierCoordinator(QObject):
    """Coordinates real-time cursor tracking, ROI extraction, and preview rendering.

    Reusable across both manual calibration and all 16 geometric measurement tools.
    """

    def __init__(
        self,
        viewport: MicroscopeViewport,
        panel: CalibrationMagnifierPanel,
        engine: MagnifierEngine | None = None,
        min_update_interval_sec: float = 0.0,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.viewport = viewport
        self.panel = panel
        self.engine = engine or MagnifierEngine()
        self.min_update_interval_sec = float(min_update_interval_sec)

        self._last_cursor_image_point: Point2D | None = None
        self._last_update_timestamp: float = 0.0
        self._last_result: MagnifierROIResult | None = None

        self._connect_signals()
        self._initialize_default_preview()

    def _connect_signals(self) -> None:
        self.viewport.cursor_moved.connect(self._on_viewport_cursor_moved)
        self.viewport.image_loaded.connect(self._on_viewport_image_loaded)
        self.panel.magnification_changed.connect(self.set_magnification)
        self.panel.filter_params_changed.connect(self.set_filter_params)
        self.panel.reset_filters_requested.connect(self.reset_filters)

    def _initialize_default_preview(self) -> None:
        """Initialize the magnifier at the image center so it is ready immediately."""
        w, h = self.viewport.image_dimensions
        if w > 0 and h > 0:
            self._last_cursor_image_point = Point2D(w * 0.5, h * 0.5)
            self.update_at_image_point(w * 0.5, h * 0.5, mark_active=False)

    @property
    def last_result(self) -> MagnifierROIResult | None:
        """Return the most recently computed MagnifierROIResult, or None."""
        return self._last_result

    def set_magnification(self, magnification: int) -> None:
        """Change magnifier zoom factor and immediately refresh preview."""
        self.engine.set_magnification(magnification)
        self.panel.set_magnification_selection(magnification)
        self.refresh_current_position()

    def set_filter_params(self, params: MagnifierFilterParams) -> None:
        """Update non-destructive magnifier filter parameters and refresh preview."""
        self.engine.filter_params = params
        self.refresh_current_position()

    def reset_filters(self) -> None:
        """Reset magnifier filters to neutral defaults and refresh preview."""
        self.engine.reset_filters()
        self.refresh_current_position()

    def sync_active_tool(self, tool: MeasurementToolType) -> None:
        """Synchronize target button and persistent visibility with active viewport tool."""
        is_cal = tool == MeasurementToolType.CALIBRATE
        is_precision = tool in PRECISION_SELECTION_TOOLS
        tool_label = tool.value.replace("_", " ").upper() if is_precision else ""
        self.panel.set_target_active(is_cal, tool_label=tool_label)
        if is_precision:
            self.panel.preview_widget.set_keep_visible_when_inactive(True, tool_label=tool_label)
            if self._last_result is None:
                self._initialize_default_preview()
        else:
            self.panel.preview_widget.set_keep_visible_when_inactive(False, tool_label="")

    def update_at_viewport_point(
        self,
        viewport_x: float,
        viewport_y: float,
    ) -> MagnifierROIResult | None:
        """Convert viewport coordinates to image coordinates and update the magnifier."""
        img_pt = self.engine.viewport_to_image(self.viewport.transform, viewport_x, viewport_y)
        return self.update_at_image_point(img_pt.x, img_pt.y, mark_active=True)

    def update_at_image_point(
        self,
        image_x: float,
        image_y: float,
        *,
        mark_active: bool = True,
    ) -> MagnifierROIResult | None:
        """Extract ROI around `(image_x, image_y)` from the active frame and update preview."""
        src = self.viewport.source_image_view
        if src is None or src.size == 0:
            self.panel.preview_widget.clear_preview()
            self._last_result = None
            return None

        self._last_cursor_image_point = Point2D(float(image_x), float(image_y))
        result = self.engine.extract_and_magnify(
            source_image=src,
            image_x=image_x,
            image_y=image_y,
            selected_points=self.viewport.active_precision_points,
        )
        self._last_result = result
        self.panel.update_preview(result)
        if not mark_active:
            self.panel.set_cursor_inactive()
        return result

    def refresh_current_position(self) -> MagnifierROIResult | None:
        """Re-evaluate the magnifier at the last known cursor position."""
        if self._last_cursor_image_point is None:
            w, h = self.viewport.image_dimensions
            if w <= 0 or h <= 0:
                return None
            self._last_cursor_image_point = Point2D(w * 0.5, h * 0.5)
        was_active = self.panel.preview_widget.is_cursor_active
        return self.update_at_image_point(
            self._last_cursor_image_point.x,
            self._last_cursor_image_point.y,
            mark_active=was_active or self.panel.preview_widget.keep_visible_when_inactive,
        )

    def _on_viewport_cursor_moved(
        self,
        image_x: float | None,
        image_y: float | None,
        _rgb_str: str,
    ) -> None:
        if image_x is None or image_y is None:
            self.panel.set_cursor_inactive()
            return

        if self.min_update_interval_sec > 0.0:
            now = time.perf_counter()
            if (now - self._last_update_timestamp) < self.min_update_interval_sec:
                return
            self._last_update_timestamp = now

        self.update_at_image_point(float(image_x), float(image_y), mark_active=True)

    def _on_viewport_image_loaded(self, width: int, height: int) -> None:
        if width <= 0 or height <= 0:
            self.panel.preview_widget.clear_preview()
            self._last_result = None
            return
        self.refresh_current_position()
