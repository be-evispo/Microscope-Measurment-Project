"""Dedicated PySide6 Image Viewport widget with exact coordinate transformation and CAD overlays.

Supports static and live images, mouse-wheel anchored zoom, mouse-drag pan,
pixel rulers, image-space grid, crosshair with real-time pixel coordinate
readout, interactive creation/selection/dragging for all 16 measurement tools,
and context menu actions.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
import numpy.typing as npt
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPolygonF,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import QMenu, QWidget

from app.constants import MeasurementToolType, Palette
from core.calibration.calibration_models import CalibrationSnapshot
from core.calibration.digital_reticle import (
    DigitalReticleConfig,
    DigitalReticleRenderer,
    ReticleSpacingMetrics,
)
from core.calibration.multi_reference_detector import generate_multi_reference_target_image
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from core.measurement.geometry import (
    arc_metrics_from_three_points,
    circle_from_three_points,
    parallel_line_distance,
)
from core.measurement.measurement_engine import MeasurementEngine
from core.measurement.measurement_models import MeasurementRecord

TWO_POINT_TOOLS: frozenset[MeasurementToolType] = frozenset(
    {
        MeasurementToolType.CALIBRATE,
        MeasurementToolType.DISTANCE,
        MeasurementToolType.HORIZONTAL_DISTANCE,
        MeasurementToolType.VERTICAL_DISTANCE,
        MeasurementToolType.RECTANGLE,
        MeasurementToolType.CIRCLE_CENTER,
        MeasurementToolType.RADIUS,
        MeasurementToolType.DIAMETER,
        MeasurementToolType.ELLIPSE,
    }
)

THREE_POINT_TOOLS: frozenset[MeasurementToolType] = frozenset(
    {
        MeasurementToolType.ANGLE,
        MeasurementToolType.CIRCLE_THREE_POINT,
        MeasurementToolType.ARC,
        MeasurementToolType.PARALLEL_LINE,
    }
)

MULTI_POINT_TOOLS: frozenset[MeasurementToolType] = frozenset(
    {
        MeasurementToolType.POLYLINE,
        MeasurementToolType.POLYGON,
    }
)


def generate_reference_reticle_image(width: int = 1280, height: int = 800) -> npt.NDArray[np.uint8]:
    """Generate a synthetic microscope stage micrometer and geometric test target."""
    img = np.full((height, width, 3), 28, dtype=np.uint8)

    for x in range(0, width, 50):
        color = (48, 52, 58) if x % 200 != 0 else (70, 76, 86)
        cv2.line(img, (x, 0), (x, height), color, 1)
    for y in range(0, height, 50):
        color = (48, 52, 58) if y % 200 != 0 else (70, 76, 86)
        cv2.line(img, (0, y), (width, y), color, 1)

    cx, cy = width // 2, height // 2

    for radius in (80, 160, 240, 320):
        cv2.circle(img, (cx, cy), radius, (95, 165, 220), 1, cv2.LINE_AA)
        cv2.putText(
            img,
            f"R={radius}px",
            (cx + int(radius * 0.71) + 4, cy - int(radius * 0.71)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.42,
            (150, 195, 235),
            1,
            cv2.LINE_AA,
        )

    scale_y = height - 90
    scale_x0 = cx - 200
    scale_x1 = cx + 200
    cv2.line(img, (scale_x0, scale_y), (scale_x1, scale_y), (235, 240, 245), 2)
    for step in range(0, 401, 10):
        tx = scale_x0 + step
        tick_h = 18 if step % 100 == 0 else (11 if step % 50 == 0 else 6)
        cv2.line(img, (tx, scale_y - tick_h), (tx, scale_y + 4), (235, 240, 245), 1)
        if step % 100 == 0:
            cv2.putText(
                img,
                f"{step}px",
                (tx - 18, scale_y + 22),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.42,
                (210, 220, 230),
                1,
                cv2.LINE_AA,
            )

    cv2.rectangle(img, (120, 120), (320, 260), (80, 210, 150), 2)
    cv2.putText(
        img,
        "200x140 px Fiducial",
        (120, 110),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.45,
        (110, 225, 170),
        1,
        cv2.LINE_AA,
    )

    cv2.circle(img, (1040, 200), 60, (230, 175, 80), 2, cv2.LINE_AA)
    cv2.circle(img, (1040, 200), 3, (230, 175, 80), -1)
    cv2.putText(
        img,
        "D=120 px Bore",
        (985, 128),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.45,
        (240, 195, 110),
        1,
        cv2.LINE_AA,
    )

    cv2.line(img, (cx - 35, cy), (cx + 35, cy), (0, 210, 255), 1)
    cv2.line(img, (cx, cy - 35), (cx, cy + 35), (0, 210, 255), 1)

    cv2.putText(
        img,
        "MICROMEASURE SYNTHETIC STAGE RETICLE (1280x800 px | Uncalibrated Reference)",
        (24, 34),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.52,
        (190, 205, 220),
        1,
        cv2.LINE_AA,
    )
    return img


class MicroscopeViewport(QWidget):
    """Interactive microscope image viewport with exact coordinate mapping and overlay editing."""

    cursor_moved = Signal(object, object, str)
    zoom_changed = Signal(float)
    image_loaded = Signal(int, int)

    # Phase 4 Measurement interaction signals
    measurement_points_completed = Signal(object, object)
    measurement_selected_in_viewport = Signal(object)
    drag_edit_started = Signal()
    vertex_dragged = Signal(str, int, object)
    measurement_translated = Signal(str, float, float)
    delete_selected_requested = Signal()
    edit_label_requested = Signal(str)
    change_color_requested = Signal(str)
    toggle_visibility_requested = Signal(str)

    RULER_THICKNESS: int = 22
    HANDLE_RADIUS_PX: float = 4.5

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(420, 300)

        self.transform = CoordinateTransform(zoom=1.0, pan_x=40.0, pan_y=40.0)
        self._image_bgr: npt.NDArray[np.uint8] | None = None
        self._qimage: QImage | None = None
        self._measurements: list[MeasurementRecord] = []
        self._measurement_engine_ref: MeasurementEngine | None = None

        self._active_tool: MeasurementToolType = MeasurementToolType.SELECT
        self._show_crosshair: bool = True
        self._show_grid: bool = False
        self._show_rulers: bool = True
        self._grid_spacing_px: int = 50
        self._decimal_places: int = 2
        self._calibration_label: str = "Uncalibrated (px)"
        self._calibration_reference_line: tuple[Point2D, Point2D, str] | None = None
        self._reticle_config: DigitalReticleConfig = DigitalReticleConfig()
        self._reticle_snapshot: CalibrationSnapshot | None = None
        self._reference_detection_markers: list[object] = []

        # Phase 6: Temporary automatic detection preview overlays (separate from source image & confirmed measurements)
        self._edge_overlay_qimage: QImage | None = None
        self._detected_circles: list[object] = []
        self._detected_lines: list[object] = []
        self._detected_contours: list[object] = []
        self._detected_objects: list[object] = []

        # Phase 7: Non-destructive image comparison display buffers
        self._comparison_composite_qimage: QImage | None = None
        self._side_by_side_qimage: QImage | None = None
        self._comparison_mode_label: str = ""

        self._is_panning: bool = False
        self._last_mouse_pos: QPoint = QPoint()
        self._cursor_viewport_pos: QPoint | None = None
        self._is_live_stream: bool = False

        # Interactive drawing & editing state (all stored in image space)
        self._draft_points: list[Point2D] = []
        self._is_freehand_drawing: bool = False
        self._press_viewport_pos: QPoint | None = None
        self._dragging_vertex: tuple[str, int] | None = None
        self._dragging_measurement_id: str | None = None
        self._last_drag_img_pt: Point2D | None = None

        self.load_reference_reticle()

    def bind_measurement_engine(self, engine: MeasurementEngine) -> None:
        """Attach MeasurementEngine reference for image-space hit-testing."""
        self._measurement_engine_ref = engine

    @property
    def has_image(self) -> bool:
        """Return True if a valid image buffer is loaded in the viewport."""
        return self._image_bgr is not None and self._qimage is not None

    @property
    def current_image_bgr(self) -> npt.NDArray[np.uint8] | None:
        """Return a copy of the currently displayed BGR image buffer, or None."""
        if self._image_bgr is None:
            return None
        return self._image_bgr.copy()

    @property
    def source_image_view(self) -> npt.NDArray[np.uint8] | None:
        """Return a read-only zero-copy view of the active BGR frame for ROI extraction."""
        if self._image_bgr is None:
            return None
        view = self._image_bgr.view()
        view.flags.writeable = False
        return view

    @property
    def cursor_image_position(self) -> Point2D | None:
        """Return the current cursor position in original image coordinates, or None."""
        if self._cursor_viewport_pos is None or self._qimage is None:
            return None
        return self.transform.viewport_to_image(
            self._cursor_viewport_pos.x(), self._cursor_viewport_pos.y()
        )

    @property
    def active_precision_points(self) -> list[Point2D]:
        """Return in-progress draft points, calibration reference points, and selected vertices."""
        pts: list[Point2D] = list(self._draft_points)
        if self._calibration_reference_line is not None:
            p0, p1, _ = self._calibration_reference_line
            pts.extend([p0, p1])
        for rec in self._measurements:
            if rec.selected and rec.visible:
                pts.extend(rec.points)
        return pts

    @property
    def image_dimensions(self) -> tuple[int, int]:
        """Return (width, height) of the loaded image, or (0, 0) if none."""
        if self._qimage is None:
            return (0, 0)
        return (self._qimage.width(), self._qimage.height())

    @property
    def show_crosshair(self) -> bool:
        return self._show_crosshair

    @property
    def show_grid(self) -> bool:
        return self._show_grid

    @property
    def show_rulers(self) -> bool:
        return self._show_rulers

    def set_decimal_places(self, decimals: int) -> None:
        """Set number of decimal places rendered on overlay badges."""
        self._decimal_places = max(0, min(5, int(decimals)))
        self.update()

    def set_calibration_display(
        self,
        status_label: str,
        reference_line: tuple[Point2D, Point2D, str] | None = None,
    ) -> None:
        """Update viewport calibration HUD text and optional reference line overlay."""
        self._calibration_label = status_label
        if reference_line is not None:
            self._calibration_reference_line = reference_line
        self.update()

    def clear_calibration_reference_line(self) -> None:
        """Remove temporary calibration reference line overlay."""
        self._calibration_reference_line = None
        self.update()

    @property
    def reticle_config(self) -> DigitalReticleConfig:
        """Return active DigitalReticleConfig."""
        return self._reticle_config

    @property
    def reticle_snapshot(self) -> CalibrationSnapshot | None:
        """Return active CalibrationSnapshot driving the digital reticle."""
        return self._reticle_snapshot

    def set_digital_reticle(
        self,
        config: DigitalReticleConfig,
        snapshot: CalibrationSnapshot | None = None,
    ) -> None:
        """Update the digital reticle configuration and calibrated snapshot overlay."""
        self._reticle_config = config
        self._reticle_snapshot = snapshot
        self.update()

    def compute_reticle_spacing(self) -> ReticleSpacingMetrics:
        """Compute current physical and pixel division spacing for the digital reticle."""
        return DigitalReticleRenderer.compute_spacing(
            config=self._reticle_config,
            snapshot=self._reticle_snapshot,
            transform=self.transform,
            image_dimensions=self.image_dimensions,
            viewport_dimensions=(max(1, self.width()), max(1, self.height())),
        )

    def set_reference_detection_markers(self, markers: list[object] | tuple[object, ...]) -> None:
        """Display detected multi-reference markers (accepted in green, rejected in red)."""
        self._reference_detection_markers = list(markers)
        self.update()

    def clear_reference_detection_markers(self) -> None:
        """Clear multi-reference detection overlays."""
        self._reference_detection_markers.clear()
        self.update()

    def load_multi_reference_calibration_target(
        self,
        pitch_px: float = 50.0,
        pitch_px_y: float | None = None,
    ) -> None:
        """Load a synthetic multi-reference 2D dot grid and stage micrometer target."""
        img = generate_multi_reference_target_image(
            1280,
            800,
            pitch_px=pitch_px,
            pitch_px_y=pitch_px_y,
        )
        self.set_image(img, fit=True)

    def set_detection_edge_overlay(self, edge_mask: npt.NDArray[np.uint8] | None) -> None:
        """Set or clear a non-destructive binary edge/threshold preview overlay."""
        if edge_mask is None or edge_mask.size == 0:
            self._edge_overlay_qimage = None
            self.update()
            return

        h, w = edge_mask.shape[:2]
        rgba = np.zeros((h, w, 4), dtype=np.uint8)
        active = edge_mask > 0
        # High-visibility neon emerald-cyan overlay (R=0, G=245, B=180, Alpha=185)
        rgba[active, 0] = 0
        rgba[active, 1] = 245
        rgba[active, 2] = 180
        rgba[active, 3] = 185
        self._edge_overlay_qimage = QImage(
            rgba.data, w, h, 4 * w, QImage.Format.Format_RGBA8888
        ).copy()
        self.update()

    def set_detection_candidates(
        self,
        *,
        circles: list[object] | None = None,
        lines: list[object] | None = None,
        contours: list[object] | None = None,
        objects: list[object] | None = None,
    ) -> None:
        """Display detected candidate shapes on the viewport prior to user confirmation."""
        if circles is not None:
            self._detected_circles = list(circles)
        if lines is not None:
            self._detected_lines = list(lines)
        if contours is not None:
            self._detected_contours = list(contours)
        if objects is not None:
            self._detected_objects = list(objects)
        self.update()

    def clear_detection_overlays(self) -> None:
        """Clear all temporary edge and shape detection candidate overlays."""
        self._edge_overlay_qimage = None
        self._detected_circles.clear()
        self._detected_lines.clear()
        self._detected_contours.clear()
        self._detected_objects.clear()
        self.update()

    # ------------------------------------------------------------------
    # Phase 7: Non-destructive Image Comparison Display Methods
    # ------------------------------------------------------------------

    @property
    def is_comparison_active(self) -> bool:
        """Return True if side-by-side or composite comparison mode is active."""
        return (
            self._comparison_composite_qimage is not None
            or self._side_by_side_qimage is not None
        )

    @staticmethod
    def _bgr_to_qimage(image_bgr: npt.NDArray[np.uint8]) -> QImage:
        if image_bgr.ndim == 2:
            rgb = cv2.cvtColor(image_bgr, cv2.COLOR_GRAY2RGB)
        else:
            rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        return QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()

    def set_comparison_overlay_image(
        self,
        composite_bgr: npt.NDArray[np.uint8] | None,
        mode_label: str = "COMPARISON OVERLAY",
    ) -> None:
        """Display an alpha-blended or pixel-difference composite without modifying `_image_bgr`."""
        self._side_by_side_qimage = None
        if composite_bgr is None or composite_bgr.size == 0:
            self._comparison_composite_qimage = None
            self._comparison_mode_label = ""
        else:
            self._comparison_composite_qimage = self._bgr_to_qimage(composite_bgr)
            self._comparison_mode_label = mode_label
        self.update()

    def set_side_by_side_comparison(
        self,
        comparison_bgr: npt.NDArray[np.uint8] | None,
        mode_label: str = "SIDE-BY-SIDE SYNC",
    ) -> None:
        """Split the viewport into synchronized Left (Reference A) and Right (Comparison B) panes."""
        self._comparison_composite_qimage = None
        if comparison_bgr is None or comparison_bgr.size == 0:
            self._side_by_side_qimage = None
            self._comparison_mode_label = ""
        else:
            self._side_by_side_qimage = self._bgr_to_qimage(comparison_bgr)
            self._comparison_mode_label = mode_label
        self.update()

    def clear_comparison_view(self) -> None:
        """Exit comparison display mode and return to standard single-image view."""
        self._comparison_composite_qimage = None
        self._side_by_side_qimage = None
        self._comparison_mode_label = ""
        self.update()

    @property
    def active_tool(self) -> MeasurementToolType:
        """Return currently active cursor or measurement tool."""
        return self._active_tool

    def set_active_tool(self, tool: MeasurementToolType) -> None:
        """Set the active interactive cursor/measurement mode and clear unfinished drafts."""
        self._active_tool = tool
        self._draft_points.clear()
        self._is_freehand_drawing = False
        self._dragging_vertex = None
        self._dragging_measurement_id = None

        if tool == MeasurementToolType.PAN:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif tool == MeasurementToolType.SELECT:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        else:
            self.setCursor(Qt.CursorShape.CrossCursor)
        self.update()

    def cancel_active_draft(self) -> None:
        """Cancel any in-progress multi-point measurement draft."""
        self._draft_points.clear()
        self._is_freehand_drawing = False
        self._dragging_vertex = None
        self._dragging_measurement_id = None
        self.update()

    def set_show_crosshair(self, enabled: bool) -> None:
        self._show_crosshair = enabled
        self.update()

    def set_show_grid(self, enabled: bool) -> None:
        self._show_grid = enabled
        self.update()

    def set_show_rulers(self, enabled: bool) -> None:
        self._show_rulers = enabled
        self.update()

    def set_measurements(self, records: list[MeasurementRecord]) -> None:
        """Update measurement overlay list to render on top of the image."""
        self._measurements = list(records)
        self.update()

    def set_image(self, image_bgr: npt.NDArray[np.uint8], fit: bool = True) -> None:
        """Set a static BGR or grayscale NumPy image into the viewport."""
        self._is_live_stream = False
        self._load_frame_buffer(image_bgr, fit=fit)

    def update_live_frame(self, frame_bgr: npt.NDArray[np.uint8]) -> None:
        """Update the viewport with a live camera frame without resetting user zoom/pan."""
        prev_dims = self.image_dimensions
        h, w = frame_bgr.shape[:2]
        needs_fit = (not self._is_live_stream) or (prev_dims != (w, h))
        self._is_live_stream = True
        self._load_frame_buffer(frame_bgr, fit=needs_fit)

    def _load_frame_buffer(self, image_bgr: npt.NDArray[np.uint8], fit: bool = True) -> None:
        prev_dims = self.image_dimensions
        if image_bgr.ndim == 2:
            rgb = cv2.cvtColor(image_bgr, cv2.COLOR_GRAY2RGB)
            self._image_bgr = cv2.cvtColor(image_bgr, cv2.COLOR_GRAY2BGR)
        else:
            self._image_bgr = image_bgr.copy()
            rgb = cv2.cvtColor(self._image_bgr, cv2.COLOR_BGR2RGB)

        h, w, ch = rgb.shape
        bytes_per_line = ch * w
        self._qimage = QImage(rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888).copy()

        if fit and self.width() > 0 and self.height() > 0:
            self.fit_to_window()
        elif prev_dims != (w, h):
            self.zoom_changed.emit(self.transform.zoom)

        if prev_dims != (w, h):
            self.image_loaded.emit(w, h)
        if self._cursor_viewport_pos is not None:
            self._emit_cursor_coordinates(self._cursor_viewport_pos)
        self.update()

    def clear_image(self) -> None:
        """Unload the current image and return to an empty dark viewport."""
        self._image_bgr = None
        self._qimage = None
        self._draft_points.clear()
        self.image_loaded.emit(0, 0)
        self.update()

    def load_reference_reticle(self) -> None:
        """Load the built-in synthetic calibration reticle target."""
        reticle = generate_reference_reticle_image(1280, 800)
        self.set_image(reticle, fit=True)

    def zoom_in(self) -> None:
        cx = self.width() * 0.5
        cy = self.height() * 0.5
        zoom = self.transform.zoom_at_viewport_point(1.25, cx, cy)
        self.zoom_changed.emit(zoom)
        self.update()

    def zoom_out(self) -> None:
        cx = self.width() * 0.5
        cy = self.height() * 0.5
        zoom = self.transform.zoom_at_viewport_point(0.8, cx, cy)
        self.zoom_changed.emit(zoom)
        self.update()

    def fit_to_window(self) -> None:
        if self._qimage is None:
            return
        vw = max(64, self.width())
        vh = max(64, self.height())
        zoom = self.transform.fit_to_viewport(
            self._qimage.width(),
            self._qimage.height(),
            vw,
            vh,
            margin_px=34.0,
        )
        self.zoom_changed.emit(zoom)
        self.update()

    def reset_zoom_100(self) -> None:
        if self._qimage is None:
            self.transform.set_transform(1.0, 40.0, 40.0)
        else:
            self.transform.set_actual_pixels(
                self._qimage.width(),
                self._qimage.height(),
                max(64, self.width()),
                max(64, self.height()),
            )
        self.zoom_changed.emit(self.transform.zoom)
        self.update()

    # ------------------------------------------------------------------
    # Qt Event Handlers & Interactive State Machine
    # ------------------------------------------------------------------

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._qimage is not None and event.oldSize().width() <= 0:
            self.fit_to_window()

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.18 if delta > 0 else (1.0 / 1.18)
        pos = event.position()
        zoom = self.transform.zoom_at_viewport_point(factor, pos.x(), pos.y())
        self.zoom_changed.emit(zoom)
        self._emit_cursor_coordinates(pos.toPoint())
        self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.cancel_active_draft()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._finish_multi_point_draft()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        pos = event.position().toPoint()
        self._press_viewport_pos = pos
        img_pt = self.transform.viewport_to_image(pos.x(), pos.y())

        # Middle mouse button or Pan tool initiates viewport pan
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton
            and self._active_tool == MeasurementToolType.PAN
        ):
            self._is_panning = True
            self._last_mouse_pos = pos
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        # Right-click finishes multi-point polyline/polygon draft if active
        if event.button() == Qt.MouseButton.RightButton and self._draft_points:
            if self._active_tool in MULTI_POINT_TOOLS:
                self._finish_multi_point_draft()
            else:
                self.cancel_active_draft()
            event.accept()
            return

        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        # SELECT mode: hit-test vertices first, then measurement bodies
        if self._active_tool == MeasurementToolType.SELECT:
            self._handle_select_mouse_press(img_pt)
            event.accept()
            return

        # Interactive measurement creation tools
        if self._active_tool == MeasurementToolType.POINT:
            self.measurement_points_completed.emit(self._active_tool, [img_pt])
            event.accept()
            return

        if self._active_tool == MeasurementToolType.FREEHAND_AREA:
            self._draft_points = [img_pt]
            self._is_freehand_drawing = True
            self.update()
            event.accept()
            return

        if self._active_tool in TWO_POINT_TOOLS:
            if not self._draft_points:
                self._draft_points = [img_pt]
            else:
                pts = [self._draft_points[0], img_pt]
                self._draft_points.clear()
                self.measurement_points_completed.emit(self._active_tool, pts)
            self.update()
            event.accept()
            return

        if self._active_tool in THREE_POINT_TOOLS:
            self._draft_points.append(img_pt)
            if len(self._draft_points) == 3:
                pts = list(self._draft_points)
                self._draft_points.clear()
                self.measurement_points_completed.emit(self._active_tool, pts)
            self.update()
            event.accept()
            return

        if self._active_tool in MULTI_POINT_TOOLS:
            self._draft_points.append(img_pt)
            self.update()
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        current_pos = event.position().toPoint()
        self._cursor_viewport_pos = current_pos
        img_pt = self.transform.viewport_to_image(current_pos.x(), current_pos.y())

        if self._is_panning:
            delta = current_pos - self._last_mouse_pos
            self._last_mouse_pos = current_pos
            self.transform.pan_by(delta.x(), delta.y())
            self._emit_cursor_coordinates(current_pos)
            self.update()
            return

        if self._dragging_vertex is not None:
            meas_id, v_idx = self._dragging_vertex
            self.vertex_dragged.emit(meas_id, v_idx, img_pt)
            self._emit_cursor_coordinates(current_pos)
            self.update()
            return

        if self._dragging_measurement_id is not None and self._last_drag_img_pt is not None:
            dx = img_pt.x - self._last_drag_img_pt.x
            dy = img_pt.y - self._last_drag_img_pt.y
            self._last_drag_img_pt = img_pt
            self.measurement_translated.emit(self._dragging_measurement_id, dx, dy)
            self._emit_cursor_coordinates(current_pos)
            self.update()
            return

        if self._is_freehand_drawing and self._draft_points:
            last_vp = self.transform.image_to_viewport(
                self._draft_points[-1].x, self._draft_points[-1].y
            )
            if math.hypot(current_pos.x() - last_vp.x, current_pos.y() - last_vp.y) >= 2.5:
                self._draft_points.append(img_pt)

        self._emit_cursor_coordinates(current_pos)
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        pos = event.position().toPoint()
        img_pt = self.transform.viewport_to_image(pos.x(), pos.y())

        if self._is_panning and event.button() in (
            Qt.MouseButton.MiddleButton,
            Qt.MouseButton.LeftButton,
        ):
            self._is_panning = False
            self.set_active_tool(self._active_tool)
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            if self._dragging_vertex is not None or self._dragging_measurement_id is not None:
                self._dragging_vertex = None
                self._dragging_measurement_id = None
                self._last_drag_img_pt = None
                self.set_active_tool(self._active_tool)
                event.accept()
                return

            if self._is_freehand_drawing:
                self._is_freehand_drawing = False
                if len(self._draft_points) >= 3:
                    pts = list(self._draft_points)
                    self._draft_points.clear()
                    self.measurement_points_completed.emit(MeasurementToolType.FREEHAND_AREA, pts)
                else:
                    self._draft_points.clear()
                self.update()
                event.accept()
                return

            # Support drag-and-release completion for 2-point tools when user drags > 6 viewport pixels
            if (
                self._active_tool in TWO_POINT_TOOLS
                and len(self._draft_points) == 1
                and self._press_viewport_pos is not None
            ):
                drag_dist = math.hypot(
                    pos.x() - self._press_viewport_pos.x(),
                    pos.y() - self._press_viewport_pos.y(),
                )
                if drag_dist >= 6.0:
                    pts = [self._draft_points[0], img_pt]
                    self._draft_points.clear()
                    self.measurement_points_completed.emit(self._active_tool, pts)
                    self.update()
                    event.accept()
                    return

        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._active_tool in MULTI_POINT_TOOLS:
            self._finish_multi_point_draft()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _finish_multi_point_draft(self) -> None:
        min_pts = 3 if self._active_tool == MeasurementToolType.POLYGON else 2
        if len(self._draft_points) >= min_pts:
            pts = list(self._draft_points)
            self._draft_points.clear()
            self.measurement_points_completed.emit(self._active_tool, pts)
        else:
            self._draft_points.clear()
        self.update()

    def _handle_select_mouse_press(self, img_pt: Point2D) -> None:
        if self._measurement_engine_ref is None:
            return
        tol_img = self.transform.viewport_distance_to_image(8.0)

        vertex_hit = self._measurement_engine_ref.hit_test_vertex(img_pt, tol_img)
        if vertex_hit is not None:
            rec, v_idx = vertex_hit
            self.measurement_selected_in_viewport.emit(rec.measurement_id)
            self.drag_edit_started.emit()
            self._dragging_vertex = (rec.measurement_id, v_idx)
            self.setCursor(Qt.CursorShape.CrossCursor)
            self.update()
            return

        body_hit = self._measurement_engine_ref.hit_test_measurement(img_pt, tol_img)
        if body_hit is not None:
            self.measurement_selected_in_viewport.emit(body_hit.measurement_id)
            self.drag_edit_started.emit()
            self._dragging_measurement_id = body_hit.measurement_id
            self._last_drag_img_pt = img_pt
            self.setCursor(Qt.CursorShape.SizeAllCursor)
            self.update()
            return

        self.measurement_selected_in_viewport.emit(None)
        self.update()

    def leaveEvent(self, event: object) -> None:
        self._cursor_viewport_pos = None
        self.cursor_moved.emit(None, None, "")
        self.update()
        super().leaveEvent(event)  # type: ignore[arg-type]

    def contextMenuEvent(self, event: object) -> None:
        if self._draft_points:
            return

        menu = QMenu(self)

        # If a measurement is selected, expose quick editing actions at the top of the context menu
        selected_rec = next((r for r in self._measurements if r.selected), None)
        if selected_rec is not None:
            mid = selected_rec.measurement_id
            act_edit_lbl = QAction(f"Edit Label / Notes ({selected_rec.label})...", self)
            act_edit_lbl.triggered.connect(lambda: self.edit_label_requested.emit(mid))
            menu.addAction(act_edit_lbl)

            act_color = QAction("Change Overlay Color...", self)
            act_color.triggered.connect(lambda: self.change_color_requested.emit(mid))
            menu.addAction(act_color)

            act_vis = QAction("Hide Measurement Overlay" if selected_rec.visible else "Show Measurement Overlay", self)
            act_vis.triggered.connect(lambda: self.toggle_visibility_requested.emit(mid))
            menu.addAction(act_vis)

            act_del = QAction("Delete Selected Measurement", self)
            act_del.triggered.connect(self.delete_selected_requested.emit)
            menu.addAction(act_del)
            menu.addSeparator()

        act_fit = QAction("Fit Image to Viewport", self)
        act_fit.triggered.connect(self.fit_to_window)
        menu.addAction(act_fit)

        act_100 = QAction("Actual Pixel Size (1:1 / 100%)", self)
        act_100.triggered.connect(self.reset_zoom_100)
        menu.addAction(act_100)

        menu.addSeparator()

        act_crosshair = QAction("Show Crosshair Overlay", self)
        act_crosshair.setCheckable(True)
        act_crosshair.setChecked(self._show_crosshair)
        act_crosshair.toggled.connect(self.set_show_crosshair)
        menu.addAction(act_crosshair)

        act_grid = QAction("Show Image-Space Grid", self)
        act_grid.setCheckable(True)
        act_grid.setChecked(self._show_grid)
        act_grid.toggled.connect(self.set_show_grid)
        menu.addAction(act_grid)

        act_rulers = QAction("Show Coordinate Rulers", self)
        act_rulers.setCheckable(True)
        act_rulers.setChecked(self._show_rulers)
        act_rulers.toggled.connect(self.set_show_rulers)
        menu.addAction(act_rulers)

        menu.addSeparator()

        act_reticle = QAction("Load Synthetic Calibration Reticle", self)
        act_reticle.triggered.connect(self.load_reference_reticle)
        menu.addAction(act_reticle)

        act_clear = QAction("Clear Viewport Image", self)
        act_clear.triggered.connect(self.clear_image)
        menu.addAction(act_clear)

        menu.exec(event.globalPos())  # type: ignore[attr-defined]

    def _emit_cursor_coordinates(self, vp_pos: QPoint) -> None:
        if self._qimage is None or self._image_bgr is None:
            self.cursor_moved.emit(None, None, "")
            return

        img_pt: Point2D = self.transform.viewport_to_image(vp_pos.x(), vp_pos.y())
        w, h = self._qimage.width(), self._qimage.height()
        ix, iy = int(img_pt.x), int(img_pt.y)
        pixel_str = ""
        if 0 <= ix < w and 0 <= iy < h:
            b, g, r = self._image_bgr[iy, ix]
            pixel_str = f"RGB({int(r)}, {int(g)}, {int(b)})"
        self.cursor_moved.emit(img_pt.x, img_pt.y, pixel_str)

    # ------------------------------------------------------------------
    # Rendering Pipeline
    # ------------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: ARG002
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(
            QPainter.RenderHint.SmoothPixmapTransform,
            self.transform.zoom < 2.0,
        )

        # 1. Fill dark charcoal background
        painter.fillRect(self.rect(), QColor(Palette.VIEWPORT_BG))

        # 2. Render image in transformed viewport coordinates
        if self._qimage is not None:
            top_left = self.transform.image_to_viewport(0.0, 0.0)
            bottom_right = self.transform.image_to_viewport(
                float(self._qimage.width()),
                float(self._qimage.height()),
            )
            target_rect = QRectF(
                QPointF(top_left.x, top_left.y),
                QPointF(bottom_right.x, bottom_right.y),
            )

            if self._side_by_side_qimage is not None:
                self._draw_side_by_side_panes(painter, target_rect)
            else:
                display_qimg = (
                    self._comparison_composite_qimage
                    if self._comparison_composite_qimage is not None
                    else self._qimage
                )
                painter.drawImage(target_rect, display_qimg)
                if self._edge_overlay_qimage is not None:
                    painter.drawImage(target_rect, self._edge_overlay_qimage)

                border_pen = QPen(QColor("#495057"), 1.0)
                painter.setPen(border_pen)
                painter.drawRect(target_rect)

                if self._show_grid:
                    self._draw_image_grid(painter, self._qimage.width(), self._qimage.height())
        else:
            self._draw_empty_state(painter)

        # 2b. Render calibrated Digital Reticle overlay (separate non-destructive painter layer)
        if self._reticle_config.enabled:
            DigitalReticleRenderer.render(
                painter,
                config=self._reticle_config,
                snapshot=self._reticle_snapshot,
                transform=self.transform,
                image_dimensions=self.image_dimensions,
                viewport_dimensions=(self.width(), self.height()),
            )

        # 3. Render confirmed measurement overlays, calibration reference line, and detection candidates
        self._draw_measurement_overlays(painter)
        self._draw_calibration_reference_line(painter)
        self._draw_reference_detection_markers(painter)
        self._draw_detection_candidates(painter)

        # 4. Render interactive temporary draft preview geometry
        self._draw_draft_preview(painter)

        # 5. Render crosshair overlay
        if self._show_crosshair and self._cursor_viewport_pos is not None:
            self._draw_crosshair(painter, self._cursor_viewport_pos)

        # 6. Render top and left coordinate rulers
        if self._show_rulers:
            self._draw_rulers(painter)

        # 7. Render compact HUD badge in top-right corner
        self._draw_hud_badge(painter)
        painter.end()

    def _draw_empty_state(self, painter: QPainter) -> None:
        painter.setPen(QColor("#8C96A6"))
        font = QFont("Segoe UI", 11, QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.drawText(
            self.rect(),
            Qt.AlignmentFlag.AlignCenter,
            "No Image Loaded\n\n"
            "Use 'File -> Open Image', connect a USB Microscope Camera,\n"
            "or right-click to load the Synthetic Calibration Reticle.",
        )

    def _draw_image_grid(self, painter: QPainter, img_w: int, img_h: int) -> None:
        pen = QPen(QColor(0, 229, 255, 45), 1.0, Qt.PenStyle.DotLine)
        painter.setPen(pen)
        step = max(10, self._grid_spacing_px)
        for ix in range(0, img_w + 1, step):
            p0 = self.transform.image_to_viewport(float(ix), 0.0)
            p1 = self.transform.image_to_viewport(float(ix), float(img_h))
            painter.drawLine(QPointF(p0.x, p0.y), QPointF(p1.x, p1.y))
        for iy in range(0, img_h + 1, step):
            p0 = self.transform.image_to_viewport(0.0, float(iy))
            p1 = self.transform.image_to_viewport(float(img_w), float(iy))
            painter.drawLine(QPointF(p0.x, p0.y), QPointF(p1.x, p1.y))

    def _draw_measurement_overlays(self, painter: QPainter) -> None:
        for rec in self._measurements:
            if not rec.visible or not rec.points:
                continue
            color_str = Palette.OVERLAY_SELECTED if rec.selected else rec.color
            color = QColor(color_str)
            self._render_geometry_shape(
                painter,
                rec.measurement_type,
                rec.points,
                color,
                is_selected=rec.selected,
                is_preview=False,
            )
            anchor_vp = self._compute_label_anchor_viewport(rec.measurement_type, rec.points)
            text = rec.formatted_overlay_summary(self._decimal_places)
            self._draw_label_badge(painter, anchor_vp, text, color, rec.selected)

    def _draw_draft_preview(self, painter: QPainter) -> None:
        if not self._draft_points:
            return
        preview_pts = list(self._draft_points)
        if self._cursor_viewport_pos is not None and not self._is_freehand_drawing:
            cursor_img = self.transform.viewport_to_image(
                self._cursor_viewport_pos.x(), self._cursor_viewport_pos.y()
            )
            preview_pts.append(cursor_img)

        is_cal = self._active_tool == MeasurementToolType.CALIBRATE
        preview_color = QColor(Palette.OVERLAY_CALIBRATION if is_cal else Palette.OVERLAY_PREVIEW)
        render_type = MeasurementToolType.DISTANCE if is_cal else self._active_tool
        self._render_geometry_shape(
            painter,
            render_type,
            preview_pts,
            preview_color,
            is_selected=True,
            is_preview=True,
        )

        # Render live numerical preview badge if enough points exist to evaluate
        try:
            temp_rec = MeasurementEngine.compute_measurement(
                render_type,
                preview_pts,
                label="Cal Ref" if is_cal else "Preview",
            )
            anchor_vp = self._compute_label_anchor_viewport(render_type, preview_pts)
            self._draw_label_badge(
                painter,
                anchor_vp,
                temp_rec.formatted_overlay_summary(self._decimal_places),
                preview_color,
                is_selected=True,
            )
        except Exception:
            pass

    def _draw_calibration_reference_line(self, painter: QPainter) -> None:
        if self._calibration_reference_line is None:
            return
        p0_img, p1_img, caption = self._calibration_reference_line
        c_cal = QColor(Palette.OVERLAY_CALIBRATION)
        self._render_geometry_shape(
            painter,
            MeasurementToolType.DISTANCE,
            [p0_img, p1_img],
            c_cal,
            is_selected=True,
            is_preview=False,
        )
        anchor_vp = self._compute_label_anchor_viewport(MeasurementToolType.DISTANCE, [p0_img, p1_img])
        self._draw_label_badge(painter, anchor_vp, caption, c_cal, is_selected=True)

    def _draw_reference_detection_markers(self, painter: QPainter) -> None:
        """Render accepted and rejected multi-reference calibration markers."""
        if not self._reference_detection_markers:
            return
        c_accepted = QColor("#10B981")
        c_rejected = QColor("#EF4444")
        for idx, marker in enumerate(self._reference_detection_markers):
            accepted = bool(getattr(marker, "accepted", True))
            col = c_accepted if accepted else c_rejected
            p1: Point2D = getattr(marker, "p1", None) or getattr(marker, "p1_px")
            p2: Point2D = getattr(marker, "p2", None) or getattr(marker, "p2_px")
            v1 = self.transform.image_to_viewport(p1.x, p1.y)
            v2 = self.transform.image_to_viewport(p2.x, p2.y)
            pen = QPen(
                col,
                1.8 if accepted else 1.3,
                Qt.PenStyle.SolidLine if accepted else Qt.PenStyle.DashLine,
            )
            painter.setPen(pen)
            painter.drawLine(QPointF(v1.x, v1.y), QPointF(v2.x, v2.y))
            painter.setBrush(col)
            painter.drawEllipse(QPointF(v1.x, v1.y), 2.5, 2.5)
            painter.drawEllipse(QPointF(v2.x, v2.y), 2.5, 2.5)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if idx < 18 or not accepted:
                mid = Point2D((v1.x + v2.x) * 0.5, (v1.y + v2.y) * 0.5)
                scale_val = float(getattr(marker, "estimated_scale_um_per_px", 0.0))
                tag = f"{scale_val:.2f} µm/px" if accepted else f"REJ ({scale_val:.2f})"
                self._draw_label_badge(painter, mid, tag, col, is_selected=not accepted)

    def _draw_detection_candidates(self, painter: QPainter) -> None:
        """Render temporary Phase 6 detection candidates (circles, lines, contours, objects)."""
        c_active = QColor("#F59E0B")
        c_muted = QColor(148, 163, 184, 150)

        # 1. Detected Circles
        for cir in self._detected_circles:
            sel = bool(getattr(cir, "selected", True))
            col = c_active if sel else c_muted
            center: Point2D = getattr(cir, "center")
            radius: float = float(getattr(cir, "radius"))
            cid: str = str(getattr(cir, "candidate_id", "CIR"))
            pts = [center, Point2D(center.x + radius, center.y)]
            self._render_geometry_shape(
                painter,
                MeasurementToolType.CIRCLE_CENTER,
                pts,
                col,
                is_selected=sel,
                is_preview=not sel,
            )
            c_vp = self.transform.image_to_viewport(center.x, center.y)
            r_vp = self.transform.image_distance_to_viewport(radius)
            self._draw_label_badge(
                painter,
                Point2D(c_vp.x + r_vp * 0.65, c_vp.y - r_vp * 0.65),
                f"{cid}: Ø{radius * 2.0:.1f} px",
                col,
                is_selected=sel,
            )

        # 2. Detected Lines
        for lin in self._detected_lines:
            sel = bool(getattr(lin, "selected", True))
            col = QColor("#A855F7") if sel else c_muted
            p1: Point2D = getattr(lin, "p1")
            p2: Point2D = getattr(lin, "p2")
            cid = str(getattr(lin, "candidate_id", "LIN"))
            length_px = float(getattr(lin, "length_px", p1.distance_to(p2)))
            self._render_geometry_shape(
                painter,
                MeasurementToolType.DISTANCE,
                [p1, p2],
                col,
                is_selected=sel,
                is_preview=not sel,
            )
            anchor = self._compute_label_anchor_viewport(MeasurementToolType.DISTANCE, [p1, p2])
            self._draw_label_badge(
                painter,
                anchor,
                f"{cid}: {length_px:.1f} px",
                col,
                is_selected=sel,
            )

        # 3. Detected Contours
        for cnt in self._detected_contours:
            sel = bool(getattr(cnt, "selected", True))
            col = QColor("#10B981") if sel else c_muted
            pts_list: list[Point2D] = list(getattr(cnt, "points", []))
            if len(pts_list) < 3:
                continue
            cid = str(getattr(cnt, "candidate_id", "CNT"))
            area_px = float(getattr(cnt, "area_px", 0.0))
            self._render_geometry_shape(
                painter,
                MeasurementToolType.POLYGON,
                pts_list,
                col,
                is_selected=sel,
                is_preview=not sel,
            )
            centroid: Point2D = getattr(cnt, "centroid", pts_list[0])
            c_vp = self.transform.image_to_viewport(centroid.x, centroid.y)
            self._draw_label_badge(
                painter,
                Point2D(c_vp.x + 6.0, c_vp.y - 6.0),
                f"{cid}: {area_px:.0f} px²",
                col,
                is_selected=sel,
            )

        # 4. Detected Objects (Object Counting)
        for obj in self._detected_objects:
            sel = bool(getattr(obj, "selected", True))
            col = QColor("#EC4899") if sel else c_muted
            bx, by, bw, bh = getattr(obj, "bounding_rect", (0, 0, 0, 0))
            centroid = getattr(obj, "centroid", Point2D(float(bx), float(by)))
            idx_num = int(getattr(obj, "index", 1))
            area_px = float(getattr(obj, "area_px", 0.0))
            tl_vp = self.transform.image_to_viewport(float(bx), float(by))
            br_vp = self.transform.image_to_viewport(float(bx + bw), float(by + bh))
            rect_vp = QRectF(QPointF(tl_vp.x, tl_vp.y), QPointF(br_vp.x, br_vp.y)).normalized()

            pen = QPen(col, 2.0 if sel else 1.2, Qt.PenStyle.SolidLine if sel else Qt.PenStyle.DashLine)
            painter.setPen(pen)
            fill = QColor(col)
            fill.setAlpha(28 if sel else 10)
            painter.fillRect(rect_vp, fill)
            painter.drawRect(rect_vp)

            c_vp = self.transform.image_to_viewport(centroid.x, centroid.y)
            painter.setBrush(col)
            painter.drawEllipse(QPointF(c_vp.x, c_vp.y), 3.5, 3.5)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            self._draw_label_badge(
                painter,
                Point2D(tl_vp.x, tl_vp.y - 2.0),
                f"#{idx_num} ({area_px:.0f} px²)",
                col,
                is_selected=sel,
            )

    def _render_geometry_shape(
        self,
        painter: QPainter,
        mtype: MeasurementToolType,
        img_points: list[Point2D],
        color: QColor,
        *,
        is_selected: bool,
        is_preview: bool,
    ) -> None:
        vp_pts = [self.transform.image_to_viewport(p.x, p.y) for p in img_points]
        pen_style = Qt.PenStyle.DashLine if is_preview else Qt.PenStyle.SolidLine
        line_w = 2.4 if is_selected else 1.8
        pen = QPen(color, line_w, pen_style)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        if mtype == MeasurementToolType.POINT and vp_pts:
            p0 = vp_pts[0]
            painter.drawLine(QPointF(p0.x - 8, p0.y), QPointF(p0.x + 8, p0.y))
            painter.drawLine(QPointF(p0.x, p0.y - 8), QPointF(p0.x, p0.y + 8))
            painter.drawEllipse(QPointF(p0.x, p0.y), 4.0, 4.0)

        elif mtype == MeasurementToolType.DISTANCE and len(vp_pts) >= 2:
            self._draw_dimension_segment(painter, vp_pts[0], vp_pts[1])

        elif mtype == MeasurementToolType.HORIZONTAL_DISTANCE and len(vp_pts) >= 2:
            p0, p1 = vp_pts[0], vp_pts[1]
            proj = Point2D(p1.x, p0.y)
            self._draw_dimension_segment(painter, p0, proj)
            guide_pen = QPen(color, 1.0, Qt.PenStyle.DotLine)
            painter.setPen(guide_pen)
            painter.drawLine(QPointF(p1.x, p0.y), QPointF(p1.x, p1.y))
            painter.setPen(pen)

        elif mtype == MeasurementToolType.VERTICAL_DISTANCE and len(vp_pts) >= 2:
            p0, p1 = vp_pts[0], vp_pts[1]
            proj = Point2D(p0.x, p1.y)
            self._draw_dimension_segment(painter, p0, proj)
            guide_pen = QPen(color, 1.0, Qt.PenStyle.DotLine)
            painter.setPen(guide_pen)
            painter.drawLine(QPointF(p0.x, p1.y), QPointF(p1.x, p1.y))
            painter.setPen(pen)

        elif mtype == MeasurementToolType.PARALLEL_LINE:
            if len(vp_pts) >= 2:
                painter.drawLine(QPointF(vp_pts[0].x, vp_pts[0].y), QPointF(vp_pts[1].x, vp_pts[1].y))
            if len(img_points) >= 3:
                try:
                    _, foot_img = parallel_line_distance(img_points[0], img_points[1], img_points[2])
                    foot_vp = self.transform.image_to_viewport(foot_img.x, foot_img.y)
                    dx = vp_pts[1].x - vp_pts[0].x
                    dy = vp_pts[1].y - vp_pts[0].y
                    p2_vp = vp_pts[2]
                    painter.drawLine(
                        QPointF(p2_vp.x - dx * 0.5, p2_vp.y - dy * 0.5),
                        QPointF(p2_vp.x + dx * 0.5, p2_vp.y + dy * 0.5),
                    )
                    self._draw_dimension_segment(painter, foot_vp, p2_vp)
                except ValueError:
                    pass

        elif mtype == MeasurementToolType.POLYLINE and len(vp_pts) >= 2:
            for i in range(len(vp_pts) - 1):
                painter.drawLine(
                    QPointF(vp_pts[i].x, vp_pts[i].y),
                    QPointF(vp_pts[i + 1].x, vp_pts[i + 1].y),
                )

        elif mtype == MeasurementToolType.ANGLE:
            if len(vp_pts) >= 2:
                painter.drawLine(QPointF(vp_pts[1].x, vp_pts[1].y), QPointF(vp_pts[0].x, vp_pts[0].y))
            if len(vp_pts) >= 3:
                painter.drawLine(QPointF(vp_pts[1].x, vp_pts[1].y), QPointF(vp_pts[2].x, vp_pts[2].y))
                self._draw_angle_arc(painter, vp_pts[0], vp_pts[1], vp_pts[2])

        elif mtype == MeasurementToolType.RECTANGLE and len(vp_pts) >= 2:
            rect = QRectF(
                QPointF(vp_pts[0].x, vp_pts[0].y),
                QPointF(vp_pts[1].x, vp_pts[1].y),
            ).normalized()
            fill_c = QColor(color)
            fill_c.setAlpha(28)
            painter.fillRect(rect, fill_c)
            painter.drawRect(rect)

        elif mtype in (MeasurementToolType.CIRCLE_CENTER, MeasurementToolType.RADIUS) and len(img_points) >= 2:
            c_vp = vp_pts[0]
            r_img = img_points[0].distance_to(img_points[1])
            r_vp = self.transform.image_distance_to_viewport(r_img)
            painter.drawEllipse(QPointF(c_vp.x, c_vp.y), r_vp, r_vp)
            painter.drawLine(QPointF(c_vp.x, c_vp.y), QPointF(vp_pts[1].x, vp_pts[1].y))
            painter.drawLine(QPointF(c_vp.x - 4, c_vp.y), QPointF(c_vp.x + 4, c_vp.y))
            painter.drawLine(QPointF(c_vp.x, c_vp.y - 4), QPointF(c_vp.x, c_vp.y + 4))

        elif mtype == MeasurementToolType.DIAMETER and len(img_points) >= 2:
            c_img = Point2D(
                (img_points[0].x + img_points[1].x) * 0.5,
                (img_points[0].y + img_points[1].y) * 0.5,
            )
            c_vp = self.transform.image_to_viewport(c_img.x, c_img.y)
            r_vp = self.transform.image_distance_to_viewport(img_points[0].distance_to(img_points[1]) * 0.5)
            painter.drawEllipse(QPointF(c_vp.x, c_vp.y), r_vp, r_vp)
            self._draw_dimension_segment(painter, vp_pts[0], vp_pts[1])

        elif mtype == MeasurementToolType.CIRCLE_THREE_POINT:
            if len(vp_pts) == 2:
                painter.drawLine(QPointF(vp_pts[0].x, vp_pts[0].y), QPointF(vp_pts[1].x, vp_pts[1].y))
            elif len(img_points) >= 3:
                try:
                    c_img, r_img = circle_from_three_points(img_points[0], img_points[1], img_points[2])
                    c_vp = self.transform.image_to_viewport(c_img.x, c_img.y)
                    r_vp = self.transform.image_distance_to_viewport(r_img)
                    painter.drawEllipse(QPointF(c_vp.x, c_vp.y), r_vp, r_vp)
                    painter.drawLine(QPointF(c_vp.x - 4, c_vp.y), QPointF(c_vp.x + 4, c_vp.y))
                    painter.drawLine(QPointF(c_vp.x, c_vp.y - 4), QPointF(c_vp.x, c_vp.y + 4))
                except ValueError:
                    painter.drawLine(QPointF(vp_pts[0].x, vp_pts[0].y), QPointF(vp_pts[2].x, vp_pts[2].y))

        elif mtype == MeasurementToolType.ELLIPSE and len(vp_pts) >= 2:
            rect = QRectF(
                QPointF(vp_pts[0].x, vp_pts[0].y),
                QPointF(vp_pts[1].x, vp_pts[1].y),
            ).normalized()
            fill_c = QColor(color)
            fill_c.setAlpha(25)
            painter.setBrush(fill_c)
            painter.drawEllipse(rect)
            painter.setBrush(Qt.BrushStyle.NoBrush)

        elif mtype in (MeasurementToolType.POLYGON, MeasurementToolType.FREEHAND_AREA) and len(vp_pts) >= 2:
            poly = QPolygonF([QPointF(p.x, p.y) for p in vp_pts])
            fill_c = QColor(color)
            fill_c.setAlpha(30)
            path = QPainterPath()
            path.addPolygon(poly)
            path.closeSubpath()
            painter.fillPath(path, fill_c)
            painter.drawPolygon(poly)

        elif mtype == MeasurementToolType.ARC:
            if len(vp_pts) == 2:
                painter.drawLine(QPointF(vp_pts[0].x, vp_pts[0].y), QPointF(vp_pts[1].x, vp_pts[1].y))
            elif len(img_points) >= 3:
                try:
                    am = arc_metrics_from_three_points(img_points[0], img_points[1], img_points[2])
                    c_vp = self.transform.image_to_viewport(am.center.x, am.center.y)
                    r_vp = self.transform.image_distance_to_viewport(am.radius)
                    arc_rect = QRectF(c_vp.x - r_vp, c_vp.y - r_vp, 2.0 * r_vp, 2.0 * r_vp)
                    painter.drawArc(
                        arc_rect,
                        int(round(am.start_angle_deg * 16.0)),
                        int(round(am.span_angle_deg * 16.0)),
                    )
                except ValueError:
                    painter.drawLine(QPointF(vp_pts[0].x, vp_pts[0].y), QPointF(vp_pts[2].x, vp_pts[2].y))

        # Draw control handles on vertices when selected or for non-freehand shapes
        if is_selected or mtype != MeasurementToolType.FREEHAND_AREA:
            handle_pts = vp_pts if mtype != MeasurementToolType.FREEHAND_AREA else vp_pts[:: max(1, len(vp_pts) // 8)]
            painter.setBrush(QColor("#1E2024") if is_selected else color)
            for hp in handle_pts:
                r = self.HANDLE_RADIUS_PX if is_selected else 3.0
                painter.drawEllipse(QPointF(hp.x, hp.y), r, r)
            painter.setBrush(Qt.BrushStyle.NoBrush)

    @staticmethod
    def _draw_dimension_segment(painter: QPainter, p0: Point2D, p1: Point2D) -> None:
        painter.drawLine(QPointF(p0.x, p0.y), QPointF(p1.x, p1.y))
        dx = p1.x - p0.x
        dy = p1.y - p0.y
        length = math.hypot(dx, dy)
        if length < 6.0:
            return
        nx, ny = -dy / length, dx / length
        tick = 5.0
        painter.drawLine(
            QPointF(p0.x - nx * tick, p0.y - ny * tick),
            QPointF(p0.x + nx * tick, p0.y + ny * tick),
        )
        painter.drawLine(
            QPointF(p1.x - nx * tick, p1.y - ny * tick),
            QPointF(p1.x + nx * tick, p1.y + ny * tick),
        )

    @staticmethod
    def _draw_angle_arc(painter: QPainter, p1: Point2D, vertex: Point2D, p2: Point2D) -> None:
        r = min(28.0, vertex.distance_to(p1) * 0.4, vertex.distance_to(p2) * 0.4)
        if r < 6.0:
            return
        a1 = math.degrees(math.atan2(-(p1.y - vertex.y), p1.x - vertex.x))
        a2 = math.degrees(math.atan2(-(p2.y - vertex.y), p2.x - vertex.x))
        diff = (a2 - a1 + 180.0) % 360.0 - 180.0
        rect = QRectF(vertex.x - r, vertex.y - r, 2.0 * r, 2.0 * r)
        painter.drawArc(rect, int(round(a1 * 16.0)), int(round(diff * 16.0)))

    def _compute_label_anchor_viewport(
        self,
        mtype: MeasurementToolType,
        img_points: list[Point2D],
    ) -> Point2D:
        if not img_points:
            return Point2D(40.0, 40.0)
        if mtype == MeasurementToolType.ANGLE and len(img_points) >= 2:
            vp = self.transform.image_to_viewport(img_points[1].x, img_points[1].y)
            return Point2D(vp.x + 14.0, vp.y - 14.0)
        avg_x = sum(p.x for p in img_points) / len(img_points)
        avg_y = sum(p.y for p in img_points) / len(img_points)
        vp = self.transform.image_to_viewport(avg_x, avg_y)
        return Point2D(vp.x + 10.0, vp.y - 12.0)

    @staticmethod
    def _draw_label_badge(
        painter: QPainter,
        anchor_vp: Point2D,
        text: str,
        color: QColor,
        is_selected: bool,
    ) -> None:
        font = QFont("Segoe UI", 8, QFont.Weight.DemiBold if is_selected else QFont.Weight.Normal)
        painter.setFont(font)
        fm = painter.fontMetrics()
        w = fm.horizontalAdvance(text) + 12
        h = fm.height() + 6
        rect = QRectF(anchor_vp.x, anchor_vp.y - h, float(w), float(h))

        painter.fillRect(rect, QColor(20, 23, 28, 215))
        border_pen = QPen(color, 1.4 if is_selected else 1.0)
        painter.setPen(border_pen)
        painter.drawRect(rect)

        painter.setPen(QColor("#FFFFFF") if is_selected else color)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _draw_crosshair(self, painter: QPainter, pos: QPoint) -> None:
        pen = QPen(QColor(0, 180, 216, 150), 1.0, Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawLine(0, pos.y(), self.width(), pos.y())
        painter.drawLine(pos.x(), 0, pos.x(), self.height())

        if self._qimage is not None:
            img_pt = self.transform.viewport_to_image(pos.x(), pos.y())
            coord_text = f"({img_pt.x:.1f}, {img_pt.y:.1f} px)"
            font = QFont("Consolas", 8)
            painter.setFont(font)
            badge_rect = QRectF(pos.x() + 12, pos.y() + 12, 128, 20)
            painter.fillRect(badge_rect, QColor(20, 24, 30, 210))
            painter.setPen(QColor("#00E5FF"))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, coord_text)

    def _draw_rulers(self, painter: QPainter) -> None:
        r_thick = self.RULER_THICKNESS
        ruler_bg = QColor(Palette.VIEWPORT_RULER_BG)
        painter.fillRect(0, 0, self.width(), r_thick, ruler_bg)
        painter.fillRect(0, 0, r_thick, self.height(), ruler_bg)

        border_pen = QPen(QColor("#3E4451"), 1.0)
        painter.setPen(border_pen)
        painter.drawLine(0, r_thick, self.width(), r_thick)
        painter.drawLine(r_thick, 0, r_thick, self.height())

        font = QFont("Segoe UI", 7)
        painter.setFont(font)
        tick_pen = QPen(QColor(Palette.VIEWPORT_RULER_TEXT), 1.0)
        painter.setPen(tick_pen)

        zoom = self.transform.zoom
        raw_step = 80.0 / zoom
        nice_steps = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000]
        step = next((s for s in nice_steps if s >= raw_step), 2000)

        img_left = int(self.transform.viewport_to_image(r_thick, 0).x // step) * step
        img_right = int(self.transform.viewport_to_image(self.width(), 0).x) + step
        for ix in range(img_left, img_right, step):
            vx = self.transform.image_to_viewport(float(ix), 0.0).x
            if vx < r_thick or vx > self.width():
                continue
            painter.drawLine(int(vx), r_thick - 6, int(vx), r_thick)
            painter.drawText(int(vx) + 3, r_thick - 7, f"{ix}")

        img_top = int(self.transform.viewport_to_image(0, r_thick).y // step) * step
        img_bottom = int(self.transform.viewport_to_image(0, self.height()).y) + step
        for iy in range(img_top, img_bottom, step):
            vy = self.transform.image_to_viewport(0.0, float(iy)).y
            if vy < r_thick or vy > self.height():
                continue
            painter.drawLine(r_thick - 6, int(vy), r_thick, int(vy))
            painter.drawText(2, int(vy) - 2, f"{iy}")

        painter.fillRect(0, 0, r_thick, r_thick, QColor("#1B1E23"))
        painter.drawText(QRectF(0, 0, r_thick, r_thick), Qt.AlignmentFlag.AlignCenter, "px")

    def _draw_side_by_side_panes(self, painter: QPainter, left_target_rect: QRectF) -> None:
        """Render synchronized Left (Reference A) and Right (Comparison B) panes."""
        if self._qimage is None or self._side_by_side_qimage is None:
            return
        split_x = self.width() * 0.5
        vh = float(self.height())
        r_offset = float(self.RULER_THICKNESS) if self._show_rulers else 0.0

        # Left Pane: Reference Image A
        painter.save()
        painter.setClipRect(QRectF(r_offset, r_offset, max(1.0, split_x - r_offset), vh - r_offset))
        painter.drawImage(left_target_rect, self._qimage)
        painter.setPen(QPen(QColor("#495057"), 1.0))
        painter.drawRect(left_target_rect)
        self._draw_pane_header_badge(painter, r_offset + 12.0, r_offset + 10.0, "IMAGE A — REFERENCE", QColor("#0284C7"))
        painter.restore()

        # Right Pane: Comparison Image B (synchronized zoom & pan, shifted by +split_x/2 for centered dual view)
        right_target_rect = left_target_rect.translated(split_x * 0.5, 0.0)
        painter.save()
        painter.setClipRect(QRectF(split_x, r_offset, max(1.0, self.width() - split_x), vh - r_offset))
        painter.drawImage(right_target_rect, self._side_by_side_qimage)
        painter.setPen(QPen(QColor("#495057"), 1.0))
        painter.drawRect(right_target_rect)
        self._draw_pane_header_badge(
            painter, split_x + 12.0, r_offset + 10.0, "IMAGE B — COMPARISON (SYNCED)", QColor("#10B981")
        )
        painter.restore()

        # Center Split Divider
        painter.save()
        painter.setPen(QPen(QColor("#00E5FF"), 2.0))
        painter.drawLine(QPointF(split_x, r_offset), QPointF(split_x, vh))
        painter.restore()

    @staticmethod
    def _draw_pane_header_badge(
        painter: QPainter, x: float, y: float, label: str, accent: QColor
    ) -> None:
        rect = QRectF(x, y, 215.0, 22.0)
        painter.fillRect(rect, QColor(20, 23, 28, 220))
        painter.setPen(QPen(accent, 1.4))
        painter.drawRect(rect)
        painter.setPen(QColor("#FFFFFF"))
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)

    def _draw_hud_badge(self, painter: QPainter) -> None:
        w, h = self.image_dimensions
        if self._comparison_mode_label:
            src_tag = self._comparison_mode_label
        else:
            src_tag = "LIVE STREAM" if self._is_live_stream else "STATIC"
        mode_text = (
            f"{src_tag} | {w}×{h} px | Zoom {self.transform.zoom * 100.0:.1f}% | {self._calibration_label}"
        )
        rect = QRectF(self.width() - 465, 28, 455, 24)
        painter.fillRect(rect, QColor(24, 27, 32, 200))
        border_col = "#F59E0B" if self._comparison_mode_label else ("#06D6A0" if self._is_live_stream else "#3E4451")
        painter.setPen(QColor(border_col))
        painter.drawRect(rect)
        painter.setPen(QColor("#D0D7E2"))
        painter.setFont(QFont("Segoe UI", 8))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, mode_text)
