"""Feature Controller for Sub-Pixel Edge Snapping across Measurement and Calibration workflows."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QWidget

from app.constants import MeasurementToolType
from core.calibration.calibration_engine import CalibrationEngine
from core.edge_detection.edge_detection_engine import EdgeDetectionEngine
from core.edge_detection.edge_snap_models import (
    EDGE_SNAP_ALGORITHM_VERSION,
    EdgeSnapConfig,
    EdgeSnapResult,
    PointSnapMetadata,
    is_point_snap_applicable,
)
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_engine import MeasurementEngine
from database.database import DatabaseSessionManager
from database.repositories import ApplicationSettingRepository
from ui.right_toolbar import RightToolbarPanel
from ui.status_bar import MicroscopeStatusBar
from ui.viewport import MicroscopeViewport

logger = logging.getLogger(__name__)


class EdgeSnapController(QObject):
    """Coordinates optional Sub-Pixel Edge Snapping, preview markers, accept/reject, and provenance."""

    snap_evaluated = Signal(object)
    snap_committed = Signal(object)

    def __init__(
        self,
        measurement_engine: MeasurementEngine,
        calibration_engine: CalibrationEngine,
        viewport: MicroscopeViewport,
        right_toolbar: RightToolbarPanel,
        status_bar: MicroscopeStatusBar,
        parent_window: QWidget | None = None,
        db_manager: DatabaseSessionManager | None = None,
        calibration_controller: object | None = None,
        measurement_controller: object | None = None,
    ) -> None:
        super().__init__(parent_window)
        self.engine = EdgeDetectionEngine()
        self.measurement_engine = measurement_engine
        self.calibration_engine = calibration_engine
        self.viewport = viewport
        self.right_toolbar = right_toolbar
        self.status_bar = status_bar
        self.parent_window = parent_window
        self.db_manager = db_manager
        self.calibration_controller = calibration_controller
        self.measurement_controller = measurement_controller

        # Independent configurations for Measurement vs Calibration (Section 10)
        self.measurement_config = EdgeSnapConfig(enabled=False)
        self.calibration_config = EdgeSnapConfig(enabled=False)

        self._draft_snap_metadata: list[PointSnapMetadata] = []
        self._pending_snap: tuple[MeasurementToolType, int, EdgeSnapResult] | None = None
        self._pending_vertex_snap: tuple[str, int, EdgeSnapResult] | None = None
        self._pending_hover_point: Point2D | None = None
        self._last_hover_evaluated_point: Point2D | None = None
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(60)
        self._hover_timer.timeout.connect(self._evaluate_hover_snap)
        self.last_snap_result: EdgeSnapResult | None = None
        self.last_calibration_snap_metadata: list[PointSnapMetadata] = []

        self._restore_preferences()
        self.viewport.set_edge_snap_interceptor(self._intercept_viewport_point)
        self._connect_signals()
        self._sync_ui_status()

    def _connect_signals(self) -> None:
        self.right_toolbar.edge_snap_config_changed.connect(self.on_ui_config_changed)
        self.right_toolbar.calibration_snap_toggled.connect(self.set_calibration_snapping_enabled)
        self.right_toolbar.accept_edge_snap_requested.connect(self.accept_pending_snap)
        self.right_toolbar.reject_edge_snap_requested.connect(self.reject_pending_snap)

        self.viewport.accept_pending_snap_requested.connect(self.accept_pending_snap)
        self.viewport.reject_pending_snap_requested.connect(self.reject_pending_snap)
        self.viewport.measurement_points_completed.connect(self._on_points_completed)
        self.viewport.vertex_drag_completed.connect(self._on_vertex_drag_completed)
        self.viewport.cursor_image_hovered.connect(self._on_viewport_cursor_hovered)

    # ------------------------------------------------------------------
    # Configuration & Independent Toggles
    # ------------------------------------------------------------------

    def active_config_for_tool(self, tool: MeasurementToolType) -> EdgeSnapConfig:
        """Return calibration_config for CALIBRATE tool, else measurement_config."""
        if tool == MeasurementToolType.CALIBRATE:
            return self.calibration_config
        return self.measurement_config

    def set_measurement_snapping_enabled(self, enabled: bool) -> None:
        self.measurement_config.enabled = bool(enabled)
        self.right_toolbar.apply_edge_snap_config(
            self.measurement_config,
            calibration_enabled=self.calibration_config.enabled,
        )
        if not enabled and self._pending_snap is not None:
            self.reject_pending_snap()
        self._sync_ui_status()
        self._persist_preferences()

    def set_calibration_snapping_enabled(self, enabled: bool) -> None:
        """Independently enable or disable sub-pixel edge snapping for manual calibration."""
        self.calibration_config.enabled = bool(enabled)
        self.right_toolbar.apply_edge_snap_config(
            self.measurement_config,
            calibration_enabled=self.calibration_config.enabled,
        )
        self._sync_ui_status()
        self._persist_preferences()
        state_str = "ENABLED" if enabled else "DISABLED"
        self.status_bar.showMessage(f"Calibration Sub-Pixel Edge Snapping {state_str}.")

    def on_ui_config_changed(self) -> None:
        """Synchronize shared operator/radius/confidence parameters from Right Toolbar."""
        ui_cfg = self.right_toolbar.read_edge_snap_config()
        cal_enabled = self.right_toolbar.chk_cal_snap_enabled.isChecked()
        self.measurement_config = ui_cfg
        self.calibration_config = EdgeSnapConfig(
            enabled=cal_enabled,
            operator=ui_cfg.operator,
            search_radius_px=ui_cfg.search_radius_px,
            subpixel_interpolation=ui_cfg.subpixel_interpolation,
            min_confidence=ui_cfg.min_confidence,
            preview_enabled=ui_cfg.preview_enabled,
            auto_accept=ui_cfg.auto_accept,
            hover_preview=ui_cfg.hover_preview,
        )
        self._sync_ui_status()
        self._persist_preferences()

    # ------------------------------------------------------------------
    # Viewport Click Interception & Accept / Reject Workflow
    # ------------------------------------------------------------------

    def _intercept_viewport_point(
        self,
        tool: MeasurementToolType,
        img_pt: Point2D,
        draft_points: list[Point2D],
    ) -> bool:
        """Intercept a manual click on `viewport` when Edge Snapping is active for `tool`.

        Returns True if `EdgeSnapController` handled the point (either placing it into
        pending preview or committing the refined/fallback point), or False to let
        `MicroscopeViewport` run its default un-snapped logic.
        """
        cfg = self.active_config_for_tool(tool)
        if not cfg.enabled:
            self._draft_snap_metadata.clear()
            return False

        # If a previous snap was still awaiting manual confirmation, finalize it first
        if self._pending_snap is not None:
            prev_tool, _, prev_res = self._pending_snap
            if prev_tool == tool:
                if prev_res.is_success:
                    self.accept_pending_snap()
                else:
                    self.reject_pending_snap()
                # Refresh draft_points after committing the previous pending point
                draft_points = list(self.viewport._draft_points)
            else:
                self._pending_snap = None
                self.viewport.clear_edge_snap_preview()

        if not draft_points:
            self._draft_snap_metadata.clear()

        point_index = len(draft_points)
        if not is_point_snap_applicable(tool, point_index):
            # Non-boundary vertex (e.g. center of Circle Center-Radius): preserve original coordinate
            meta = PointSnapMetadata(
                point_index=point_index,
                original_x=img_pt.x,
                original_y=img_pt.y,
                refined_x=img_pt.x,
                refined_y=img_pt.y,
                snapping_enabled=False,
                snapping_accepted=False,
                snapping_confidence=0.0,
                status="NOT_APPLICABLE",
                rejection_reason="Center point is not an edge boundary.",
                algorithm=cfg.algorithm_name,
                algorithm_version=EDGE_SNAP_ALGORITHM_VERSION,
            )
            self._draft_snap_metadata.append(meta)
            return False

        img_view = self.viewport.source_image_view
        result = self.engine.snap_point(
            img_view,
            img_pt,
            config=cfg,
            tool=tool,
            prior_points=draft_points,
        )
        self.last_snap_result = result
        self.snap_evaluated.emit(result)

        # Automatic acceptance mode (or when preview is disabled)
        if cfg.auto_accept or not cfg.preview_enabled:
            accepted = result.is_success
            chosen_pt = result.refined_point if accepted else result.original_point
            meta = result.to_point_metadata(
                point_index=point_index,
                snapping_enabled=True,
                snapping_accepted=accepted,
            )
            self._draft_snap_metadata.append(meta)
            if cfg.preview_enabled:
                self.viewport.set_edge_snap_preview(
                    result,
                    is_pending=False,
                    show_search_region=True,
                )
            else:
                self.viewport.clear_edge_snap_preview()
            self.right_toolbar.update_edge_snap_status(
                result,
                enabled=True,
                is_pending=False,
            )
            self._notify_snap_result(result, accepted=accepted, is_pending=False)
            self.viewport.commit_resolved_point(chosen_pt)
            self.snap_committed.emit(meta)
            return True

        # Interactive Preview Mode (`preview_enabled=True` and `auto_accept=False`):
        # Display original click + proposed refined coordinate and let user Accept or Reject.
        self._pending_snap = (tool, point_index, result)
        self.viewport.set_edge_snap_preview(
            result,
            is_pending=True,
            show_search_region=True,
        )
        self.right_toolbar.update_edge_snap_status(
            result,
            enabled=True,
            is_pending=True,
        )
        self._notify_snap_result(result, accepted=False, is_pending=True)
        return True

    def accept_pending_snap(self) -> PointSnapMetadata | None:
        """Accept the pending refined sub-pixel coordinate (creation or vertex drag)."""
        if self._pending_vertex_snap is not None:
            meas_id, v_idx, result = self._pending_vertex_snap
            self._pending_vertex_snap = None
            return self._finalize_vertex_drag_snap(
                meas_id,
                v_idx,
                result,
                accepted=result.is_success,
            )

        if self._pending_snap is None:
            return None
        _tool, point_index, result = self._pending_snap
        self._pending_snap = None

        accepted = result.is_success
        chosen_pt = result.refined_point if accepted else result.original_point
        meta = result.to_point_metadata(
            point_index=point_index,
            snapping_enabled=True,
            snapping_accepted=accepted,
        )
        self._draft_snap_metadata.append(meta)
        self.viewport.set_edge_snap_preview(
            result,
            is_pending=False,
            show_search_region=self.measurement_config.preview_enabled,
        )
        self.right_toolbar.update_edge_snap_status(
            result,
            enabled=True,
            is_pending=False,
        )
        self.viewport.commit_resolved_point(chosen_pt)
        self._notify_snap_result(result, accepted=accepted, is_pending=False)
        self.snap_committed.emit(meta)
        return meta

    def reject_pending_snap(self) -> PointSnapMetadata | None:
        """Reject the proposed sub-pixel coordinate and keep the original/dragged coordinate."""
        if self._pending_vertex_snap is not None:
            meas_id, v_idx, result = self._pending_vertex_snap
            self._pending_vertex_snap = None
            return self._finalize_vertex_drag_snap(
                meas_id,
                v_idx,
                result,
                accepted=False,
            )

        if self._pending_snap is None:
            return None
        _tool, point_index, result = self._pending_snap
        self._pending_snap = None

        meta = result.to_point_metadata(
            point_index=point_index,
            snapping_enabled=True,
            snapping_accepted=False,
        )
        self._draft_snap_metadata.append(meta)
        self.viewport.clear_edge_snap_preview()
        self.right_toolbar.update_edge_snap_status(
            result,
            enabled=True,
            is_pending=False,
        )
        self.viewport.commit_resolved_point(result.original_point)
        self.status_bar.showMessage(
            f"Edge snap rejected — preserved original click ({result.original_point.x:.3f}, "
            f"{result.original_point.y:.3f})."
        )
        self.snap_committed.emit(meta)
        return meta

    # ------------------------------------------------------------------
    # Vertex Dragging with Edge Snapping (Phase 2)
    # ------------------------------------------------------------------

    def _on_vertex_drag_completed(
        self,
        measurement_id: str,
        vertex_index: int,
        final_img_pt: Point2D,
    ) -> None:
        """Evaluate sub-pixel edge snapping on the final position of a dragged vertex."""
        cfg = self.measurement_config
        if not cfg.enabled:
            return

        rec = self.measurement_engine.get_record(measurement_id)
        if rec is None or not (0 <= vertex_index < len(rec.points)):
            return

        if not is_point_snap_applicable(rec.measurement_type, vertex_index):
            return

        # Provide geometric context (e.g., center point when dragging rim of CIRCLE_CENTER / RADIUS)
        prior_points = list(rec.points[:vertex_index])
        if (
            rec.measurement_type in (MeasurementToolType.CIRCLE_CENTER, MeasurementToolType.RADIUS)
            and vertex_index == 1
            and len(rec.points) >= 1
        ):
            prior_points = [rec.points[0]]

        img_view = self.viewport.source_image_view
        result = self.engine.snap_point(
            img_view,
            final_img_pt,
            config=cfg,
            tool=rec.measurement_type,
            prior_points=prior_points,
        )
        self.last_snap_result = result
        self.snap_evaluated.emit(result)

        if cfg.auto_accept or not cfg.preview_enabled:
            self._finalize_vertex_drag_snap(
                measurement_id,
                vertex_index,
                result,
                accepted=result.is_success,
            )
            return

        # Interactive Preview Mode: display original dragged coordinate + proposed refined marker
        self._pending_vertex_snap = (measurement_id, vertex_index, result)
        self.viewport.set_edge_snap_preview(
            result,
            is_pending=True,
            show_search_region=True,
        )
        self.right_toolbar.update_edge_snap_status(
            result,
            enabled=True,
            is_pending=True,
        )
        self._notify_snap_result(result, accepted=False, is_pending=True)

    def _finalize_vertex_drag_snap(
        self,
        measurement_id: str,
        vertex_index: int,
        result: EdgeSnapResult,
        *,
        accepted: bool,
    ) -> PointSnapMetadata | None:
        """Commit accepted or rejected vertex-drag snap without pushing an extra undo snapshot."""
        rec = self.measurement_engine.get_record(measurement_id)
        if rec is None or not (0 <= vertex_index < len(rec.points)):
            self.viewport.clear_edge_snap_preview()
            return None

        cfg = self.measurement_config
        final_pt = result.refined_point if (accepted and result.is_success) else result.original_point
        try:
            self.measurement_engine.move_vertex(
                measurement_id,
                vertex_index,
                final_pt,
                calibration_profile=self.calibration_engine.active_profile,
                record_undo=False,
            )
        except ValueError:
            # Preserve manually dragged coordinate if refined point violates geometry constraint
            accepted = False
            final_pt = result.original_point

        meta = result.to_point_metadata(
            point_index=vertex_index,
            snapping_enabled=True,
            snapping_accepted=bool(accepted and result.is_success),
        )
        self._upsert_record_vertex_snap_metadata(rec, vertex_index, meta, cfg)

        if accepted and result.is_success and cfg.preview_enabled:
            self.viewport.set_edge_snap_preview(
                result,
                is_pending=False,
                show_search_region=True,
            )
        else:
            self.viewport.clear_edge_snap_preview()

        self.right_toolbar.update_edge_snap_status(
            result,
            enabled=True,
            is_pending=False,
        )
        if self.measurement_controller is not None and hasattr(
            self.measurement_controller, "refresh_views"
        ):
            self.measurement_controller.refresh_views()  # type: ignore[attr-defined]
        else:
            self.viewport.set_measurements(list(self.measurement_engine.records))

        self._notify_snap_result(result, accepted=meta.snapping_accepted, is_pending=False)
        self.snap_committed.emit(meta)
        return meta

    @staticmethod
    def _upsert_record_vertex_snap_metadata(
        rec: object,
        vertex_index: int,
        meta: PointSnapMetadata,
        cfg: EdgeSnapConfig,
    ) -> None:
        params = getattr(rec, "parameters", None)
        if not isinstance(params, dict):
            return
        existing = params.get("edge_snapping")
        if not isinstance(existing, dict):
            existing = {
                "snapping_enabled": True,
                "algorithm": cfg.algorithm_name,
                "algorithm_version": EDGE_SNAP_ALGORITHM_VERSION,
                "points": [],
            }
            params["edge_snapping"] = existing

        pts_list = existing.get("points")
        if not isinstance(pts_list, list):
            pts_list = []
            existing["points"] = pts_list

        meta_dict = meta.to_dict()
        replaced = False
        for idx, item in enumerate(pts_list):
            if isinstance(item, dict) and item.get("point_index") == vertex_index:
                pts_list[idx] = meta_dict
                replaced = True
                break
        if not replaced:
            pts_list.append(meta_dict)
            pts_list.sort(key=lambda d: int(d.get("point_index", 0)) if isinstance(d, dict) else 0)
        existing["snapping_enabled"] = True
        existing["algorithm"] = cfg.algorithm_name
        existing["algorithm_version"] = EDGE_SNAP_ALGORITHM_VERSION

    # ------------------------------------------------------------------
    # Provenance Attachment to Measurement & Calibration Records
    # ------------------------------------------------------------------

    def _on_points_completed(
        self,
        tool: MeasurementToolType,
        points: list[Point2D],
    ) -> None:
        """Attach per-point snapping provenance to the newly created MeasurementRecord or Calibration."""
        if not self._draft_snap_metadata:
            return

        metas = list(self._draft_snap_metadata)
        self._draft_snap_metadata.clear()

        if tool == MeasurementToolType.CALIBRATE:
            self.last_calibration_snap_metadata = metas
            if self.calibration_controller is not None and hasattr(
                self.calibration_controller, "_last_ref_snap_metadata"
            ):
                setattr(
                    self.calibration_controller,
                    "_last_ref_snap_metadata",
                    [m.to_dict() for m in metas],
                )
            return

        if not self.measurement_engine.records:
            return
        latest_rec = self.measurement_engine.records[-1]
        if latest_rec.measurement_type != tool or len(latest_rec.points) != len(points):
            return

        # Store full snapping provenance inside MeasurementRecord.parameters["edge_snapping"]
        latest_rec.parameters["edge_snapping"] = {
            "snapping_enabled": True,
            "algorithm": self.measurement_config.algorithm_name,
            "algorithm_version": EDGE_SNAP_ALGORITHM_VERSION,
            "points": [m.to_dict() for m in metas],
        }
        # Also update the top-of-undo-stack snapshot so Undo/Redo preserves the metadata
        if self.measurement_engine._undo_stack:
            top_state = self.measurement_engine._undo_stack[-1]
            if top_state:
                for snap_rec in reversed(top_state):
                    if snap_rec.measurement_id == latest_rec.measurement_id:
                        snap_rec.parameters["edge_snapping"] = dict(
                            latest_rec.parameters["edge_snapping"]
                        )
                        break

    def _notify_snap_result(
        self,
        result: EdgeSnapResult,
        *,
        accepted: bool,
        is_pending: bool,
    ) -> None:
        if result.is_success:
            if is_pending:
                self.status_bar.showMessage(
                    f"Edge Snap Preview: ({result.original_point.x:.2f}, {result.original_point.y:.2f}) → "
                    f"({result.refined_point.x:.3f}, {result.refined_point.y:.3f}) "
                    f"[Conf {result.confidence * 100.0:.0f}%] — Press Enter to Accept or Backspace to Keep Original."
                )
            elif accepted:
                self.status_bar.showMessage(
                    f"Edge Snapped: ({result.original_point.x:.2f}, {result.original_point.y:.2f}) → "
                    f"({result.refined_point.x:.3f}, {result.refined_point.y:.3f}) "
                    f"(Conf {result.confidence * 100.0:.0f}%, Δ={result.search_distance_px:.2f} px)."
                )
        else:
            self.status_bar.showMessage(
                f"Edge Snap ({result.status.value}): {result.rejection_reason} "
                f"Preserved original click ({result.original_point.x:.2f}, {result.original_point.y:.2f})."
            )

    def _sync_ui_status(self) -> None:
        enabled = (
            self.measurement_config.enabled or self.calibration_config.enabled
        )
        self.right_toolbar.update_edge_snap_status(
            self.last_snap_result,
            enabled=enabled,
            is_pending=(
                self._pending_snap is not None or self._pending_vertex_snap is not None
            ),
        )

    # ------------------------------------------------------------------
    # Optional Throttled Live Hover Snap Preview (Phase 5)
    # ------------------------------------------------------------------

    def _on_viewport_cursor_hovered(self, img_pt: object) -> None:
        if not isinstance(img_pt, Point2D):
            return
        if self._pending_snap is not None or self._pending_vertex_snap is not None:
            return
        tool = self.viewport.active_tool
        cfg = self.active_config_for_tool(tool)
        if not (cfg.enabled and cfg.hover_preview and cfg.preview_enabled):
            return
        draft_pts = list(self.viewport._draft_points)
        if not is_point_snap_applicable(tool, len(draft_pts)):
            return

        w, h = self.viewport.image_dimensions
        if not (0.0 <= img_pt.x < float(w) and 0.0 <= img_pt.y < float(h)):
            return

        if (
            self._last_hover_evaluated_point is not None
            and img_pt.distance_to(self._last_hover_evaluated_point) < 1.5
        ):
            return

        self._pending_hover_point = img_pt
        if not self._hover_timer.isActive():
            self._hover_timer.start()

    def _evaluate_hover_snap(self) -> None:
        if self._pending_snap is not None or self._pending_vertex_snap is not None:
            return
        img_pt = self._pending_hover_point
        if img_pt is None:
            return
        tool = self.viewport.active_tool
        cfg = self.active_config_for_tool(tool)
        if not (cfg.enabled and cfg.hover_preview and cfg.preview_enabled):
            return
        img_view = self.viewport.source_image_view
        if img_view is None:
            return
        draft_pts = list(self.viewport._draft_points)
        self._last_hover_evaluated_point = img_pt
        result = self.engine.snap_point(
            img_view,
            img_pt,
            config=cfg,
            tool=tool,
            prior_points=draft_pts,
        )
        self.viewport.set_edge_snap_preview(
            result,
            is_pending=False,
            show_search_region=True,
        )

    # ------------------------------------------------------------------
    # SQLite Settings Persistence
    # ------------------------------------------------------------------

    def _persist_preferences(self) -> None:
        if self.db_manager is None:
            return
        try:
            payload = {
                "measurement": self.measurement_config.to_dict(),
                "calibration_enabled": bool(self.calibration_config.enabled),
            }
            ApplicationSettingRepository(self.db_manager).set_value("edge_snap_settings", payload)
        except Exception as exc:
            logger.debug("Optional edge snap settings DB save skipped: %s", exc)

    def _restore_preferences(self) -> None:
        if self.db_manager is None:
            return
        try:
            raw = ApplicationSettingRepository(self.db_manager).get_value("edge_snap_settings", None)
            if isinstance(raw, dict):
                meas_raw = raw.get("measurement")
                if isinstance(meas_raw, dict):
                    self.measurement_config = EdgeSnapConfig.from_dict(meas_raw)
                cal_en = bool(raw.get("calibration_enabled", False))
                self.calibration_config = EdgeSnapConfig(
                    enabled=cal_en,
                    operator=self.measurement_config.operator,
                    search_radius_px=self.measurement_config.search_radius_px,
                    subpixel_interpolation=self.measurement_config.subpixel_interpolation,
                    min_confidence=self.measurement_config.min_confidence,
                    preview_enabled=self.measurement_config.preview_enabled,
                    auto_accept=self.measurement_config.auto_accept,
                )
                self.right_toolbar.apply_edge_snap_config(
                    self.measurement_config,
                    calibration_enabled=cal_en,
                )
        except Exception as exc:
            logger.debug("Optional edge snap settings DB restore skipped: %s", exc)
