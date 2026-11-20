"""Dedicated PySide6 Image Viewport widget with exact coordinate transformation and CAD overlays.

Supports static and live images, mouse-wheel anchored zoom, mouse-drag pan,
pixel rulers, image-space grid, crosshair with real-time pixel coordinate
readout, interactive creation/selection/dragging for all 16 measurement tools,
and context menu actions.
"""

from __future__ import annotations

import copy
from datetime import datetime, timezone
import math
import time

import cv2
import numpy as np
import numpy.typing as npt
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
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

from app.constants import (
    SNAP_ENABLED_MEASUREMENT_TOOLS,
    MeasurementToolType,
    MeasurementUnit,
    Palette,
)
from core.calibration.calibration_models import CalibrationSnapshot
from core.calibration.digital_reticle import (
    DigitalReticleConfig,
    DigitalReticleRenderer,
    ReticleSpacingMetrics,
)
from core.calibration.multi_reference_detector import generate_multi_reference_target_image
from core.drafting_assistance import (
    AcquiredGeometryReference,
    ConstraintPipeline,
    DraftingCommitAuditRecord,
    DraftingPointResolution,
    MeasurementPointAcquisitionMethod,
    MeasurementPointProvenance,
    ObjectSnapEngine,
    OrthoAxis,
    OrthoResult,
    OrthoSettings,
    ReferenceAcquisitionContext,
    SnapCandidate,
    SnapMode,
    SnapResult,
    SnapSettings,
    TrackingAxis,
    TrackingManager,
    TrackingResult,
    TrackingSettings,
    WinningConstraint,
    acquire_geometry_reference,
    validate_uncommitted_reference,
)
from core.edge_detection.edge_snap_models import EdgeSnapResult, EdgeSnapStatus
from core.geometry_overlay.annotation_geometry_generator import AnnotationGeometryGenerator
from core.geometry_overlay.annotation_hit_tester import (
    AnnotationHitTarget,
    AnnotationHitTester,
)
from core.geometry_overlay.geometry_manager import GeometryManager
from core.geometry_overlay.geometry_models import (
    CircleGeometry,
    GeometryDimension,
    GeometryDimensionType,
    GeometryObject,
    GeometryType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from core.measurement.geometry import (
    arc_metrics_from_three_points,
    circle_from_three_points,
    euclidean_distance,
    parallel_line_distance,
    point_to_segment_distance,
    polygon_area_shoelace,
    polyline_length,
)
from core.measurement.measurement_engine import MeasurementEngine
from core.measurement.measurement_models import MeasurementRecord
from ui.dimension_annotation_renderer import (
    DimensionAnnotationRenderer,
    PreparedDimensionAnnotation,
    format_dimension_annotation_text,
)
from ui.geometry_overlay_renderer import GeometryOverlayRenderer, GeometryToolMode
from ui.ortho_feedback_renderer import OrthoFeedbackRenderer
from ui.construction_hud_renderer import (
    ConstructionHudRenderer,
    ConstructionHudState,
    build_construction_hud_state,
)
from ui.snap_feedback_renderer import SnapFeedbackRenderer
from ui.tracking_feedback_renderer import TrackingFeedbackRenderer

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


_DISTANCE_DISCRETE_SNAP_MODES: tuple[SnapMode, ...] = (
    SnapMode.INTERSECTION,
    SnapMode.ENDPOINT,
    SnapMode.CENTER,
    SnapMode.QUADRANT,
    SnapMode.MIDPOINT,
)
_DISTANCE_REFERENCE_DEPENDENT_SNAP_MODES: frozenset[SnapMode] = frozenset(
    {SnapMode.PERPENDICULAR, SnapMode.TANGENT}
)
_DISTANCE_ALL_SNAP_MODES: tuple[SnapMode, ...] = (
    SnapMode.INTERSECTION,
    SnapMode.ENDPOINT,
    SnapMode.CENTER,
    SnapMode.QUADRANT,
    SnapMode.MIDPOINT,
    SnapMode.PERPENDICULAR,
    SnapMode.TANGENT,
    SnapMode.NEAREST,
)


class MicroscopeViewport(QWidget):
    """Interactive microscope image viewport with exact coordinate mapping and overlay editing."""

    cursor_moved = Signal(object, object, str)
    cursor_image_hovered = Signal(object)
    zoom_changed = Signal(float)
    image_loaded = Signal(int, int)

    # Phase 4 Measurement interaction signals
    measurement_points_completed = Signal(object, object)
    measurement_selected_in_viewport = Signal(object)
    drag_edit_started = Signal()
    vertex_dragged = Signal(str, int, object)
    vertex_drag_completed = Signal(str, int, object)
    measurement_translated = Signal(str, float, float)
    delete_selected_requested = Signal()
    edit_label_requested = Signal(str)
    change_color_requested = Signal(str)
    toggle_visibility_requested = Signal(str)
    accept_pending_snap_requested = Signal()
    reject_pending_snap_requested = Signal()

    # Phase 5B.2 Geometry Overlay interaction signals
    geometry_tool_changed = Signal(object)
    geometry_point_created = Signal(object)
    geometry_line_created = Signal(object, object)
    geometry_circle_created = Signal(object, float)
    geometry_circle_points_created = Signal(object, object)
    geometry_rectangle_created = Signal(object, float, float)
    geometry_selected = Signal(object, bool)
    geometry_move_completed = Signal(str, float, float)
    geometry_resize_completed = Signal(str, int, object)
    geometry_delete_requested = Signal(str)
    geometry_delete_selected_requested = Signal()
    geometry_interaction_cancelled = Signal()
    anchor_picked = Signal(object)
    anchor_pick_cancelled = Signal()
    reference_line_picked = Signal(str)
    reference_line_pick_cancelled = Signal()
    reference_line_pick_rejected = Signal(str)
    annotation_selected = Signal(object)
    annotation_drag_completed = Signal(str, str, float, float)
    osnap_settings_changed = Signal(object)
    ortho_settings_changed = Signal(object)
    tracking_settings_changed = Signal(object)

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
        self._geometry_overlays: list[GeometryObject] = []
        self._geometry_selected_ids: set[str] = set()
        self._geometry_dimensions: list[GeometryDimension] = []
        self._dimension_annotations: list[PreparedDimensionAnnotation] = []
        self._suppressed_intrinsic_keys: set[tuple[str, GeometryDimensionType]] = set()
        self._geometry_tool: GeometryToolMode = GeometryToolMode.NONE
        self._geometry_manager_ref: GeometryManager | None = None
        self._geometry_draft_points: list[Point2D] = []
        self._geometry_dragging_vertex: tuple[str, int, GeometryObject] | None = None
        self._geometry_dragging_body: tuple[str, Point2D, GeometryObject] | None = None
        self._geometry_preview_override: GeometryObject | None = None
        self._numeric_geometry_preview: GeometryObject | None = None
        self._appearance_preview_override: tuple[str, Any, str | None] | None = None
        self._selected_annotation_id: str | None = None
        self._annotation_dragging: tuple[str, str, Point2D, PreparedDimensionAnnotation] | None = None
        self._annotation_preview_override: PreparedDimensionAnnotation | None = None
        self._preview_ann_generator = AnnotationGeometryGenerator()
        self._osnap_settings = SnapSettings()
        self._active_snap_result: SnapResult | None = None
        self._ortho_settings = OrthoSettings()
        self._active_ortho_result: OrthoResult | None = None
        self._tracking_settings = TrackingSettings()
        self._tracking_manager = TrackingManager()
        self._active_tracking_result: TrackingResult | None = None
        self._active_tracking_image_id: str = ""
        self._ost_hover_cursor_img: Point2D | None = None
        self._ost_dwell_timer = QTimer(self)
        self._ost_dwell_timer.setSingleShot(True)
        self._ost_dwell_timer.timeout.connect(self._on_ost_dwell_timeout)
        self._draft_point_resolutions: list[DraftingPointResolution] = []
        self._active_draft_resolution: DraftingPointResolution | None = None
        self._last_construction_hud_state: ConstructionHudState | None = None
        self._anchor_pick_active: bool = False
        self._anchor_pick_prev_cursor: Qt.CursorShape | None = None
        self._reference_line_pick_active: bool = False
        self._reference_line_pick_prev_cursor: Qt.CursorShape | None = None
        self._reference_line_hover_id: str | None = None
        self._selected_reference_line_id: str | None = None
        self._last_commit_resolutions: tuple[DraftingPointResolution, ...] = ()
        self._commit_audit_log: list[DraftingCommitAuditRecord] = []
        self._pending_committed_geometry_id: str | None = None
        self._pending_final_resolved_img: Point2D | None = None
        self._pending_final_start_resolved_img: Point2D | None = None
        self._edge_snap_enabled_provider: object | None = None
        self._cursor_viewport_pos_f: QPointF | None = None
        self._last_commit_used_osnap: bool = False
        self._measurement_engine_ref: MeasurementEngine | None = None
        self._geometry_controller_ref: object | None = None
        self._preview_calibration_provider: object | None = None
        self._measurement_ref_context: ReferenceAcquisitionContext | None = None
        self._measurement_draft_provenance: list[MeasurementPointProvenance] = []
        self._last_measurement_commit_provenance: tuple[MeasurementPointProvenance, ...] = ()
        self._pending_measurement_constraint_resolution: tuple[DraftingPointResolution, Point2D] | None = None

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
        self._edge_snap_interceptor: object | None = None
        self._edge_snap_preview_result: EdgeSnapResult | None = None
        self._edge_snap_is_pending: bool = False
        self._edge_snap_show_search_region: bool = True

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

    def bind_geometry_manager(self, manager: GeometryManager | None) -> None:
        """Attach GeometryManager reference for image-space geometry hit-testing."""
        self._geometry_manager_ref = manager
        self._ost_dwell_timer.stop()
        self._ost_hover_cursor_img = None
        self._tracking_manager.clear()
        self._active_tracking_result = None

    def bind_geometry_controller(self, controller: object | None) -> None:
        """Attach GeometryController for read-only geometric reference acquisition."""
        self._geometry_controller_ref = controller
        self._measurement_ref_context = None
        self._measurement_draft_provenance.clear()

    def set_preview_calibration_provider(self, provider: object | None) -> None:
        """Register callable `() -> tuple[CalibrationSnapshot | None, MeasurementUnit | None, bool]`."""
        self._preview_calibration_provider = provider

    @property
    def last_measurement_commit_provenance(self) -> tuple[MeasurementPointProvenance, ...]:
        """Return per-point provenance for the most recently committed measurement."""
        return self._last_measurement_commit_provenance

    def set_edge_snap_enabled_provider(self, provider: object | None) -> None:
        """Register callable `() -> bool` reporting active Raster Edge Snap state."""
        self._edge_snap_enabled_provider = provider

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

    def set_edge_snap_interceptor(self, callback: object | None) -> None:
        """Register an optional callback `(tool, img_pt, draft_points) -> bool` for Sub-Pixel Edge Snapping."""
        self._edge_snap_interceptor = callback

    def set_edge_snap_preview(
        self,
        result: EdgeSnapResult | None,
        *,
        is_pending: bool = False,
        show_search_region: bool = True,
    ) -> None:
        """Set or clear the non-destructive sub-pixel edge snap preview overlay."""
        self._edge_snap_preview_result = result
        self._edge_snap_is_pending = bool(is_pending and result is not None)
        self._edge_snap_show_search_region = bool(show_search_region)
        self.update()

    def clear_edge_snap_preview(self) -> None:
        """Clear any active or pending sub-pixel edge snap preview overlay."""
        self._edge_snap_preview_result = None
        self._edge_snap_is_pending = False
        self.update()

    @property
    def edge_snap_preview_result(self) -> EdgeSnapResult | None:
        return self._edge_snap_preview_result

    @property
    def has_pending_edge_snap(self) -> bool:
        return self._edge_snap_is_pending and self._edge_snap_preview_result is not None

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
        if self._anchor_pick_active:
            self.cancel_anchor_pick(emit_signal=True)
        self._active_tool = tool
        self._draft_points.clear()
        self._measurement_draft_provenance.clear()
        self._pending_measurement_constraint_resolution = None
        self._measurement_ref_context = None
        self._active_snap_result = None
        self._active_ortho_result = None
        self._active_tracking_result = None
        self._ost_dwell_timer.stop()
        self._ost_hover_cursor_img = None
        self._tracking_manager.clear()
        self._is_freehand_drawing = False
        self._dragging_vertex = None
        self._dragging_measurement_id = None

        if tool not in (MeasurementToolType.SELECT, MeasurementToolType.PAN):
            self.clear_numeric_geometry_preview()
            if self._geometry_tool != GeometryToolMode.NONE:
                self._geometry_tool = GeometryToolMode.NONE
                self.cancel_geometry_interaction()
                self.geometry_tool_changed.emit(GeometryToolMode.NONE)

        if tool == MeasurementToolType.PAN:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif tool == MeasurementToolType.SELECT and self._geometry_tool == GeometryToolMode.NONE:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        elif self._geometry_tool == GeometryToolMode.NONE or self._geometry_tool != GeometryToolMode.SELECT:
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    @property
    def geometry_tool(self) -> GeometryToolMode:
        """Return currently active Geometry Overlay tool mode."""
        return self._geometry_tool

    def set_geometry_tool(self, mode: GeometryToolMode) -> None:
        """Activate a Geometry Overlay tool mode (or NONE to deactivate)."""
        if self._anchor_pick_active:
            self.cancel_anchor_pick(emit_signal=True)
        self.cancel_active_draft()
        self.cancel_geometry_interaction()
        self._geometry_tool = mode
        if mode != GeometryToolMode.NONE:
            self._active_tool = MeasurementToolType.SELECT
        if mode in (
            GeometryToolMode.POINT,
            GeometryToolMode.LINE,
            GeometryToolMode.CIRCLE,
            GeometryToolMode.RECTANGLE,
        ):
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        self.geometry_tool_changed.emit(mode)
        self.update()

    def cancel_geometry_interaction(self) -> None:
        """Cancel any in-progress geometry or annotation draft, move, or resize preview without committing."""
        if self._anchor_pick_active:
            self.cancel_anchor_pick(emit_signal=True)
        had_active_preview = (
            self._numeric_geometry_preview is not None
            or self._geometry_preview_override is not None
            or self._appearance_preview_override is not None
            or self._annotation_preview_override is not None
        )
        self._geometry_draft_points.clear()
        self._draft_point_resolutions.clear()
        self._geometry_dragging_vertex = None
        self._geometry_dragging_body = None
        self._geometry_preview_override = None
        self._numeric_geometry_preview = None
        self._appearance_preview_override = None
        self._annotation_dragging = None
        self._annotation_preview_override = None
        self._active_snap_result = None
        self._active_ortho_result = None
        self._active_draft_resolution = None
        self._last_construction_hud_state = None
        self._ost_dwell_timer.stop()
        self._ost_hover_cursor_img = None
        self._tracking_manager.clear()
        self._active_tracking_result = None
        self.update()
        if had_active_preview:
            self.geometry_interaction_cancelled.emit()

    def _restore_tool_cursor(self) -> None:
        """Restore the appropriate cursor for the currently active geometry or measurement tool."""
        if self._is_geometry_creation_tool():
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif self._active_tool == MeasurementToolType.PAN:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif (
            self._geometry_tool == GeometryToolMode.NONE
            and self._active_tool != MeasurementToolType.SELECT
        ):
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def set_osnap_settings(self, settings: SnapSettings) -> None:
        """Update Object Snap (OSNAP) settings used during geometry creation and measurement snapping."""
        if settings == self._osnap_settings:
            return
        self._osnap_settings = settings
        if not settings.enabled or (
            self._active_snap_result is not None
            and self._active_snap_result.snap_mode is not None
            and not settings.is_mode_enabled(self._active_snap_result.snap_mode)
        ):
            self._active_snap_result = None
        self.osnap_settings_changed.emit(settings)
        self.update()

    @property
    def osnap_settings(self) -> SnapSettings:
        return self._osnap_settings

    @property
    def active_snap_result(self) -> SnapResult | None:
        return self._active_snap_result

    def set_ortho_settings(self, settings: OrthoSettings) -> None:
        """Update Ortho Tracking settings used during geometry creation."""
        if settings == self._ortho_settings:
            return
        self._ortho_settings = settings
        if not settings.enabled:
            self._active_ortho_result = None
        self.ortho_settings_changed.emit(settings)
        self.update()

    @property
    def ortho_settings(self) -> OrthoSettings:
        return self._ortho_settings

    @property
    def active_ortho_result(self) -> OrthoResult | None:
        return self._active_ortho_result

    def set_tracking_settings(self, settings: TrackingSettings) -> None:
        """Update Object Snap Tracking (OST) settings used during geometry creation."""
        if settings == self._tracking_settings:
            return
        self._tracking_settings = settings
        if not settings.enabled:
            self._ost_dwell_timer.stop()
            self._ost_hover_cursor_img = None
            self._tracking_manager.clear()
            self._active_tracking_result = None
        self.tracking_settings_changed.emit(settings)
        self.update()

    @property
    def tracking_settings(self) -> TrackingSettings:
        return self._tracking_settings

    @property
    def tracking_manager(self) -> TrackingManager:
        return self._tracking_manager

    @property
    def active_tracking_result(self) -> TrackingResult | None:
        return self._active_tracking_result

    def set_active_tracking_image_id(self, image_id: str) -> None:
        """Update active image ID and clear OST/measurement acquisition references if the image changed."""
        if image_id != self._active_tracking_image_id:
            self._active_tracking_image_id = image_id
            self._ost_dwell_timer.stop()
            self._ost_hover_cursor_img = None
            self._tracking_manager.clear()
            self._active_tracking_result = None
            self._measurement_ref_context = None
            if self._draft_points:
                self.cancel_active_draft()

    @property
    def last_commit_used_osnap(self) -> bool:
        return self._last_commit_used_osnap

    @property
    def last_commit_resolutions(self) -> tuple[DraftingPointResolution, ...]:
        return self._last_commit_resolutions

    @property
    def last_commit_audit(self) -> DraftingCommitAuditRecord | None:
        return self._commit_audit_log[-1] if self._commit_audit_log else None

    @property
    def commit_audit_log(self) -> tuple[DraftingCommitAuditRecord, ...]:
        return tuple(self._commit_audit_log)

    def clear_commit_audit_log(self) -> None:
        self._commit_audit_log.clear()

    def _record_commit_audit(
        self,
        res: DraftingPointResolution,
        *,
        start_res: DraftingPointResolution | None = None,
    ) -> None:
        edge_on = (
            bool(self._edge_snap_enabled_provider())
            if callable(self._edge_snap_enabled_provider)
            else False
        )
        trk_ids: list[str] = []
        if start_res is not None and start_res.tracking_result is not None and start_res.tracking_result.active:
            trk_ids.extend(start_res.tracking_result.reference_ids)
        if res.tracking_result is not None and res.tracking_result.active:
            for tid in res.tracking_result.reference_ids:
                if tid not in trk_ids:
                    trk_ids.append(tid)
        rec = DraftingCommitAuditRecord(
            raw_cursor_img=res.original_position,
            resolved_img=res.resolved_position,
            winning_constraint=res.winning_constraint,
            snap_mode=res.snap_result.snap_mode if res.snapped else None,
            tracking_reference_ids=tuple(trk_ids),
            active_geometry_tool=self._geometry_tool.value,
            viewport_zoom=float(self.transform.zoom),
            osnap_enabled=bool(self._osnap_settings.enabled),
            ost_enabled=bool(self._tracking_settings.enabled),
            ortho_enabled=bool(self._ortho_settings.enabled),
            edge_snap_enabled=edge_on,
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            committed_geometry_id=self._pending_committed_geometry_id,
            start_raw_cursor_img=start_res.original_position if start_res is not None else None,
            start_resolved_img=start_res.resolved_position if start_res is not None else None,
            start_winning_constraint=start_res.winning_constraint if start_res is not None else None,
        )
        self._pending_committed_geometry_id = None
        if self._pending_final_resolved_img is not None:
            rec = DraftingCommitAuditRecord(
                raw_cursor_img=rec.raw_cursor_img,
                resolved_img=self._pending_final_resolved_img,
                winning_constraint=rec.winning_constraint,
                snap_mode=rec.snap_mode,
                tracking_reference_ids=rec.tracking_reference_ids,
                active_geometry_tool=rec.active_geometry_tool,
                viewport_zoom=rec.viewport_zoom,
                osnap_enabled=rec.osnap_enabled,
                ost_enabled=rec.ost_enabled,
                ortho_enabled=rec.ortho_enabled,
                edge_snap_enabled=rec.edge_snap_enabled,
                timestamp_utc=rec.timestamp_utc,
                committed_geometry_id=rec.committed_geometry_id,
                start_raw_cursor_img=rec.start_raw_cursor_img,
                start_resolved_img=self._pending_final_start_resolved_img or rec.start_resolved_img,
                start_winning_constraint=rec.start_winning_constraint,
            )
            self._pending_final_resolved_img = None
            self._pending_final_start_resolved_img = None
        self._commit_audit_log.append(rec)

    def notify_committed_geometry(
        self,
        geometry_id: str,
        *,
        final_resolved_img: Point2D | None = None,
        final_start_resolved_img: Point2D | None = None,
    ) -> None:
        """Record the committed geometry ID and actual post-Edge-Snap coordinates for audit."""
        self._pending_committed_geometry_id = geometry_id
        self._pending_final_resolved_img = final_resolved_img
        self._pending_final_start_resolved_img = final_start_resolved_img

    @property
    def is_anchor_pick_active(self) -> bool:
        """Return True when temporary viewport Pick Anchor mode is active."""
        return self._anchor_pick_active

    def begin_anchor_pick(self) -> bool:
        """Enter temporary Pick Anchor mode without altering the selected geometry or measurement tool."""
        if self._image_bgr is None:
            self.anchor_pick_cancelled.emit()
            return False
        if self._reference_line_pick_active:
            self.cancel_reference_line_pick(emit_signal=True)
        if self._anchor_pick_active:
            return True
        self._draft_points.clear()
        self._geometry_draft_points.clear()
        self._draft_point_resolutions.clear()
        self._anchor_pick_prev_cursor = self.cursor().shape()
        self._anchor_pick_active = True
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.update()
        return True

    def cancel_anchor_pick(self, *, emit_signal: bool = True) -> None:
        """Exit temporary Pick Anchor mode and restore previous viewport cursor/state."""
        if not self._anchor_pick_active:
            return
        self._anchor_pick_active = False
        prev_cursor = self._anchor_pick_prev_cursor
        self._anchor_pick_prev_cursor = None
        if prev_cursor is not None:
            self.setCursor(prev_cursor)
        else:
            self._restore_tool_cursor()
        self._active_snap_result = None
        self._active_ortho_result = None
        self._active_tracking_result = None
        self._active_draft_resolution = None
        self._last_construction_hud_state = None
        self._ost_dwell_timer.stop()
        self._ost_hover_cursor_img = None
        self._tracking_manager.clear()
        self.update()
        if emit_signal:
            self.anchor_pick_cancelled.emit()

    @property
    def is_reference_line_pick_active(self) -> bool:
        """Return True when temporary viewport Pick Reference Line mode is active."""
        return self._reference_line_pick_active

    def set_active_reference_line_id(self, geometry_id: str | None) -> None:
        """Highlight the currently active reference line on the viewport without mutating selection."""
        new_id = str(geometry_id) if geometry_id else None
        if new_id != self._selected_reference_line_id:
            self._selected_reference_line_id = new_id
            self.update()

    def begin_reference_line_pick(self) -> bool:
        """Enter temporary Pick Reference Line mode without altering geometry selection or measurement tools."""
        if self._image_bgr is None:
            self.reference_line_pick_cancelled.emit()
            return False
        if self._anchor_pick_active:
            self.cancel_anchor_pick(emit_signal=True)
        if self._reference_line_pick_active:
            return True
        self._draft_points.clear()
        self._geometry_draft_points.clear()
        self._draft_point_resolutions.clear()
        self._reference_line_pick_prev_cursor = self.cursor().shape()
        self._reference_line_hover_id = None
        self._reference_line_pick_active = True
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update()
        return True

    def cancel_reference_line_pick(self, *, emit_signal: bool = True) -> None:
        """Exit temporary Pick Reference Line mode and restore previous viewport cursor/state."""
        if not self._reference_line_pick_active:
            return
        self._reference_line_pick_active = False
        self._reference_line_hover_id = None
        prev_cursor = self._reference_line_pick_prev_cursor
        self._reference_line_pick_prev_cursor = None
        if prev_cursor is not None:
            self.setCursor(prev_cursor)
        else:
            self._restore_tool_cursor()
        self.update()
        if emit_signal:
            self.reference_line_pick_cancelled.emit()

    def _hit_test_visible_reference_line(self, img_pt: Point2D) -> tuple[LineGeometry | None, GeometryObject | None]:
        """Return ``(hit_line, hit_other_geometry)`` among visible overlays (locked lines allowed)."""
        tol_img = self.transform.viewport_distance_to_image(10.0)
        for obj in reversed(self._geometry_overlays):
            if not obj.visible:
                continue
            if isinstance(obj, LineGeometry):
                if point_to_segment_distance(img_pt, obj.start, obj.end) <= tol_img:
                    return obj, None
        other_hit: GeometryObject | None = None
        if self._geometry_manager_ref is not None:
            hit = self._geometry_manager_ref.hit_test(img_pt, tol_img, include_locked=True)
            if hit is not None and not isinstance(hit, LineGeometry):
                other_hit = hit
        return None, other_hit

    def _resolve_anchor_pick_point(self, img_pt: Point2D) -> DraftingPointResolution:
        """Resolve cursor position during temporary Pick Anchor mode (OSNAP > OST > Raw; no Ortho)."""
        res = ConstraintPipeline.resolve_point(
            img_pt,
            reference_point=None,
            geometries=self._geometry_overlays,
            transform=self.transform,
            osnap_settings=self._osnap_settings,
            ortho_settings=self._ortho_settings,
            tracking_references=self._tracking_manager.references,
            tracking_settings=self._tracking_settings,
            allow_ortho=False,
        )
        self._active_draft_resolution = res
        self._active_snap_result = res.snap_result if res.snapped else None
        self._active_tracking_result = (
            res.tracking_result
            if (res.tracked or (res.tracking_result is not None and res.tracking_result.suspended_by_osnap))
            else None
        )
        self._active_ortho_result = None
        return res

    def _on_ost_dwell_timeout(self) -> None:
        if (
            not (
                self._anchor_pick_active
                or self._is_geometry_creation_tool()
                or self._is_measurement_snap_tool()
            )
            or not self._tracking_settings.enabled
            or self._ost_hover_cursor_img is None
        ):
            return
        self._tracking_manager.invalidate_stale(
            self._geometry_overlays,
            active_image_id=self._active_tracking_image_id or None,
        )
        pending = self._tracking_manager._hover_pending
        if pending is None:
            return
        now_ms = max(
            time.monotonic() * 1000.0,
            float(pending[3]) + float(self._tracking_settings.dwell_ms),
        )
        acquired = self._tracking_manager.update_hover(
            self._geometry_overlays,
            self._ost_hover_cursor_img,
            self.transform,
            self._tracking_settings,
            image_id=self._active_tracking_image_id,
            now_ms=now_ms,
        )
        if acquired is not None:
            if self._anchor_pick_active:
                self._resolve_anchor_pick_point(self._ost_hover_cursor_img)
            elif self._is_measurement_snap_tool():
                self._resolve_measurement_constraints(self._ost_hover_cursor_img)
            else:
                self._resolve_drafting_point(self._ost_hover_cursor_img)
            self.update()

    def _is_geometry_creation_tool(self) -> bool:
        return self._geometry_tool in (
            GeometryToolMode.POINT,
            GeometryToolMode.LINE,
            GeometryToolMode.CIRCLE,
            GeometryToolMode.RECTANGLE,
        )

    def _is_measurement_snap_tool(self) -> bool:
        """Return True when the active tool is eligible for geometry reference snapping."""
        return (
            self._geometry_tool == GeometryToolMode.NONE
            and self._active_tool in SNAP_ENABLED_MEASUREMENT_TOOLS
        )

    def _measurement_reference_point_and_index(self) -> tuple[Point2D | None, int | None]:
        """Return (construction_reference_point, draft_point_index) for the next acquired point."""
        if not self._draft_points:
            return None, None
        if self._active_tool in THREE_POINT_TOOLS or self._active_tool in MULTI_POINT_TOOLS:
            ref_idx = len(self._draft_points) - 1
            return self._draft_points[ref_idx], ref_idx
        return self._draft_points[0], 0

    def _resolve_measurement_constraints(
        self, img_pt: Point2D
    ) -> tuple[DraftingPointResolution, AcquiredGeometryReference | None]:
        """Resolve discrete OSNAP > OST > Ortho > Raw via ConstraintPipeline for Distance."""
        if not self._is_measurement_snap_tool():
            self._active_snap_result = None
            self._active_ortho_result = None
            self._active_tracking_result = None
            return (
                DraftingPointResolution(
                    original_position=img_pt,
                    resolved_position=img_pt,
                    snap_result=SnapResult.none(img_pt),
                    ortho_result=OrthoResult.inactive(img_pt),
                    tracking_result=None,
                ),
                None,
            )

        ref_pt, ref_idx = self._measurement_reference_point_and_index()
        is_bbox_tool = self._active_tool in (
            MeasurementToolType.RECTANGLE,
            MeasurementToolType.ELLIPSE,
        )
        eligible_modes_set = frozenset(
            m
            for m in _DISTANCE_ALL_SNAP_MODES
            if (ref_pt is not None or m not in _DISTANCE_REFERENCE_DEPENDENT_SNAP_MODES)
            and not (is_bbox_tool and m == SnapMode.TANGENT)
        )
        allowed_modes = {
            mode: (
                mode in eligible_modes_set
                and self._osnap_settings.is_mode_enabled(mode)
            )
            for mode in SnapMode
        }
        distance_osnap_enabled = bool(
            self._osnap_settings.enabled and any(allowed_modes.values())
        )
        priority_order = tuple(
            m for m in self._osnap_settings.priority_order if m in eligible_modes_set
        ) or tuple(m for m in _DISTANCE_ALL_SNAP_MODES if m in eligible_modes_set)
        distance_snap_settings = SnapSettings(
            enabled=distance_osnap_enabled,
            enabled_modes=allowed_modes,
            tolerance_px=self._osnap_settings.tolerance_px,
            priority_order=priority_order,
            exclude_locked=self._osnap_settings.exclude_locked,
        )

        ctrl = self._geometry_controller_ref
        eligible_geoms: list[GeometryObject] = []
        active_img_id: str | None = None
        if ctrl is not None:
            active_img_id = getattr(ctrl, "active_image_id", None)
            if isinstance(active_img_id, str) and active_img_id.strip():
                if self._measurement_ref_context is None:
                    if not self._draft_points:
                        try:
                            self._measurement_ref_context = ctrl.begin_reference_acquisition()  # type: ignore[attr-defined]
                        except Exception:
                            self._measurement_ref_context = None
                if self._measurement_ref_context is not None and self._measurement_ref_context.is_valid:
                    eligible_geoms = list(
                        self._measurement_ref_context.list_eligible_geometries(
                            exclude_locked=distance_snap_settings.exclude_locked,
                        )
                    )
        else:
            active_img_id = self._active_tracking_image_id or "VIEWPORT-ACTIVE-IMAGE"
            eligible_geoms = [
                g
                for g in self._geometry_overlays
                if g.visible and not (distance_snap_settings.exclude_locked and g.locked)
            ]

        forced_axis: OrthoAxis | None = None
        if ref_pt is not None:
            if self._active_tool == MeasurementToolType.HORIZONTAL_DISTANCE:
                forced_axis = OrthoAxis.HORIZONTAL
            elif self._active_tool == MeasurementToolType.VERTICAL_DISTANCE:
                forced_axis = OrthoAxis.VERTICAL
        allow_ortho = (ref_pt is not None) and (not is_bbox_tool)

        res = ConstraintPipeline.resolve_point(
            img_pt,
            reference_point=ref_pt,
            geometries=eligible_geoms,
            transform=self.transform,
            osnap_settings=distance_snap_settings,
            ortho_settings=self._ortho_settings,
            tracking_references=self._tracking_manager.references,
            tracking_settings=self._tracking_settings,
            allow_ortho=allow_ortho,
            forced_ortho_axis=forced_axis,
        )

        self._active_snap_result = res.snap_result if res.snapped else None
        self._active_tracking_result = (
            res.tracking_result
            if (res.tracked or (res.tracking_result is not None and res.tracking_result.suspended_by_osnap))
            else None
        )
        self._active_ortho_result = (
            res.ortho_result
            if (res.ortho_applied or res.ortho_result.suspended_by_osnap)
            else None
        )

        acq_ref: AcquiredGeometryReference | None = None
        if (
            res.winning_constraint == WinningConstraint.OSNAP
            and res.snap_result.snapped
            and res.snap_result.snap_mode in eligible_modes_set
            and res.snap_result.geometry_id
            and active_img_id
        ):
            src_geom = next(
                (g for g in eligible_geoms if g.geometry_id == res.snap_result.geometry_id),
                None,
            )
            if src_geom is not None:
                cand = SnapCandidate(
                    position=res.snap_result.resolved_position,
                    snap_mode=res.snap_result.snap_mode,
                    geometry_id=res.snap_result.geometry_id,
                    distance_px=euclidean_distance(img_pt, res.snap_result.resolved_position),
                    source_geometry_type=src_geom.geometry_type,
                    metadata=res.snap_result.metadata,
                )
                extra_prov: dict[str, object] = {
                    "raw_cursor_point": {"x": float(img_pt.x), "y": float(img_pt.y)},
                    "distance_viewport_px": float(res.snap_result.distance_viewport_px),
                    "measurement_tool": self._active_tool.value,
                }
                if res.snap_result.snap_mode in _DISTANCE_REFERENCE_DEPENDENT_SNAP_MODES and ref_pt is not None:
                    extra_prov["construction_reference_point"] = {
                        "x": float(ref_pt.x),
                        "y": float(ref_pt.y),
                    }
                    if (
                        ref_idx is not None
                        and ref_idx < len(self._measurement_draft_provenance)
                        and self._measurement_draft_provenance[ref_idx].source_geometry_id is not None
                    ):
                        extra_prov["construction_reference_geometry_id"] = (
                            self._measurement_draft_provenance[ref_idx].source_geometry_id
                        )
                try:
                    if ctrl is not None and self._measurement_ref_context is not None and self._measurement_ref_context.is_valid:
                        acq_ref = self._measurement_ref_context.acquire_reference(
                            cand,
                            provenance=extra_prov,
                        )
                    elif ctrl is None:
                        acq_ref = acquire_geometry_reference(
                            cand,
                            eligible_geoms,
                            active_image_id=active_img_id,
                            provenance=extra_prov,
                        )
                except Exception:
                    acq_ref = None
                    self._active_snap_result = None

        return res, acq_ref

    def _resolve_measurement_circle_center_snap(
        self, img_pt: Point2D
    ) -> tuple[SnapResult, AcquiredGeometryReference | None]:
        """Resolve Circle CENTER OSNAP candidates for Distance measurements without mutating geometry."""
        res, acq_ref = self._resolve_measurement_constraints(img_pt)
        if acq_ref is not None and res.snap_result.snapped:
            return res.snap_result, acq_ref
        return SnapResult.none(img_pt), None

    def _validate_pending_measurement_draft_references(self) -> bool:
        """Verify all uncommitted geometry references in the current draft are still valid."""
        if not self._measurement_draft_provenance:
            return True
        has_geom_ref = any(
            p.acquisition_method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE
            for p in self._measurement_draft_provenance
        )
        if not has_geom_ref:
            return True

        ctrl = self._geometry_controller_ref
        if ctrl is not None:
            if self._measurement_ref_context is None or not self._measurement_ref_context.is_valid:
                return False
            active_img_id = getattr(ctrl, "active_image_id", None)
            live_geoms = self._measurement_ref_context.list_eligible_geometries()
        else:
            active_img_id = self._active_tracking_image_id or "VIEWPORT-ACTIVE-IMAGE"
            live_geoms = self._geometry_overlays

        for prov in self._measurement_draft_provenance:
            if prov.acquisition_method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE:
                if prov.geometry_reference is None:
                    return False
                if not validate_uncommitted_reference(
                    prov.geometry_reference,
                    live_geoms,
                    active_image_id=active_img_id,
                ):
                    return False
        return True

    def _resolve_drafting_point(self, img_pt: Point2D) -> DraftingPointResolution:
        ref_pt = self._geometry_draft_points[0] if self._geometry_draft_points else None
        allow_ortho = (
            self._geometry_tool in (GeometryToolMode.LINE, GeometryToolMode.CIRCLE)
            and ref_pt is not None
        )
        if not self._is_geometry_creation_tool():
            self._active_snap_result = None
            self._active_ortho_result = None
            self._active_tracking_result = None
            self._active_draft_resolution = None
            return DraftingPointResolution(
                original_position=img_pt,
                resolved_position=img_pt,
                snap_result=SnapResult.none(img_pt),
                ortho_result=OrthoResult.inactive(img_pt),
                tracking_result=None,
            )
        res = ConstraintPipeline.resolve_point(
            img_pt,
            reference_point=ref_pt,
            geometries=self._geometry_overlays,
            transform=self.transform,
            osnap_settings=self._osnap_settings,
            ortho_settings=self._ortho_settings,
            tracking_references=self._tracking_manager.references,
            tracking_settings=self._tracking_settings,
            allow_ortho=allow_ortho,
        )
        self._active_draft_resolution = res
        self._active_snap_result = res.snap_result if res.snapped else None
        self._active_tracking_result = (
            res.tracking_result
            if (res.tracked or (res.tracking_result is not None and res.tracking_result.suspended_by_osnap))
            else None
        )
        self._active_ortho_result = (
            res.ortho_result
            if (res.ortho_applied or res.ortho_result.suspended_by_osnap)
            else None
        )
        return res

    def _resolve_geometry_resize_point(self, img_pt: Point2D) -> DraftingPointResolution:
        """Resolve a dragged geometry resize handle through ConstraintPipeline (OSNAP > OST > Ortho > Raw)."""
        if self._geometry_dragging_vertex is None:
            return DraftingPointResolution(
                original_position=img_pt,
                resolved_position=img_pt,
                snap_result=SnapResult.none(img_pt),
                ortho_result=OrthoResult.inactive(img_pt),
                tracking_result=None,
            )
        gid, h_idx, orig = self._geometry_dragging_vertex
        ref_pt: Point2D | None = None
        allow_ortho = False
        if isinstance(orig, LineGeometry):
            ref_pt = orig.end if h_idx == 0 else orig.start
            allow_ortho = True
        elif isinstance(orig, CircleGeometry) and h_idx == 1:
            ref_pt = orig.center
            allow_ortho = True
        res = ConstraintPipeline.resolve_point(
            img_pt,
            reference_point=ref_pt,
            geometries=self._geometry_overlays,
            transform=self.transform,
            osnap_settings=self._osnap_settings,
            ortho_settings=self._ortho_settings,
            tracking_references=self._tracking_manager.references,
            tracking_settings=self._tracking_settings,
            allow_ortho=allow_ortho,
            excluded_geometry_ids=(gid,),
        )
        self._active_snap_result = res.snap_result if res.snapped else None
        self._active_tracking_result = (
            res.tracking_result
            if (res.tracked or (res.tracking_result is not None and res.tracking_result.suspended_by_osnap))
            else None
        )
        self._active_ortho_result = (
            res.ortho_result
            if (res.ortho_applied or res.ortho_result.suspended_by_osnap)
            else None
        )
        return res

    def _resolve_osnap_point(self, img_pt: Point2D) -> tuple[Point2D, bool]:
        res = self._resolve_drafting_point(img_pt)
        return res.resolved_position, res.is_constrained

    def cancel_active_draft(self) -> None:
        """Cancel any in-progress multi-point measurement draft and temporary drafting constraints."""
        self._draft_points.clear()
        self._measurement_draft_provenance.clear()
        self._last_measurement_commit_provenance = ()
        self._pending_measurement_constraint_resolution = None
        self._measurement_ref_context = None
        self._active_snap_result = None
        self._active_ortho_result = None
        self._active_draft_resolution = None
        self._last_construction_hud_state = None
        self._ost_dwell_timer.stop()
        self._ost_hover_cursor_img = None
        self._tracking_manager.clear()
        self._active_tracking_result = None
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

    @property
    def numeric_geometry_preview(self) -> GeometryObject | None:
        """Return a defensive copy of the active transient numeric preview, if any."""
        if self._numeric_geometry_preview is not None:
            return copy.deepcopy(self._numeric_geometry_preview)
        if (
            self._geometry_preview_override is not None
            and self._geometry_dragging_vertex is None
            and self._geometry_dragging_body is None
        ):
            return copy.deepcopy(self._geometry_preview_override)
        return None

    def set_numeric_geometry_preview(self, geometry: GeometryObject | None) -> None:
        """Display a transient numeric construction or refinement preview without mutating state."""
        if geometry is None:
            self.clear_numeric_geometry_preview()
            return
        # Clear any conflicting interactive draft or drag state
        self._geometry_draft_points.clear()
        self._draft_point_resolutions.clear()
        self._geometry_dragging_vertex = None
        self._geometry_dragging_body = None

        preview_copy = copy.deepcopy(geometry)
        is_existing = any(g.geometry_id == preview_copy.geometry_id for g in self._geometry_overlays)
        if is_existing:
            self._geometry_preview_override = preview_copy
            self._numeric_geometry_preview = None
        else:
            self._numeric_geometry_preview = preview_copy
            self._geometry_preview_override = None
        self.update()

    def clear_numeric_geometry_preview(self) -> None:
        """Clear any transient numeric construction or refinement preview."""
        self._numeric_geometry_preview = None
        if self._geometry_dragging_vertex is None and self._geometry_dragging_body is None:
            self._geometry_preview_override = None
        self.update()

    def clear_refinement_preview(self) -> None:
        """Clear non-dragging refinement preview override without disturbing new-construction preview."""
        if (
            self._geometry_preview_override is not None
            and self._geometry_dragging_vertex is None
            and self._geometry_dragging_body is None
        ):
            self._geometry_preview_override = None
            self.update()

    @property
    def appearance_preview_override(self) -> tuple[str, Any, str | None] | None:
        """Return active transient appearance preview tuple ``(gid, appearance, color)`` or None."""
        return self._appearance_preview_override

    def set_appearance_preview(
        self,
        geometry_id: str,
        *,
        appearance: Any = None,
        color: str | None = None,
    ) -> None:
        """Display a non-mutating appearance preview isolated from numeric/drag previews."""
        self._appearance_preview_override = (
            str(geometry_id),
            copy.deepcopy(appearance) if appearance is not None else None,
            str(color) if color is not None else None,
        )
        self.update()

    def clear_appearance_preview(self) -> None:
        """Clear any active transient appearance preview."""
        if self._appearance_preview_override is not None:
            self._appearance_preview_override = None
            self.update()

    def set_geometry_overlays(
        self,
        geometries: list[GeometryObject] | tuple[GeometryObject, ...],
        selected_ids: list[str] | set[str] | tuple[str, ...] = (),
        dimensions: list[GeometryDimension] | tuple[GeometryDimension, ...] = (),
    ) -> None:
        """Update read-only geometry overlay state to render over the source image."""
        self._geometry_overlays = list(geometries)
        self._geometry_selected_ids = set(selected_ids)
        self._geometry_dimensions = list(dimensions)
        overlay_ids = {g.geometry_id for g in self._geometry_overlays}
        if (
            self._geometry_preview_override is not None
            and self._geometry_dragging_vertex is None
            and self._geometry_dragging_body is None
            and self._geometry_preview_override.geometry_id not in overlay_ids
        ):
            self._geometry_preview_override = None
        if (
            self._numeric_geometry_preview is not None
            and self._numeric_geometry_preview.geometry_id in overlay_ids
        ):
            # Newly committed geometry is now in _geometry_overlays -> clear transient preview
            self._numeric_geometry_preview = None
        if (
            self._appearance_preview_override is not None
            and self._appearance_preview_override[0] not in overlay_ids
        ):
            self._appearance_preview_override = None
        self._tracking_manager.invalidate_stale(
            self._geometry_overlays,
            active_image_id=self._active_tracking_image_id or None,
        )
        self.update()

    def set_dimension_annotations(
        self,
        annotations: list[PreparedDimensionAnnotation] | tuple[PreparedDimensionAnnotation, ...],
        *,
        selected_annotation_id: str | None = None,
    ) -> None:
        """Update prepared dimension annotation overlays and trigger repaint."""
        self._dimension_annotations = list(annotations)
        self._selected_annotation_id = selected_annotation_id
        suppressed: set[tuple[str, GeometryDimensionType]] = set()
        for item in self._dimension_annotations:
            if item.annotation_visible and item.definition_visible:
                ids = item.dimension.source_geometry_ids
                if len(ids) == 1:
                    suppressed.add((ids[0], item.dimension.dimension_type))
        self._suppressed_intrinsic_keys = suppressed
        self.update()

    def set_image(self, image_bgr: npt.NDArray[np.uint8], fit: bool = True) -> None:
        """Set a static BGR or grayscale NumPy image into the viewport."""
        if self._anchor_pick_active:
            self.cancel_anchor_pick(emit_signal=True)
        if self._reference_line_pick_active:
            self.cancel_reference_line_pick(emit_signal=True)
        self._selected_reference_line_id = None
        self._is_live_stream = False
        self._numeric_geometry_preview = None
        self._geometry_preview_override = None
        self._appearance_preview_override = None
        self._active_draft_resolution = None
        self._last_construction_hud_state = None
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
        if self._anchor_pick_active:
            self.cancel_anchor_pick(emit_signal=True)
        if self._reference_line_pick_active:
            self.cancel_reference_line_pick(emit_signal=True)
        self._selected_reference_line_id = None
        self._image_bgr = None
        self._qimage = None
        self._draft_points.clear()
        self._numeric_geometry_preview = None
        self._geometry_preview_override = None
        self._appearance_preview_override = None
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
        if self.has_pending_edge_snap:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                self.accept_pending_snap_requested.emit()
                event.accept()
                return
            if event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Escape):
                self.reject_pending_snap_requested.emit()
                event.accept()
                return
        if event.key() == Qt.Key.Key_Escape:
            if self._anchor_pick_active:
                self.cancel_anchor_pick(emit_signal=True)
                event.accept()
                return
            if self._reference_line_pick_active:
                self.cancel_reference_line_pick(emit_signal=True)
                event.accept()
                return
            if (
                self._annotation_dragging is not None
                or self._geometry_draft_points
                or self._geometry_dragging_vertex is not None
                or self._geometry_dragging_body is not None
                or self._numeric_geometry_preview is not None
                or self._geometry_preview_override is not None
                or self._appearance_preview_override is not None
                or self._tracking_manager.references
                or self._ost_dwell_timer.isActive()
            ):
                self.cancel_geometry_interaction()
                if self._draft_points:
                    self.cancel_active_draft()
                self._restore_tool_cursor()
                event.accept()
                return
            if self._geometry_tool == GeometryToolMode.SELECT and self._selected_annotation_id is not None:
                self.annotation_selected.emit(None)
                event.accept()
                return
            if self._geometry_tool == GeometryToolMode.SELECT and self._geometry_selected_ids:
                self.geometry_selected.emit(None, False)
                event.accept()
                return
            self.cancel_active_draft()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._finish_multi_point_draft()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self._geometry_tool != GeometryToolMode.NONE and self._geometry_selected_ids:
                self.geometry_delete_selected_requested.emit()
                event.accept()
                return
            self.delete_selected_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def _active_measurement_image_id(self) -> str | None:
        ctrl = self._geometry_controller_ref
        if ctrl is not None:
            active_id = getattr(ctrl, "active_image_id", None)
            if isinstance(active_id, str) and active_id.strip():
                return active_id
        if self._active_tracking_image_id:
            return self._active_tracking_image_id
        return None

    def _finalize_measurement_commit_state(self) -> None:
        """Snapshot draft provenance and reset transient constraint/tracking state on commit."""
        self._last_measurement_commit_provenance = tuple(self._measurement_draft_provenance)
        self._draft_points.clear()
        self._measurement_draft_provenance.clear()
        self._pending_measurement_constraint_resolution = None
        self._measurement_ref_context = None
        self._active_snap_result = None
        self._active_ortho_result = None
        self._active_draft_resolution = None
        self._last_construction_hud_state = None
        self._ost_dwell_timer.stop()
        self._ost_hover_cursor_img = None
        self._tracking_manager.clear()
        self._active_tracking_result = None

    def commit_resolved_point(self, img_pt: Point2D) -> bool:
        """Append a resolved (raw, edge-snapped, or constraint-resolved) point into the active tool's draft."""
        if self._is_measurement_snap_tool():
            if self._draft_points and not self._validate_pending_measurement_draft_references():
                self.cancel_active_draft()
                return False
            pt_idx = len(self._draft_points)
            src_img_id = self._active_measurement_image_id()
            pending_con = self._pending_measurement_constraint_resolution
            self._pending_measurement_constraint_resolution = None

            if pending_con is not None and len(self._measurement_draft_provenance) <= pt_idx:
                con_res, raw_cursor_pt = pending_con
                winner = con_res.winning_constraint
                edge_res = self._edge_snap_preview_result
                edge_refined = bool(
                    edge_res is not None
                    and edge_res.is_success
                    and edge_res.refined_point == img_pt
                    and img_pt != con_res.resolved_position
                )
                if winner in (WinningConstraint.OST_GUIDE, WinningConstraint.OST_INTERSECTION) and con_res.tracking_result is not None:
                    if winner == WinningConstraint.OST_GUIDE and edge_refined:
                        if con_res.tracking_result.axis == TrackingAxis.HORIZONTAL:
                            img_pt = Point2D(img_pt.x, con_res.resolved_position.y)
                        else:
                            img_pt = Point2D(con_res.resolved_position.x, img_pt.y)
                    trk_ref_ids = con_res.tracking_result.reference_ids
                    trk_geom_ids = tuple(
                        ref.geometry_id
                        for ref in self._tracking_manager.references
                        if ref.reference_id in trk_ref_ids
                    )
                    trk_refs_meta = [
                        {
                            "reference_id": ref.reference_id,
                            "geometry_id": ref.geometry_id,
                            "image_id": ref.image_id,
                            "snap_mode": ref.snap_mode.value,
                            "position": {"x": float(ref.position.x), "y": float(ref.position.y)},
                        }
                        for ref in self._tracking_manager.references
                        if ref.reference_id in trk_ref_ids
                    ]
                    self._measurement_draft_provenance.append(
                        MeasurementPointProvenance.from_tracking_constraint(
                            point_index=pt_idx,
                            raw_cursor_point=raw_cursor_pt,
                            acquired_point=img_pt,
                            winning_constraint=winner.value,
                            tracking_reference_ids=trk_ref_ids,
                            reference_geometry_ids=trk_geom_ids,
                            source_image_id=src_img_id,
                            metadata={
                                "axis": con_res.tracking_result.axis.value if con_res.tracking_result.axis else None,
                                "tracking_references": trk_refs_meta,
                                "edge_snap_refined": edge_refined,
                            },
                        )
                    )
                elif winner == WinningConstraint.ORTHO:
                    if edge_refined:
                        if con_res.ortho_result.axis == OrthoAxis.HORIZONTAL:
                            img_pt = Point2D(img_pt.x, con_res.resolved_position.y)
                        else:
                            img_pt = Point2D(con_res.resolved_position.x, img_pt.y)
                    ref_pt = con_res.ortho_result.reference_point
                    self._measurement_draft_provenance.append(
                        MeasurementPointProvenance.from_ortho_constraint(
                            point_index=pt_idx,
                            raw_cursor_point=raw_cursor_pt,
                            acquired_point=img_pt,
                            source_image_id=src_img_id,
                            metadata={
                                "axis": con_res.ortho_result.axis.value if con_res.ortho_result.axis else None,
                                "reference_point": (
                                    {"x": float(ref_pt.x), "y": float(ref_pt.y)}
                                    if ref_pt is not None
                                    else None
                                ),
                                "edge_snap_refined": edge_refined,
                            },
                        )
                    )

            if len(self._measurement_draft_provenance) <= pt_idx:
                edge_res = self._edge_snap_preview_result
                if (
                    edge_res is not None
                    and edge_res.is_success
                    and edge_res.refined_point == img_pt
                ):
                    self._measurement_draft_provenance.append(
                        MeasurementPointProvenance.from_edge_snap(
                            point_index=pt_idx,
                            raw_cursor_point=edge_res.original_point,
                            acquired_point=img_pt,
                            source_image_id=src_img_id,
                            metadata={"confidence": float(edge_res.confidence)},
                        )
                    )
                else:
                    self._measurement_draft_provenance.append(
                        MeasurementPointProvenance.from_raw(
                            point_index=pt_idx,
                            raw_cursor_point=img_pt,
                            acquired_point=img_pt,
                            source_image_id=src_img_id,
                        )
                    )

        if self._active_tool == MeasurementToolType.POINT:
            self._finalize_measurement_commit_state()
            self.measurement_points_completed.emit(self._active_tool, [img_pt])
            self.update()
            return True

        if self._active_tool in TWO_POINT_TOOLS:
            if not self._draft_points:
                self._draft_points = [img_pt]
            else:
                p0 = self._draft_points[0]
                if self._active_tool in (MeasurementToolType.RECTANGLE, MeasurementToolType.ELLIPSE):
                    if abs(img_pt.x - p0.x) <= 1e-9 or abs(img_pt.y - p0.y) <= 1e-9:
                        self.cancel_active_draft()
                        return False
                elif self._active_tool in (
                    MeasurementToolType.CIRCLE_CENTER,
                    MeasurementToolType.RADIUS,
                    MeasurementToolType.DIAMETER,
                    MeasurementToolType.CALIBRATE,
                ):
                    if euclidean_distance(p0, img_pt) <= 1e-9:
                        self.cancel_active_draft()
                        return False
                pts = [p0, img_pt]
                self._finalize_measurement_commit_state()
                self.measurement_points_completed.emit(self._active_tool, pts)
            self.update()
            return True

        if self._active_tool in THREE_POINT_TOOLS:
            self._draft_points.append(img_pt)
            if len(self._draft_points) == 3:
                pts = list(self._draft_points)
                if self._active_tool == MeasurementToolType.ANGLE:
                    if euclidean_distance(pts[0], pts[1]) <= 1e-9 or euclidean_distance(pts[1], pts[2]) <= 1e-9:
                        self.cancel_active_draft()
                        return False
                elif self._active_tool == MeasurementToolType.PARALLEL_LINE:
                    if euclidean_distance(pts[0], pts[1]) <= 1e-9:
                        self.cancel_active_draft()
                        return False
                elif self._active_tool == MeasurementToolType.CIRCLE_THREE_POINT:
                    try:
                        c_pt, c_rad = circle_from_three_points(pts[0], pts[1], pts[2])
                    except ValueError:
                        self.cancel_active_draft()
                        return False
                    if not (
                        math.isfinite(c_pt.x)
                        and math.isfinite(c_pt.y)
                        and math.isfinite(c_rad)
                        and c_rad > 0.0
                    ):
                        self.cancel_active_draft()
                        return False
                elif self._active_tool == MeasurementToolType.ARC:
                    try:
                        am = arc_metrics_from_three_points(pts[0], pts[1], pts[2])
                    except ValueError:
                        self.cancel_active_draft()
                        return False
                    if not (
                        math.isfinite(am.center.x)
                        and math.isfinite(am.center.y)
                        and math.isfinite(am.radius)
                        and am.radius > 0.0
                        and math.isfinite(am.arc_length)
                        and math.isfinite(am.central_angle_deg)
                    ):
                        self.cancel_active_draft()
                        return False
                self._finalize_measurement_commit_state()
                self.measurement_points_completed.emit(self._active_tool, pts)
            self.update()
            return True

        if self._active_tool in MULTI_POINT_TOOLS:
            self._draft_points.append(img_pt)
            self.update()
            return True

        return False

    def _acquire_constrained_measurement_point(self, img_pt: Point2D) -> bool:
        """Resolve CAD constraints and edge snapping, then commit or stage `img_pt`."""
        if self._is_measurement_snap_tool():
            if self._draft_points and not self._validate_pending_measurement_draft_references():
                self.cancel_active_draft()
                return True
            con_res, acq_ref = self._resolve_measurement_constraints(img_pt)
            if con_res.winning_constraint == WinningConstraint.OSNAP and acq_ref is not None:
                self._measurement_draft_provenance.append(
                    MeasurementPointProvenance.from_geometry_reference(
                        point_index=len(self._draft_points),
                        raw_cursor_point=img_pt,
                        reference=acq_ref,
                    )
                )
                if self.commit_resolved_point(acq_ref.acquired_point):
                    return True
            if con_res.winning_constraint == WinningConstraint.OST_INTERSECTION:
                self._pending_measurement_constraint_resolution = (con_res, img_pt)
                if self.commit_resolved_point(con_res.resolved_position):
                    return True
            if con_res.winning_constraint in (WinningConstraint.OST_GUIDE, WinningConstraint.ORTHO):
                self._pending_measurement_constraint_resolution = (con_res, img_pt)
                img_pt = con_res.resolved_position
            else:
                self._pending_measurement_constraint_resolution = None

        # Delegate to Sub-Pixel Edge Snapping interceptor if registered and enabled for this click
        if callable(self._edge_snap_interceptor):
            handled = bool(
                self._edge_snap_interceptor(self._active_tool, img_pt, list(self._draft_points))
            )
            if handled:
                self.update()
                return True

        return self.commit_resolved_point(img_pt)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        pos_f = event.position()
        pos = pos_f.toPoint()
        self._press_viewport_pos = pos
        img_pt = self.transform.viewport_to_image(pos_f.x(), pos_f.y())

        # Temporary Pick Reference Line mode intercepts left-click (select line) and right-click (cancel)
        if self._reference_line_pick_active:
            if event.button() == Qt.MouseButton.RightButton:
                self.cancel_reference_line_pick(emit_signal=True)
                event.accept()
                return
            if event.button() == Qt.MouseButton.LeftButton:
                if not (math.isfinite(img_pt.x) and math.isfinite(img_pt.y)) or self._image_bgr is None:
                    self.cancel_reference_line_pick(emit_signal=True)
                    event.accept()
                    return
                hit_line, hit_other = self._hit_test_visible_reference_line(img_pt)
                if hit_line is not None:
                    self.cancel_reference_line_pick(emit_signal=False)
                    self.reference_line_picked.emit(hit_line.geometry_id)
                elif hit_other is not None:
                    self.reference_line_pick_rejected.emit(
                        f"'{hit_other.geometry_type.value.capitalize()}' cannot be used as a reference line — select a visible Line."
                    )
                else:
                    self.reference_line_pick_rejected.emit(
                        "No visible Line found at clicked location — click an existing Line or press Esc to cancel."
                    )
                event.accept()
                return

        # Temporary Pick Anchor mode intercepts left-click (acquire) and right-click (cancel)
        if self._anchor_pick_active:
            if event.button() == Qt.MouseButton.RightButton:
                self.cancel_anchor_pick(emit_signal=True)
                event.accept()
                return
            if event.button() == Qt.MouseButton.LeftButton:
                if not (math.isfinite(img_pt.x) and math.isfinite(img_pt.y)) or self._image_bgr is None:
                    self.cancel_anchor_pick(emit_signal=True)
                    event.accept()
                    return
                res = self._resolve_anchor_pick_point(img_pt)
                self.cancel_anchor_pick(emit_signal=False)
                self.anchor_picked.emit(res)
                event.accept()
                return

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

        # Right-click finishes multi-point polyline/polygon draft if active (even with active OST state),
        # unless an annotation or geometry overlay interaction/drag is currently in progress.
        if (
            event.button() == Qt.MouseButton.RightButton
            and self._draft_points
            and self._active_tool in MULTI_POINT_TOOLS
            and self._annotation_dragging is None
            and not self._geometry_draft_points
            and self._geometry_dragging_vertex is None
            and self._geometry_dragging_body is None
        ):
            self._finish_multi_point_draft()
            event.accept()
            return

        # Right-click cancels active geometry or annotation interaction or active non-multipoint draft
        if event.button() == Qt.MouseButton.RightButton and (
            self._annotation_dragging is not None
            or self._geometry_draft_points
            or self._geometry_dragging_vertex is not None
            or self._geometry_dragging_body is not None
            or self._tracking_manager.references
            or self._ost_dwell_timer.isActive()
        ):
            self.cancel_geometry_interaction()
            if self._draft_points:
                self.cancel_active_draft()
            self._restore_tool_cursor()
            event.accept()
            return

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

        # Dedicated Geometry Overlay interaction mode (independent of MeasurementToolType)
        if self._geometry_tool != GeometryToolMode.NONE:
            is_multi = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            self._handle_geometry_mouse_press(img_pt, is_multi=is_multi)
            event.accept()
            return

        # SELECT mode: hit-test vertices first, then measurement bodies
        if self._active_tool == MeasurementToolType.SELECT:
            self._handle_select_mouse_press(img_pt)
            event.accept()
            return

        if self._active_tool == MeasurementToolType.FREEHAND_AREA:
            self._draft_points = [img_pt]
            self._is_freehand_drawing = True
            self.update()
            event.accept()
            return

        if self._acquire_constrained_measurement_point(img_pt):
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos_f = event.position()
        current_pos = pos_f.toPoint()
        self._cursor_viewport_pos = current_pos
        self._cursor_viewport_pos_f = pos_f
        img_pt = self.transform.viewport_to_image(pos_f.x(), pos_f.y())

        if self._is_panning:
            delta = current_pos - self._last_mouse_pos
            self._last_mouse_pos = current_pos
            self.transform.pan_by(delta.x(), delta.y())
            self._emit_cursor_coordinates(current_pos)
            self.update()
            return

        if self._reference_line_pick_active:
            hit_line, _ = self._hit_test_visible_reference_line(img_pt)
            new_hover = hit_line.geometry_id if hit_line is not None else None
            if new_hover != self._reference_line_hover_id:
                self._reference_line_hover_id = new_hover
            self._emit_cursor_coordinates(current_pos)
            self.update()
            return

        if self._anchor_pick_active:
            if self._tracking_settings.enabled:
                self._ost_hover_cursor_img = img_pt
                prev_pending = self._tracking_manager._hover_pending
                self._tracking_manager.update_hover(
                    self._geometry_overlays,
                    img_pt,
                    self.transform,
                    self._tracking_settings,
                    image_id=self._active_tracking_image_id,
                )
                new_pending = self._tracking_manager._hover_pending
                if new_pending is None:
                    self._ost_dwell_timer.stop()
                elif prev_pending is None or new_pending[:3] != prev_pending[:3]:
                    self._ost_dwell_timer.start(max(1, int(self._tracking_settings.dwell_ms)))
            self._resolve_anchor_pick_point(img_pt)
            self._emit_cursor_coordinates(current_pos)
            self.update()
            return

        if self._annotation_dragging is not None:
            self._update_annotation_drag_preview(img_pt)
            self._emit_cursor_coordinates(current_pos)
            self.update()
            return

        if self._geometry_dragging_vertex is not None:
            res = self._resolve_geometry_resize_point(img_pt)
            self._update_geometry_vertex_preview(res.resolved_position)
            self._emit_cursor_coordinates(current_pos)
            self.update()
            return

        if self._geometry_dragging_body is not None:
            self._update_geometry_body_preview(img_pt)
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
        if self._is_geometry_creation_tool():
            if self._tracking_settings.enabled:
                self._ost_hover_cursor_img = img_pt
                prev_pending = self._tracking_manager._hover_pending
                self._tracking_manager.update_hover(
                    self._geometry_overlays,
                    img_pt,
                    self.transform,
                    self._tracking_settings,
                    image_id=self._active_tracking_image_id,
                )
                new_pending = self._tracking_manager._hover_pending
                if new_pending is None:
                    self._ost_dwell_timer.stop()
                elif prev_pending is None or new_pending[:3] != prev_pending[:3]:
                    self._ost_dwell_timer.start(max(1, int(self._tracking_settings.dwell_ms)))
            self._resolve_osnap_point(img_pt)
        elif self._is_measurement_snap_tool():
            if self._tracking_settings.enabled:
                self._ost_hover_cursor_img = img_pt
                prev_pending = self._tracking_manager._hover_pending
                self._tracking_manager.update_hover(
                    self._geometry_overlays,
                    img_pt,
                    self.transform,
                    self._tracking_settings,
                    image_id=self._active_tracking_image_id,
                )
                new_pending = self._tracking_manager._hover_pending
                if new_pending is None:
                    self._ost_dwell_timer.stop()
                elif prev_pending is None or new_pending[:3] != prev_pending[:3]:
                    self._ost_dwell_timer.start(max(1, int(self._tracking_settings.dwell_ms)))
            self._resolve_measurement_constraints(img_pt)
        elif (
            self._active_snap_result is not None
            or self._active_ortho_result is not None
            or self._active_tracking_result is not None
        ):
            self._active_snap_result = None
            self._active_ortho_result = None
            self._active_tracking_result = None
        if self._image_bgr is not None and not self._is_freehand_drawing:
            self.cursor_image_hovered.emit(img_pt)
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        pos_f = event.position()
        pos = pos_f.toPoint()
        img_pt = self.transform.viewport_to_image(pos_f.x(), pos_f.y())

        if self._is_panning and event.button() in (
            Qt.MouseButton.MiddleButton,
            Qt.MouseButton.LeftButton,
        ):
            self._is_panning = False
            self.set_active_tool(self._active_tool)
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            if self._annotation_dragging is not None:
                pos_f = event.position()
                img_pt_f = self.transform.viewport_to_image(pos_f.x(), pos_f.y())
                self._commit_annotation_drag(img_pt_f)
                event.accept()
                return

            if self._geometry_dragging_vertex is not None or self._geometry_dragging_body is not None:
                pos_f = event.position()
                img_pt_f = self.transform.viewport_to_image(pos_f.x(), pos_f.y())
                self._commit_geometry_drag(img_pt_f)
                event.accept()
                return

            if (
                self._geometry_tool
                in (GeometryToolMode.LINE, GeometryToolMode.CIRCLE, GeometryToolMode.RECTANGLE)
                and len(self._geometry_draft_points) == 1
                and self._press_viewport_pos is not None
            ):
                drag_dist = math.hypot(
                    pos.x() - self._press_viewport_pos.x(),
                    pos.y() - self._press_viewport_pos.y(),
                )
                if drag_dist > 6.0:
                    pos_f = event.position()
                    img_pt_f = self.transform.viewport_to_image(pos_f.x(), pos_f.y())
                    res_p1 = self._resolve_drafting_point(img_pt_f)
                    res_p0 = (
                        self._draft_point_resolutions[0]
                        if self._draft_point_resolutions
                        else res_p1
                    )
                    self._last_commit_resolutions = (res_p0, res_p1)
                    self._last_commit_used_osnap = bool(
                        res_p0.is_constrained or res_p1.is_constrained
                    )
                    committed = self._commit_two_point_geometry(
                        self._geometry_draft_points[0], res_p1.resolved_position
                    )
                    if committed:
                        self._record_commit_audit(res_p1, start_res=res_p0)
                    self._geometry_draft_points.clear()
                    self._draft_point_resolutions.clear()
                    self._active_snap_result = None
                    self._active_ortho_result = None
                    self._ost_dwell_timer.stop()
                    self._ost_hover_cursor_img = None
                    self._tracking_manager.clear()
                    self._active_tracking_result = None
                    self.update()
                    event.accept()
                    return

            if self._dragging_vertex is not None or self._dragging_measurement_id is not None:
                completed_vertex = self._dragging_vertex
                pos_f = event.position()
                img_pt_f = self.transform.viewport_to_image(pos_f.x(), pos_f.y())
                self._dragging_vertex = None
                self._dragging_measurement_id = None
                self._last_drag_img_pt = None
                self.set_active_tool(self._active_tool)
                if completed_vertex is not None:
                    self.vertex_drag_completed.emit(
                        completed_vertex[0], completed_vertex[1], img_pt_f
                    )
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
                    self._acquire_constrained_measurement_point(img_pt)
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
        pts = list(self._draft_points)
        if not pts:
            return
        if not self._validate_pending_measurement_draft_references():
            self.cancel_active_draft()
            return
        min_pts = 3 if self._active_tool == MeasurementToolType.POLYGON else 2
        if len(pts) < min_pts:
            self.cancel_active_draft()
            return
        if self._active_tool == MeasurementToolType.POLYLINE:
            if polyline_length(pts) <= 1e-9:
                self.cancel_active_draft()
                return
        elif self._active_tool == MeasurementToolType.POLYGON:
            distinct_pts = {(round(p.x, 9), round(p.y, 9)) for p in pts}
            if len(distinct_pts) < 3 or polygon_area_shoelace(pts) <= 1e-9:
                self.cancel_active_draft()
                return
        self._finalize_measurement_commit_state()
        self.measurement_points_completed.emit(self._active_tool, pts)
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

    # ------------------------------------------------------------------
    # Geometry Overlay Interactive Helpers (Phase 5B.2)
    # ------------------------------------------------------------------

    def _handle_geometry_mouse_press(self, img_pt: Point2D, *, is_multi: bool = False) -> None:
        if self._geometry_tool == GeometryToolMode.POINT:
            res = self._resolve_drafting_point(img_pt)
            self._last_commit_resolutions = (res,)
            self._last_commit_used_osnap = res.is_constrained
            self._active_draft_resolution = None
            self._last_construction_hud_state = None
            self.geometry_point_created.emit(res.resolved_position)
            self._record_commit_audit(res)
            self._ost_dwell_timer.stop()
            self._ost_hover_cursor_img = None
            self._tracking_manager.clear()
            self._active_tracking_result = None
            self.update()
            return

        if self._geometry_tool in (
            GeometryToolMode.LINE,
            GeometryToolMode.CIRCLE,
            GeometryToolMode.RECTANGLE,
        ):
            res = self._resolve_drafting_point(img_pt)
            if not self._geometry_draft_points:
                self._geometry_draft_points = [res.resolved_position]
                self._draft_point_resolutions = [res]
                self._last_commit_used_osnap = res.is_constrained
                self.update()
            else:
                p0 = self._geometry_draft_points[0]
                res_p0 = (
                    self._draft_point_resolutions[0]
                    if self._draft_point_resolutions
                    else res
                )
                self._geometry_draft_points.clear()
                self._draft_point_resolutions.clear()
                self._last_commit_resolutions = (res_p0, res)
                self._last_commit_used_osnap = bool(res_p0.is_constrained or res.is_constrained)
                self._active_draft_resolution = None
                self._last_construction_hud_state = None
                committed = self._commit_two_point_geometry(p0, res.resolved_position)
                if committed:
                    self._record_commit_audit(res, start_res=res_p0)
                self._active_snap_result = None
                self._active_ortho_result = None
                self._ost_dwell_timer.stop()
                self._ost_hover_cursor_img = None
                self._tracking_manager.clear()
                self._active_tracking_result = None
                self.update()
            return

        if self._geometry_tool == GeometryToolMode.SELECT:
            if not is_multi and self._dimension_annotations:
                ann_targets = [
                    AnnotationHitTarget(
                        generated=a.generated,
                        definition_visible=a.definition_visible,
                        annotation_visible=a.annotation_visible,
                        label_text=format_dimension_annotation_text(a.dimension, self._decimal_places),
                    )
                    for a in self._dimension_annotations
                ]
                ann_hit = AnnotationHitTester.hit_test(
                    img_pt, ann_targets, zoom=self.transform.zoom, tolerance_px=8.0
                )
                # Preserve vertex handle priority when user clicks directly on a geometry vertex
                vhit_check = (
                    self._geometry_manager_ref.hit_test_vertex(
                        img_pt, self.transform.viewport_distance_to_image(8.0)
                    )
                    if self._geometry_manager_ref is not None
                    else None
                )
                if ann_hit is not None and (
                    ann_hit.hit_kind.value == "text_label" or vhit_check is None
                ):
                    self.annotation_selected.emit(ann_hit.annotation_id)
                    orig_item = next(
                        (
                            a
                            for a in self._dimension_annotations
                            if a.generated.annotation_id == ann_hit.annotation_id
                        ),
                        None,
                    )
                    if orig_item is not None and not orig_item.is_locked:
                        self._annotation_dragging = (
                            ann_hit.annotation_id,
                            ann_hit.hit_kind.value,
                            img_pt,
                            orig_item,
                        )
                        self.setCursor(Qt.CursorShape.SizeAllCursor)
                    elif orig_item is not None and orig_item.is_locked:
                        self.setCursor(Qt.CursorShape.ForbiddenCursor)
                    self.update()
                    return

            if self._geometry_manager_ref is None:
                return
            tol_img = self.transform.viewport_distance_to_image(8.0)

            vhit = self._geometry_manager_ref.hit_test_vertex(img_pt, tol_img)
            if vhit is not None:
                gid, h_idx = vhit
                obj = self._geometry_manager_ref.get_geometry(gid)
                self.geometry_selected.emit(gid, is_multi)
                if not is_multi and not obj.locked:
                    self._numeric_geometry_preview = None
                    self._geometry_dragging_vertex = (gid, h_idx, copy.deepcopy(obj))
                    self._geometry_preview_override = copy.deepcopy(obj)
                    self.setCursor(Qt.CursorShape.CrossCursor)
                self.update()
                return

            body_hit = self._geometry_manager_ref.hit_test(img_pt, tol_img)
            if body_hit is not None:
                self.geometry_selected.emit(body_hit.geometry_id, is_multi)
                if not is_multi and not body_hit.locked:
                    self._numeric_geometry_preview = None
                    self._geometry_dragging_body = (
                        body_hit.geometry_id,
                        img_pt,
                        copy.deepcopy(body_hit),
                    )
                    self._geometry_preview_override = copy.deepcopy(body_hit)
                    self.setCursor(Qt.CursorShape.SizeAllCursor)
                self.update()
                return

            if not is_multi:
                self.geometry_selected.emit(None, False)
                if self._selected_annotation_id is not None:
                    self.annotation_selected.emit(None)
            self.update()

    def _commit_two_point_geometry(self, p0: Point2D, p1: Point2D) -> bool:
        if self._geometry_tool == GeometryToolMode.LINE:
            self.geometry_line_created.emit(p0, p1)
            return True
        if self._geometry_tool == GeometryToolMode.CIRCLE:
            radius = math.hypot(p1.x - p0.x, p1.y - p0.y)
            self.geometry_circle_created.emit(p0, radius)
            self.geometry_circle_points_created.emit(p0, p1)
            return True
        if self._geometry_tool == GeometryToolMode.RECTANGLE:
            left = min(p0.x, p1.x)
            top = min(p0.y, p1.y)
            width = abs(p1.x - p0.x)
            height = abs(p1.y - p0.y)
            if width <= 1e-9 or height <= 1e-9:
                return False
            self.geometry_rectangle_created.emit(Point2D(left, top), width, height)
            return True
        return False

    def _update_geometry_vertex_preview(self, img_pt: Point2D) -> None:
        if self._geometry_dragging_vertex is None:
            return
        gid, h_idx, orig = self._geometry_dragging_vertex
        preview = copy.deepcopy(orig)
        if isinstance(preview, PointGeometry) and h_idx == 0:
            preview.position = img_pt
        elif isinstance(preview, LineGeometry):
            if h_idx == 0:
                preview.start = img_pt
            elif h_idx == 1:
                preview.end = img_pt
        elif isinstance(preview, CircleGeometry):
            if h_idx == 0:
                preview.center = img_pt
            elif h_idx == 1:
                preview.radius = math.hypot(img_pt.x - preview.center.x, img_pt.y - preview.center.y)
        elif isinstance(preview, RectangleGeometry):
            x0, y0 = orig.origin.x, orig.origin.y
            x1, y1 = x0 + orig.width, y0 + orig.height
            if h_idx == 0:
                nx0, ny0, nx1, ny1 = img_pt.x, img_pt.y, x1, y1
            elif h_idx == 1:
                nx0, ny0, nx1, ny1 = x0, img_pt.y, img_pt.x, y1
            elif h_idx == 2:
                nx0, ny0, nx1, ny1 = x0, y0, img_pt.x, img_pt.y
            else:
                nx0, ny0, nx1, ny1 = img_pt.x, y0, x1, img_pt.y
            preview.origin = Point2D(min(nx0, nx1), min(ny0, ny1))
            preview.width = abs(nx1 - nx0)
            preview.height = abs(ny1 - ny0)
        self._geometry_preview_override = preview

    def _update_geometry_body_preview(self, img_pt: Point2D) -> None:
        if self._geometry_dragging_body is None:
            return
        _gid, start_pt, orig = self._geometry_dragging_body
        dx = img_pt.x - start_pt.x
        dy = img_pt.y - start_pt.y
        preview = copy.deepcopy(orig)
        if isinstance(preview, PointGeometry):
            preview.position = Point2D(orig.position.x + dx, orig.position.y + dy)
        elif isinstance(preview, LineGeometry):
            preview.start = Point2D(orig.start.x + dx, orig.start.y + dy)
            preview.end = Point2D(orig.end.x + dx, orig.end.y + dy)
        elif isinstance(preview, CircleGeometry):
            preview.center = Point2D(orig.center.x + dx, orig.center.y + dy)
        elif isinstance(preview, RectangleGeometry):
            preview.origin = Point2D(orig.origin.x + dx, orig.origin.y + dy)
        self._geometry_preview_override = preview

    def _commit_geometry_drag(self, img_pt: Point2D) -> None:
        if self._geometry_dragging_vertex is not None:
            gid, h_idx, _orig = self._geometry_dragging_vertex
            res = self._resolve_geometry_resize_point(img_pt)
            self._last_commit_resolutions = (res,)
            self._last_commit_used_osnap = res.is_constrained
            self._geometry_dragging_vertex = None
            self._geometry_preview_override = None
            self._active_snap_result = None
            self._active_ortho_result = None
            self._ost_dwell_timer.stop()
            self._ost_hover_cursor_img = None
            self._tracking_manager.clear()
            self._active_tracking_result = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.geometry_resize_completed.emit(gid, h_idx, res.resolved_position)
            self.update()
            return

        if self._geometry_dragging_body is not None:
            gid, start_pt, _orig = self._geometry_dragging_body
            dx = img_pt.x - start_pt.x
            dy = img_pt.y - start_pt.y
            self._geometry_dragging_body = None
            self._geometry_preview_override = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            if abs(dx) > 1e-9 or abs(dy) > 1e-9:
                self.geometry_move_completed.emit(gid, dx, dy)
            self.update()

    def leaveEvent(self, event: object) -> None:
        self._cursor_viewport_pos = None
        self._active_draft_resolution = None
        self._last_construction_hud_state = None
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

        # 3. Render confirmed measurement overlays, geometry overlays, dimension annotations, calibration reference line, and detection candidates
        self._draw_measurement_overlays(painter)
        self._draw_geometry_overlays(painter)
        self._draw_dimension_annotations(painter)
        self._draw_calibration_reference_line(painter)
        self._draw_reference_detection_markers(painter)
        self._draw_detection_candidates(painter)

        # 4. Render interactive temporary draft preview geometry and sub-pixel edge snap preview
        self._draw_draft_preview(painter)
        self._draw_edge_snap_preview(painter)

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

    def _draw_geometry_overlays(self, painter: QPainter) -> None:
        geoms = self._geometry_overlays
        if self._geometry_preview_override is not None:
            ovr = self._geometry_preview_override
            geoms = [ovr if g.geometry_id == ovr.geometry_id else g for g in geoms]
        if self._appearance_preview_override is not None:
            app_gid, app_obj, app_color = self._appearance_preview_override
            patched: list[GeometryObject] = []
            for g in geoms:
                if g.geometry_id == app_gid:
                    g_copy = copy.deepcopy(g)
                    if app_obj is not None:
                        g_copy.appearance = copy.deepcopy(app_obj)
                    if app_color is not None:
                        g_copy.color = app_color
                    patched.append(g_copy)
                else:
                    patched.append(g)
            geoms = patched
        if geoms:
            GeometryOverlayRenderer.render(
                painter,
                geometries=geoms,
                selected_ids=self._geometry_selected_ids,
                dimensions=self._geometry_dimensions,
                transform=self.transform,
                decimal_places=self._decimal_places,
                suppressed_intrinsic_keys=self._suppressed_intrinsic_keys,
            )
        if self._numeric_geometry_preview is not None:
            GeometryOverlayRenderer.render_numeric_preview(
                painter,
                self._numeric_geometry_preview,
                self.transform,
            )
        ref_highlight_id = self._reference_line_hover_id or self._selected_reference_line_id
        if ref_highlight_id:
            for g in self._geometry_overlays:
                if g.visible and isinstance(g, LineGeometry) and g.geometry_id == ref_highlight_id:
                    vp0 = self.transform.image_to_viewport(g.start.x, g.start.y)
                    vp1 = self.transform.image_to_viewport(g.end.x, g.end.y)
                    is_hover = ref_highlight_id == self._reference_line_hover_id
                    pen = QPen(
                        QColor("#F59E0B" if is_hover else "#22D3EE"),
                        3.0 if is_hover else 2.2,
                        Qt.PenStyle.DashLine,
                    )
                    painter.save()
                    painter.setPen(pen)
                    painter.drawLine(QPointF(vp0.x, vp0.y), QPointF(vp1.x, vp1.y))
                    painter.restore()
                    break
        if self._geometry_tool != GeometryToolMode.NONE and self._geometry_draft_points:
            if self._active_draft_resolution is not None:
                cursor_img = self._active_draft_resolution.resolved_position
            elif self._active_snap_result is not None and self._active_snap_result.snapped:
                cursor_img = self._active_snap_result.resolved_position
            elif self._active_tracking_result is not None and self._active_tracking_result.active:
                cursor_img = self._active_tracking_result.resolved_position
            elif self._active_ortho_result is not None and self._active_ortho_result.active:
                cursor_img = self._active_ortho_result.constrained_position
            elif self._cursor_viewport_pos_f is not None:
                cursor_img = self.transform.viewport_to_image(
                    self._cursor_viewport_pos_f.x(), self._cursor_viewport_pos_f.y()
                )
            elif self._cursor_viewport_pos is not None:
                cursor_img = self.transform.viewport_to_image(
                    self._cursor_viewport_pos.x(), self._cursor_viewport_pos.y()
                )
            else:
                cursor_img = self._geometry_draft_points[-1]
            GeometryOverlayRenderer.render_preview(
                painter,
                tool_mode=self._geometry_tool,
                draft_points=self._geometry_draft_points,
                cursor_img_pt=cursor_img,
                transform=self.transform,
            )
        show_constraints = (
            self._anchor_pick_active
            or self._is_geometry_creation_tool()
            or self._is_measurement_snap_tool()
            or self._geometry_dragging_vertex is not None
        )
        if show_constraints and self._tracking_settings.enabled:
            TrackingFeedbackRenderer.render(
                painter,
                self._tracking_manager.references,
                self._active_tracking_result,
                self.transform,
            )
        if show_constraints and self._active_ortho_result is not None:
            OrthoFeedbackRenderer.render(
                painter,
                self._active_ortho_result,
                self.transform,
                show_guide_line=self._ortho_settings.show_guide_line,
            )
        if show_constraints and self._active_snap_result is not None:
            SnapFeedbackRenderer.render(painter, self._active_snap_result, self.transform)

        if (
            (self._anchor_pick_active or self._is_geometry_creation_tool())
            and self._active_draft_resolution is not None
            and self._cursor_viewport_pos is not None
        ):
            cal_snap: CalibrationSnapshot | None = None
            target_unit: MeasurementUnit = MeasurementUnit.MICROMETER
            if callable(self._preview_calibration_provider):
                prov_res = self._preview_calibration_provider()
                if isinstance(prov_res, tuple) and len(prov_res) == 3:
                    p_snap, p_unit, p_valid = prov_res
                    if p_valid and isinstance(p_snap, CalibrationSnapshot) and p_snap.is_valid:
                        cal_snap = p_snap
                        if isinstance(p_unit, MeasurementUnit):
                            target_unit = p_unit
            hud_mode = GeometryToolMode.POINT if self._anchor_pick_active else self._geometry_tool
            hud_draft = () if self._anchor_pick_active else self._geometry_draft_points
            hud_state = build_construction_hud_state(
                tool_mode=hud_mode,
                draft_points=hud_draft,
                resolution=self._active_draft_resolution,
                calibration=cal_snap,
                target_unit=target_unit,
                decimal_places=self._decimal_places,
            )
            self._last_construction_hud_state = hud_state
            ConstructionHudRenderer.render(
                painter,
                hud_state,
                self.transform,
                (float(self.width()), float(self.height())),
            )
        else:
            self._last_construction_hud_state = None

    def _draw_dimension_annotations(self, painter: QPainter) -> None:
        if not self._dimension_annotations:
            return
        anns = self._dimension_annotations
        if self._annotation_preview_override is not None:
            ovr = self._annotation_preview_override
            anns = [
                ovr if a.generated.annotation_id == ovr.generated.annotation_id else a
                for a in anns
            ]
        DimensionAnnotationRenderer.render(
            painter,
            anns,
            self.transform,
            decimal_places=self._decimal_places,
        )

    def _update_annotation_drag_preview(self, img_pt: Point2D) -> None:
        if self._annotation_dragging is None or self._geometry_manager_ref is None:
            return
        ann_id, drag_kind, start_pt, orig_item = self._annotation_dragging
        dx = img_pt.x - start_pt.x
        dy = img_pt.y - start_pt.y
        ann = self._geometry_manager_ref.get_annotation(ann_id)
        defn = self._geometry_manager_ref.get_dimension_definition(ann.definition_id)
        if drag_kind == "text_label":
            ann.text_offset_x += dx
            ann.text_offset_y += dy
        else:
            ann.offset_x += dx
            ann.offset_y += dy
        preview_gen = self._preview_ann_generator.generate(
            self._geometry_manager_ref.list_geometries(include_hidden=True),
            defn,
            orig_item.dimension,
            ann,
        )
        self._annotation_preview_override = PreparedDimensionAnnotation(
            generated=preview_gen,
            dimension=orig_item.dimension,
            definition_visible=orig_item.definition_visible,
            annotation_visible=orig_item.annotation_visible,
            color=orig_item.color,
            is_selected=True,
            is_locked=orig_item.is_locked,
        )

    def _commit_annotation_drag(self, img_pt: Point2D) -> None:
        if self._annotation_dragging is None:
            return
        ann_id, drag_kind, start_pt, _orig_item = self._annotation_dragging
        dx = img_pt.x - start_pt.x
        dy = img_pt.y - start_pt.y
        self._annotation_dragging = None
        self._annotation_preview_override = None
        self.setCursor(Qt.CursorShape.ArrowCursor)
        if abs(dx) > 1e-9 or abs(dy) > 1e-9:
            self.annotation_drag_completed.emit(ann_id, drag_kind, dx, dy)
        self.update()

    def _draw_draft_preview(self, painter: QPainter) -> None:
        if not self._draft_points:
            return
        preview_pts = list(self._draft_points)
        if not self._is_freehand_drawing:
            if (
                self._is_measurement_snap_tool()
                and self._active_snap_result is not None
                and self._active_snap_result.snapped
            ):
                preview_pts.append(self._active_snap_result.resolved_position)
            elif (
                self._is_measurement_snap_tool()
                and self._active_tracking_result is not None
                and self._active_tracking_result.active
            ):
                preview_pts.append(self._active_tracking_result.resolved_position)
            elif (
                self._is_measurement_snap_tool()
                and self._active_ortho_result is not None
                and self._active_ortho_result.active
            ):
                preview_pts.append(self._active_ortho_result.constrained_position)
            elif self._cursor_viewport_pos_f is not None:
                cursor_img = self.transform.viewport_to_image(
                    self._cursor_viewport_pos_f.x(), self._cursor_viewport_pos_f.y()
                )
                preview_pts.append(cursor_img)
            elif self._cursor_viewport_pos is not None:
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
            cal_snap: CalibrationSnapshot | None = None
            target_unit: MeasurementUnit | None = None
            if not is_cal and callable(self._preview_calibration_provider):
                prov_res = self._preview_calibration_provider()
                if isinstance(prov_res, tuple) and len(prov_res) == 3:
                    p_snap, p_unit, p_valid = prov_res
                    if p_valid and isinstance(p_snap, CalibrationSnapshot) and p_snap.is_valid:
                        cal_snap = p_snap
                        target_unit = p_unit
            temp_rec = MeasurementEngine.compute_measurement(
                render_type,
                preview_pts,
                label="Cal Ref" if is_cal else "Preview",
                calibration_snapshot=cal_snap,
                target_unit=target_unit,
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

    def _draw_edge_snap_preview(self, painter: QPainter) -> None:
        """Render non-destructive sub-pixel edge snap markers (Original Click, Refined Point, Search Region)."""
        res = self._edge_snap_preview_result
        if res is None:
            return

        orig_vp = self.transform.image_to_viewport(res.original_point.x, res.original_point.y)
        ref_vp = self.transform.image_to_viewport(res.refined_point.x, res.refined_point.y)
        radius_vp = max(
            8.0,
            self.transform.image_distance_to_viewport(float(res.search_radius_px)),
        )

        c_orig = QColor("#F59E0B")  # Amber for original manual click
        c_ref = QColor("#10B981") if res.status == EdgeSnapStatus.SUCCESS else QColor("#EF4444")

        painter.save()

        # 1. Optional Search Region Outline (dashed circle around original click)
        if self._edge_snap_show_search_region:
            region_pen = QPen(QColor(0, 229, 255, 150), 1.2, Qt.PenStyle.DashLine)
            painter.setPen(region_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(orig_vp.x, orig_vp.y), radius_vp, radius_vp)

        # 2. Displacement line between original click and refined coordinate
        if res.status == EdgeSnapStatus.SUCCESS:
            vec_pen = QPen(c_ref, 1.5, Qt.PenStyle.DotLine)
            painter.setPen(vec_pen)
            painter.drawLine(QPointF(orig_vp.x, orig_vp.y), QPointF(ref_vp.x, ref_vp.y))

        # 3. Original Click Crosshair
        orig_pen = QPen(c_orig, 1.6, Qt.PenStyle.SolidLine)
        painter.setPen(orig_pen)
        arm = 6.0
        painter.drawLine(
            QPointF(orig_vp.x - arm, orig_vp.y),
            QPointF(orig_vp.x + arm, orig_vp.y),
        )
        painter.drawLine(
            QPointF(orig_vp.x, orig_vp.y - arm),
            QPointF(orig_vp.x, orig_vp.y + arm),
        )

        # 4. Refined Coordinate Highlighted Diamond + Center Dot
        ref_pen = QPen(QColor("#FFFFFF"), 1.3)
        painter.setPen(ref_pen)
        painter.setBrush(c_ref)
        d = 5.5
        diamond = QPolygonF(
            [
                QPointF(ref_vp.x, ref_vp.y - d),
                QPointF(ref_vp.x + d, ref_vp.y),
                QPointF(ref_vp.x, ref_vp.y + d),
                QPointF(ref_vp.x - d, ref_vp.y),
            ]
        )
        painter.drawPolygon(diamond)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        # 5. Confidence & Coordinate Badge
        if res.status == EdgeSnapStatus.SUCCESS:
            hint = " [Enter=Accept, Backspace=Orig]" if self._edge_snap_is_pending else ""
            badge_text = (
                f"Snap ({res.refined_point.x:.3f}, {res.refined_point.y:.3f}) | "
                f"Conf {res.confidence * 100.0:.0f}%{hint}"
            )
        else:
            hint = " [Click Accept Orig]" if self._edge_snap_is_pending else ""
            badge_text = (
                f"Snap {res.status.value}: Kept ({res.original_point.x:.2f}, "
                f"{res.original_point.y:.2f}){hint}"
            )

        self._draw_label_badge(
            painter,
            Point2D(ref_vp.x + 8.0, ref_vp.y - 10.0),
            badge_text,
            c_ref,
            is_selected=self._edge_snap_is_pending,
        )
        painter.restore()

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
