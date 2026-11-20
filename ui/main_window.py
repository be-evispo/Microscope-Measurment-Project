"""Main Application Window assembling the MicroMeasure engineering workstation UI."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QDockWidget, QMainWindow, QSplitter, QVBoxLayout, QWidget

from app.configuration import ConfigurationManager
from app.constants import APP_NAME, APP_SUBTITLE, APP_VERSION, MeasurementToolType
from core.calibration.calibration_engine import CalibrationEngine
from core.camera.camera_manager import CameraManager
from core.drafting_assistance.ortho_settings import OrthoSettings
from core.drafting_assistance.tracking_settings import TrackingSettings
from core.imaging.image_manager import ImageManager
from core.measurement.measurement_engine import MeasurementEngine
from database.database import DatabaseSessionManager
from features.auto_detection.detection_controller import AutoDetectionController
from features.calibration.calibration_controller import CalibrationController
from features.camera.camera_controller import CameraController
from features.comparison.comparison_controller import ComparisonController
from features.edge_snapping.edge_snap_controller import EdgeSnapController
from features.geometry.geometry_controller import GeometryController
from features.image_viewer.image_controller import ImageController
from features.inspection.inspection_controller import InspectionController
from features.measurement.measurement_controller import MeasurementController
from features.project_manager.project_controller import ProjectController
from features.reporting.reporting_controller import ReportingController
from ui.dialogs.info_dialogs import AboutDialog, show_phase_notice
from ui.dimension_annotation_renderer import PreparedDimensionAnnotation
from ui.geometry_inspector import GeometryInspectorPanel
from ui.inspection.inspection_workspace import InspectionWorkspace
from ui.left_toolbar import LeftToolbarPanel
from ui.menu_bar import MicroscopeMenuBar
from ui.results_panel import MeasurementResultsPanel
from ui.right_toolbar import RightToolbarPanel
from ui.status_bar import MicroscopeStatusBar
from ui.viewport import MicroscopeViewport

logger = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    """Primary desktop window for MicroMeasure."""

    def __init__(
        self,
        config_manager: ConfigurationManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config_manager = config_manager or ConfigurationManager()
        self.config = self.config_manager.load()

        # Domain engines (decoupled from UI presentation)
        self.camera_manager = CameraManager()
        self.image_manager = ImageManager()
        self.measurement_engine = MeasurementEngine()
        data_dir = self.config_manager.config_path.parent
        profiles_path = data_dir / "calibration_profiles.json"
        self.calibration_engine = CalibrationEngine(storage_path=profiles_path)
        self.db_manager = DatabaseSessionManager(db_path=data_dir / "micromeasure.db")

        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION} — {APP_SUBTITLE}")
        self.resize(self.config.window.width, self.config.window.height)
        self.setMinimumSize(1024, 680)

        self._init_ui()
        self.camera_controller = CameraController(
            camera_manager=self.camera_manager,
            image_manager=self.image_manager,
            viewport=self.viewport,
            left_toolbar=self.left_toolbar,
            menu_bar=self.menu_bar,
            status_bar=self.status_bar,
            parent_window=self,
        )
        self.image_controller = ImageController(
            image_manager=self.image_manager,
            measurement_engine=self.measurement_engine,
            camera_manager=self.camera_manager,
            config_manager=self.config_manager,
            viewport=self.viewport,
            left_toolbar=self.left_toolbar,
            menu_bar=self.menu_bar,
            results_panel=self.results_panel,
            status_bar=self.status_bar,
            parent_window=self,
        )
        self.measurement_controller = MeasurementController(
            measurement_engine=self.measurement_engine,
            calibration_engine=self.calibration_engine,
            image_manager=self.image_manager,
            viewport=self.viewport,
            left_toolbar=self.left_toolbar,
            right_toolbar=self.right_toolbar,
            menu_bar=self.menu_bar,
            results_panel=self.results_panel,
            status_bar=self.status_bar,
            parent_window=self,
        )
        self.calibration_controller = CalibrationController(
            calibration_engine=self.calibration_engine,
            measurement_engine=self.measurement_engine,
            measurement_controller=self.measurement_controller,
            image_manager=self.image_manager,
            camera_manager=self.camera_manager,
            config_manager=self.config_manager,
            viewport=self.viewport,
            right_toolbar=self.right_toolbar,
            menu_bar=self.menu_bar,
            status_bar=self.status_bar,
            parent_window=self,
            db_manager=self.db_manager,
        )
        self.edge_snap_controller = EdgeSnapController(
            measurement_engine=self.measurement_engine,
            calibration_engine=self.calibration_engine,
            viewport=self.viewport,
            right_toolbar=self.right_toolbar,
            status_bar=self.status_bar,
            parent_window=self,
            db_manager=self.db_manager,
            calibration_controller=self.calibration_controller,
            measurement_controller=self.measurement_controller,
        )
        self.detection_controller = AutoDetectionController(
            image_manager=self.image_manager,
            measurement_engine=self.measurement_engine,
            calibration_engine=self.calibration_engine,
            measurement_controller=self.measurement_controller,
            viewport=self.viewport,
            right_toolbar=self.right_toolbar,
            menu_bar=self.menu_bar,
            status_bar=self.status_bar,
            parent_window=self,
        )
        self.comparison_controller = ComparisonController(
            image_manager=self.image_manager,
            viewport=self.viewport,
            right_toolbar=self.right_toolbar,
            menu_bar=self.menu_bar,
            status_bar=self.status_bar,
            parent_window=self,
        )
        self.project_controller = ProjectController(
            db_manager=self.db_manager,
            image_manager=self.image_manager,
            measurement_engine=self.measurement_engine,
            calibration_engine=self.calibration_engine,
            measurement_controller=self.measurement_controller,
            calibration_controller=self.calibration_controller,
            viewport=self.viewport,
            menu_bar=self.menu_bar,
            results_panel=self.results_panel,
            status_bar=self.status_bar,
            parent_window=self,
        )
        self.reporting_controller = ReportingController(
            image_manager=self.image_manager,
            measurement_engine=self.measurement_engine,
            calibration_engine=self.calibration_engine,
            project_controller=self.project_controller,
            viewport=self.viewport,
            right_toolbar=self.right_toolbar,
            menu_bar=self.menu_bar,
            results_panel=self.results_panel,
            status_bar=self.status_bar,
            parent_window=self,
        )
        self.inspection_controller = InspectionController(
            measurement_controller=self.measurement_controller,
            workspace=self.inspection_workspace,
            status_bar=self.status_bar,
            db_manager=self.db_manager,
            parent_window=self,
        )
        self.geometry_controller = GeometryController(
            db_manager=self.db_manager,
            geometry_repository=None,
            image_repository=self.project_controller.image_repo,
            calibration_engine=self.calibration_engine,
            image_manager=self.image_manager,
            edge_snap_controller=self.edge_snap_controller,
            parent=self,
        )
        self.project_controller.geometry_controller = self.geometry_controller
        self.image_controller.image_changed.connect(self.geometry_controller.switch_active_image)
        self.calibration_controller.calibration_changed.connect(
            self.geometry_controller.on_calibration_changed
        )
        self.calibration_controller.calibration_changed.connect(
            self._refresh_inspector_calibration_state
        )
        self.geometry_controller.geometries_changed.connect(
            self._on_geometry_state_changed
        )
        self.geometry_controller.dimensions_recalculated.connect(
            self._on_geometry_dimensions_recalculated
        )
        self.geometry_controller.selection_changed.connect(
            self._on_geometry_selection_changed
        )
        self.geometry_controller.annotation_selection_changed.connect(
            self._on_annotation_selection_changed
        )
        self.geometry_controller.active_image_changed.connect(
            self._on_geometry_active_image_changed
        )
        self.viewport.bind_geometry_manager(self.geometry_controller.manager)
        self.viewport.bind_geometry_controller(self.geometry_controller)
        self.viewport.set_edge_snap_enabled_provider(
            lambda: self.geometry_controller.is_edge_snap_enabled()
        )

        # Phase 5B.2 Interactive Geometry Overlay wiring
        self.left_toolbar.geometry_tool_selected.connect(self.viewport.set_geometry_tool)
        self.left_toolbar.osnap_settings_changed.connect(self._on_osnap_settings_changed)
        self.viewport.osnap_settings_changed.connect(self._on_osnap_settings_changed)
        self.left_toolbar.ortho_settings_changed.connect(self._on_ortho_settings_changed)
        self.viewport.ortho_settings_changed.connect(self._on_ortho_settings_changed)
        self.menu_bar.ortho_toggled.connect(self._on_ortho_menu_toggled)
        self.left_toolbar.ost_settings_changed.connect(self._on_tracking_settings_changed)
        self.viewport.tracking_settings_changed.connect(self._on_tracking_settings_changed)
        self.menu_bar.ost_toggled.connect(self._on_ost_menu_toggled)
        self.menu_bar.geometry_tool_selected.connect(self.viewport.set_geometry_tool)
        self.viewport.geometry_tool_changed.connect(self._on_geometry_tool_changed)
        self.viewport.geometry_point_created.connect(self._on_viewport_geometry_point)
        self.viewport.geometry_line_created.connect(self._on_viewport_geometry_line)
        self.viewport.geometry_circle_points_created.connect(
            self._on_viewport_geometry_circle_points
        )
        self.viewport.geometry_rectangle_created.connect(self._on_viewport_geometry_rectangle)
        self.viewport.geometry_selected.connect(self._on_viewport_geometry_selected)
        self.viewport.annotation_selected.connect(self.geometry_controller.select_annotation)
        self.viewport.annotation_drag_completed.connect(
            self.geometry_controller.displace_annotation
        )
        self.viewport.geometry_move_completed.connect(self.geometry_controller.move_geometry)
        self.viewport.geometry_resize_completed.connect(self._on_viewport_geometry_resize)
        self.viewport.geometry_delete_requested.connect(self.geometry_controller.delete_geometry)
        self.viewport.geometry_delete_selected_requested.connect(
            self.geometry_controller.delete_selected_geometries
        )
        self.viewport.geometry_interaction_cancelled.connect(
            self._on_viewport_geometry_interaction_cancelled
        )

        # Phase 5C.3.2 Geometry Inspector signal wiring
        self.geometry_inspector.property_update_requested.connect(
            self._on_inspector_property_update
        )
        self.geometry_inspector.visibility_toggled.connect(
            self.geometry_controller.set_visibility
        )
        self.geometry_inspector.lock_toggled.connect(
            self.geometry_controller.set_locked
        )
        self.geometry_inspector.create_dimension_requested.connect(
            self._on_inspector_create_dimension
        )
        self.geometry_inspector.dimension_label_changed.connect(
            self._on_inspector_dimension_label_changed
        )
        self.geometry_inspector.dimension_visibility_toggled.connect(
            self._on_inspector_dimension_visibility_toggled
        )
        self.geometry_inspector.dimension_delete_requested.connect(
            self.geometry_controller.delete_dimension_definition
        )
        self.geometry_inspector.annotation_update_requested.connect(
            self._on_inspector_annotation_update
        )
        self.geometry_inspector.annotation_reset_requested.connect(
            self.geometry_controller.reset_annotation_placement
        )
        self.geometry_inspector.construction_preview_requested.connect(
            self._on_inspector_construction_preview
        )
        self.geometry_inspector.construction_apply_requested.connect(
            self._on_inspector_construction_apply
        )
        self.geometry_inspector.construction_cancel_requested.connect(
            self._on_inspector_construction_cancel
        )
        self.geometry_inspector.construction_mode_changed.connect(
            self._on_inspector_construction_mode_changed
        )
        self.geometry_inspector.refinement_preview_requested.connect(
            self._on_inspector_refinement_preview
        )
        self.geometry_inspector.refinement_apply_requested.connect(
            self._on_inspector_refinement_apply
        )
        self.geometry_inspector.refinement_cancel_requested.connect(
            self._on_inspector_refinement_cancel
        )
        self.geometry_inspector.reference_dimension_assign_requested.connect(
            self._on_inspector_reference_dimension_assign
        )
        self.geometry_inspector.reference_dimension_clear_requested.connect(
            self._on_inspector_reference_dimension_clear
        )
        self.geometry_inspector.appearance_preview_requested.connect(
            self._on_inspector_appearance_preview
        )
        self.geometry_inspector.appearance_preview_cancelled.connect(
            self.viewport.clear_appearance_preview
        )
        self.geometry_inspector.appearance_update_requested.connect(
            self._on_inspector_appearance_update
        )
        self.geometry_inspector.geometry_undo_requested.connect(self._on_geometry_undo)
        self.geometry_inspector.geometry_redo_requested.connect(self._on_geometry_redo)
        self.geometry_inspector.anchor_pick_requested.connect(self._on_inspector_anchor_pick_requested)
        self.geometry_inspector.reference_line_pick_requested.connect(
            self._on_inspector_reference_line_pick_requested
        )
        self.geometry_inspector.reference_line_cleared.connect(
            self._on_inspector_reference_line_cleared
        )
        self.viewport.anchor_picked.connect(self._on_viewport_anchor_picked)
        self.viewport.anchor_pick_cancelled.connect(self._on_viewport_anchor_pick_cancelled)
        self.viewport.reference_line_picked.connect(self._on_viewport_reference_line_picked)
        self.viewport.reference_line_pick_cancelled.connect(
            self._on_viewport_reference_line_pick_cancelled
        )
        self.viewport.reference_line_pick_rejected.connect(
            self._on_viewport_reference_line_pick_rejected
        )
        self.menu_bar.geometry_undo_requested.connect(self._on_geometry_undo)
        self.menu_bar.geometry_redo_requested.connect(self._on_geometry_redo)

        self._last_preview_result: object | None = None
        self._last_preview_fingerprint: tuple[object, ...] | None = None
        self._last_ref_preview_result: object | None = None
        self._last_ref_preview_fingerprint: tuple[object, ...] | None = None

        self._connect_signals()
        self._sync_initial_state()
        self._sync_geometry_overlays_to_viewport()
        self._refresh_geometry_inspector_all()
        self._refresh_inspector_calibration_state()
        self._sync_geometry_undo_redo_state()

    def _on_geometry_tool_changed(self, mode: object) -> None:
        self.left_toolbar.set_active_geometry_tool(mode)  # type: ignore[arg-type]
        self.menu_bar.set_active_geometry_tool(mode)  # type: ignore[arg-type]
        if hasattr(self, "geometry_inspector"):
            self.geometry_inspector.sync_toolbar_geometry_tool(mode)  # type: ignore[arg-type]

    def _on_viewport_geometry_point(self, pt: object) -> None:
        snap = self.geometry_controller.is_edge_snap_enabled()
        res_list = self.viewport.last_commit_resolutions
        res0 = res_list[0] if res_list else None
        created = self.geometry_controller.create_point(
            pt, snap=snap, select=True, resolution=res0  # type: ignore[arg-type]
        )
        self.viewport.notify_committed_geometry(
            created.geometry_id, final_resolved_img=created.position
        )

    def _on_viewport_geometry_line(self, p0: object, p1: object) -> None:
        snap = self.geometry_controller.is_edge_snap_enabled()
        res_list = self.viewport.last_commit_resolutions
        res0 = res_list[0] if len(res_list) >= 1 else None
        res1 = res_list[1] if len(res_list) >= 2 else None
        created = self.geometry_controller.create_line(
            p0,  # type: ignore[arg-type]
            p1,  # type: ignore[arg-type]
            snap=snap,
            select=True,
            start_resolution=res0,
            end_resolution=res1,
        )
        self.viewport.notify_committed_geometry(
            created.geometry_id,
            final_resolved_img=created.end,
            final_start_resolved_img=created.start,
        )

    def _on_viewport_geometry_circle_points(self, center: object, edge_pt: object) -> None:
        snap = self.geometry_controller.is_edge_snap_enabled()
        res_list = self.viewport.last_commit_resolutions
        res1 = res_list[1] if len(res_list) >= 2 else None
        created = self.geometry_controller.create_circle_from_points(
            center,  # type: ignore[arg-type]
            edge_pt,  # type: ignore[arg-type]
            snap_edge=snap,
            select=True,
            edge_resolution=res1,
        )
        self.viewport.notify_committed_geometry(
            created.geometry_id, final_start_resolved_img=created.center
        )

    def _on_viewport_geometry_rectangle(self, origin: object, width: float, height: float) -> None:
        snap = self.geometry_controller.is_edge_snap_enabled()
        res_list = self.viewport.last_commit_resolutions
        res0 = res_list[0] if len(res_list) >= 1 else None
        res1 = res_list[1] if len(res_list) >= 2 else None
        if res0 is not None and res0.is_constrained:
            origin_res = res0
        elif res1 is not None and res1.is_constrained:
            origin_res = res1
        else:
            origin_res = res0
        created = self.geometry_controller.create_rectangle(
            origin,  # type: ignore[arg-type]
            width,
            height,
            snap_origin=snap,
            select=True,
            origin_resolution=origin_res,
        )
        self.viewport.notify_committed_geometry(created.geometry_id)

    def _on_viewport_geometry_selected(self, geometry_id: object, is_multi: bool = False) -> None:
        if geometry_id is None:
            if not is_multi:
                self.geometry_controller.clear_selection()
            return
        gid = str(geometry_id)
        if is_multi:
            if gid in self.geometry_controller.selected_ids:
                self.geometry_controller.deselect_geometry(gid)
            else:
                self.geometry_controller.select_geometry(gid, multi=True)
        else:
            if self.geometry_controller.selected_ids == [gid]:
                return
            self.geometry_controller.select_geometry(gid, multi=False)

    def _clear_stale_selection_and_state_previews(self) -> None:
        """Clear transient refinement/appearance previews without disturbing unrelated operations."""
        self._last_ref_preview_result = None
        self._last_ref_preview_fingerprint = None
        self.viewport.clear_refinement_preview()
        self.viewport.clear_appearance_preview()

    def _on_viewport_geometry_interaction_cancelled(self) -> None:
        """Synchronize GeometryInspector state when viewport cancels active previews (e.g. Escape)."""
        self._last_preview_result = None
        self._last_preview_fingerprint = None
        self._last_ref_preview_result = None
        self._last_ref_preview_fingerprint = None
        self.geometry_inspector.invalidate_preview(clear_feedback=True)
        self.geometry_inspector.invalidate_refinement_preview(clear_feedback=True)
        self.geometry_inspector._restore_appearance_controls()

    def _sync_geometry_undo_redo_state(self) -> None:
        """Synchronize Inspector buttons and menu actions with GeometryController history."""
        can_undo = self.geometry_controller.can_undo
        can_redo = self.geometry_controller.can_redo
        self.geometry_inspector.set_undo_redo_state(can_undo, can_redo)
        self.menu_bar.set_geometry_undo_redo_state(can_undo, can_redo)

    def _clear_all_transient_geometry_previews(self) -> None:
        """Clear transient construction/refinement/appearance previews without creating history."""
        self.viewport.clear_numeric_geometry_preview()
        self.viewport.clear_refinement_preview()
        self.viewport.clear_appearance_preview()
        self._on_viewport_geometry_interaction_cancelled()

    def _on_geometry_undo(self) -> None:
        self._clear_all_transient_geometry_previews()
        if self.geometry_controller.undo():
            self.status_bar.showMessage("Undid geometry action.")
        else:
            self.status_bar.showMessage("Nothing to undo in geometry.")
        self._sync_geometry_undo_redo_state()

    def _on_geometry_redo(self) -> None:
        self._clear_all_transient_geometry_previews()
        if self.geometry_controller.redo():
            self.status_bar.showMessage("Redid geometry action.")
        else:
            self.status_bar.showMessage("Nothing to redo in geometry.")
        self._sync_geometry_undo_redo_state()

    def _on_geometry_state_changed(self) -> None:
        self._clear_stale_selection_and_state_previews()
        ref_snap = self.geometry_inspector.reference_line_snapshot
        if ref_snap is not None and self._last_preview_result is not None:
            try:
                self.geometry_controller._validate_reference_line_snapshot(ref_snap)
            except Exception as exc:
                self._last_preview_result = None
                self._last_preview_fingerprint = None
                self.viewport.clear_numeric_geometry_preview()
                self.geometry_inspector.invalidate_preview()
                self.geometry_inspector.set_construction_feedback(str(exc), is_error=True)
        self._sync_geometry_overlays_to_viewport()
        self.geometry_inspector.refresh_properties(
            self.geometry_controller.manager.get_selected_geometries()
        )
        self.geometry_inspector.refresh_dimensions(
            self.geometry_controller.list_defined_dimension_results(),
            self.geometry_controller.list_geometries(include_hidden=True),
        )
        self._refresh_selected_annotation_inspector()
        self._sync_geometry_undo_redo_state()

    def _on_geometry_dimensions_recalculated(self, *_args: object) -> None:
        self._sync_geometry_overlays_to_viewport()
        self.geometry_inspector.refresh_dimensions(
            self.geometry_controller.list_defined_dimension_results(),
            self.geometry_controller.list_geometries(include_hidden=True),
        )

    def _on_geometry_selection_changed(self, *_args: object) -> None:
        self._clear_stale_selection_and_state_previews()
        self._sync_geometry_overlays_to_viewport()
        self.geometry_inspector.refresh_properties(
            self.geometry_controller.manager.get_selected_geometries()
        )

    def _on_annotation_selection_changed(self, *_args: object) -> None:
        self._sync_geometry_overlays_to_viewport()
        self._refresh_selected_annotation_inspector()

    def _refresh_selected_annotation_inspector(self) -> None:
        ann_id = self.geometry_controller.selected_annotation_id
        if ann_id is None:
            self.geometry_inspector.refresh_annotation(None, None)
            return
        ann = next(
            (a for a in self.geometry_controller.list_annotations() if a.annotation_id == ann_id),
            None,
        )
        if ann is None:
            self.geometry_inspector.refresh_annotation(None, None)
            return
        defn = self.geometry_controller.manager.get_dimension_definition(ann.definition_id)
        self.geometry_inspector.refresh_annotation(ann, defn)

    def _on_geometry_active_image_changed(self, _img: object) -> None:
        self.viewport.bind_geometry_manager(self.geometry_controller.manager)
        self.viewport.bind_geometry_controller(self.geometry_controller)
        self.viewport.set_edge_snap_enabled_provider(
            lambda: self.geometry_controller.is_edge_snap_enabled()
        )
        active = self.geometry_controller.active_image
        self.viewport.set_active_tracking_image_id(active.image_id if active is not None else "")
        self._last_preview_result = None
        self._last_preview_fingerprint = None
        self._last_ref_preview_result = None
        self._last_ref_preview_fingerprint = None
        self.geometry_inspector.set_active_image_id(active.image_id if active is not None else None)
        self.geometry_inspector.clear_for_image_switch()
        self.viewport.cancel_reference_line_pick(emit_signal=False)
        self.viewport.set_active_reference_line_id(None)
        self.viewport.clear_numeric_geometry_preview()
        self._sync_geometry_overlays_to_viewport()
        self._refresh_geometry_inspector_all()
        self._refresh_inspector_calibration_state()
        self._sync_geometry_undo_redo_state()

    def _refresh_geometry_inspector_all(self) -> None:
        self.geometry_inspector.refresh_properties(
            self.geometry_controller.manager.get_selected_geometries()
        )
        self.geometry_inspector.refresh_dimensions(
            self.geometry_controller.list_defined_dimension_results(),
            self.geometry_controller.list_geometries(include_hidden=True),
        )
        self._refresh_selected_annotation_inspector()

    def _on_inspector_property_update(self, gid: str, label: object, color: object) -> None:
        self.geometry_controller.update_properties(
            gid,
            label=str(label) if label is not None else None,
            color=str(color) if color is not None else None,
        )

    def _on_inspector_create_dimension(self, dtype: object, source_ids: tuple, label: str) -> None:
        self.geometry_controller.create_dimension_definition(
            dtype, source_ids, label=label  # type: ignore[arg-type]
        )

    def _on_inspector_dimension_label_changed(self, def_id: str, label: str) -> None:
        self.geometry_controller.update_dimension_definition(def_id, label=label)

    def _on_inspector_dimension_visibility_toggled(self, def_id: str, visible: bool) -> None:
        self.geometry_controller.update_dimension_definition(def_id, visible=visible)

    def _on_inspector_annotation_update(self, ann_id: str, updates: dict) -> None:
        self.geometry_controller.update_annotation(ann_id, **updates)

    def _refresh_inspector_calibration_state(self, *_args: object) -> None:
        snap, _ = self.geometry_controller._active_calibration_snapshot_and_unit()
        is_valid = snap is not None and snap.is_valid
        is_aniso = bool(snap.is_anisotropic) if is_valid and snap is not None else False
        cal_fp = (
            (
                snap.calibration_id,
                snap.version,
                float(snap.scale_x_um_per_pixel),
                float(snap.scale_y_um_per_pixel),
                snap.transformation_matrix,
                snap.calibration_status,
            )
            if is_valid and snap is not None
            else None
        )
        self.geometry_inspector.set_calibration_state(
            is_valid, is_aniso, calibration_fingerprint=cal_fp
        )
        if (
            self._last_preview_fingerprint is not None
            and self._last_preview_fingerprint
            != self.geometry_inspector.current_construction_fingerprint()
        ):
            self._last_preview_result = None
            self._last_preview_fingerprint = None
        if (
            self._last_ref_preview_fingerprint is not None
            and self._last_ref_preview_fingerprint
            != self.geometry_inspector.current_refinement_fingerprint()
        ):
            self._last_ref_preview_result = None
            self._last_ref_preview_fingerprint = None

    def _on_inspector_anchor_pick_requested(self, active: bool) -> None:
        if active:
            started = self.viewport.begin_anchor_pick()
            if not started:
                self.geometry_inspector.set_anchor_pick_active(False)
                self.geometry_inspector.set_construction_feedback(
                    "Load an image before picking an anchor from the viewport.",
                    is_error=True,
                )
        else:
            self.viewport.cancel_anchor_pick(emit_signal=False)

    def _on_viewport_anchor_picked(self, resolution: object) -> None:
        active = self.geometry_controller.active_image
        image_id = active.image_id if active is not None else None
        cal, _ = self.geometry_controller._active_calibration_snapshot_and_unit()
        self.geometry_inspector.apply_picked_anchor(
            resolution,  # type: ignore[arg-type]
            image_id=image_id,
            calibration=cal,
        )

    def _on_viewport_anchor_pick_cancelled(self) -> None:
        self.geometry_inspector.set_anchor_pick_active(False)

    def _on_inspector_reference_line_pick_requested(self, active: bool) -> None:
        if active:
            started = self.viewport.begin_reference_line_pick()
            if not started:
                self.geometry_inspector.set_reference_line_pick_active(False)
                self.geometry_inspector.set_construction_feedback(
                    "Load an image before picking a reference line from the viewport.",
                    is_error=True,
                )
        else:
            self.viewport.cancel_reference_line_pick(emit_signal=False)

    def _on_viewport_reference_line_picked(self, geometry_id: str) -> None:
        try:
            snapshot = self.geometry_controller.capture_reference_line_snapshot(geometry_id)
            geom = self.geometry_controller.get_geometry(geometry_id)
        except Exception as exc:
            self.geometry_inspector.set_reference_line_pick_active(False)
            self.geometry_inspector.set_construction_feedback(str(exc), is_error=True)
            return
        self.geometry_inspector.apply_reference_line_snapshot(snapshot, label=geom.label)
        self.viewport.set_active_reference_line_id(snapshot.geometry_id)

    def _on_viewport_reference_line_pick_cancelled(self) -> None:
        self.geometry_inspector.set_reference_line_pick_active(False)

    def _on_viewport_reference_line_pick_rejected(self, reason: str) -> None:
        self.geometry_inspector.set_construction_feedback(reason, is_error=True)

    def _on_inspector_reference_line_cleared(self) -> None:
        self.viewport.set_active_reference_line_id(None)

    def _format_construction_preview_summary(self, payload: dict, res: object) -> str:
        from core.geometry_overlay.geometry_constructor import LineAngleRelationship
        from core.geometry_overlay.geometry_models import GeometryType, LineGeometry
        from ui.construction_hud_renderer import format_constraint_label

        geom = getattr(res, "geometry", None)
        if not isinstance(geom, LineGeometry):
            return ""
        unit = payload["unit"]
        unit_str = unit.value if hasattr(unit, "value") else str(unit)
        angle_phys = bool(payload.get("angle_in_physical_space", False))
        space_tag = "Physical" if angle_phys else "Image"

        picked = payload.get("picked_anchor")
        active = self.geometry_controller.active_image
        active_img_id = active.image_id if active is not None else None
        if picked is not None and picked.image_id == active_img_id:
            prov_tag = format_constraint_label(picked.resolution)
            if prov_tag == "Raw" or prov_tag is None:
                prov_tag = "Viewport Pick"
        else:
            prov_tag = "Manual"

        snap, _ = self.geometry_controller._active_calibration_snapshot_and_unit()
        if snap is not None and snap.is_valid:
            cal_str = "Valid (Anisotropic)" if snap.is_anisotropic else "Valid (Isotropic)"
        else:
            cal_str = "Unavailable"

        lines: list[str] = [
            f"Start: ({geom.start.x:.2f}, {geom.start.y:.2f}) px [{prov_tag}]",
            f"End: ({geom.end.x:.2f}, {geom.end.y:.2f}) px",
            f"Length: {float(payload['length']):.2f} {unit_str}",
        ]
        ref = payload.get("reference_line")
        if ref is not None:
            ref_lbl = str(payload.get("reference_line_label", "") or "").strip()
            ref_id = f"{ref_lbl} ({ref.geometry_id})" if ref_lbl else ref.geometry_id
            rel = payload.get("relationship")
            direction = int(payload.get("direction", 1))
            if rel == LineAngleRelationship.PARALLEL:
                rel_str = f"Parallel ({'Forward' if direction == 1 else 'Reverse'})"
            elif rel == LineAngleRelationship.PERPENDICULAR:
                rel_str = f"Perpendicular ({'Clockwise' if direction == 1 else 'Counterclockwise'})"
            else:
                off = float(payload.get("angular_offset_deg", 0.0))
                rel_str = f"Relative ({off:+.2f}°)"
            resolved_ang = None
            spec = getattr(geom, "definition_spec", None)
            if spec is not None and isinstance(spec.metadata, dict):
                ang_meta = spec.metadata.get("angle_reference")
                if isinstance(ang_meta, dict) and "resulting_angle_deg" in ang_meta:
                    resolved_ang = float(ang_meta["resulting_angle_deg"])
            lines.append(f"Ref: {ref_id} | {rel_str}")
            if resolved_ang is not None:
                lines.append(f"Angle: {resolved_ang:.2f}° [{space_tag}]")
        else:
            lines.append(f"Angle: {float(payload.get('angle_deg', 0.0)):.2f}° [{space_tag}]")
        lines.append(f"Calibration: {cal_str}")
        return "\n".join(lines)

    def _preview_construction_from_payload(self, payload: dict):
        from app.constants import MeasurementUnit
        from core.geometry_overlay.geometry_models import GeometryInputMode, GeometryType
        from core.measurement.coordinate_transform import Point2D

        g_type = payload["geometry_type"]
        unit = payload["unit"]
        picked = payload.get("picked_anchor")
        active = self.geometry_controller.active_image
        active_img_id = active.image_id if active is not None else None
        has_valid_pick = picked is not None and picked.image_id == active_img_id
        input_mode = GeometryInputMode.HYBRID if has_valid_pick else GeometryInputMode.NUMERIC
        pick_res = picked.resolution if has_valid_pick else None

        if g_type == GeometryType.POINT:
            if has_valid_pick:
                # Preserve exact source-image float64 pixel coordinates without unit round-trip drift
                return self.geometry_controller.preview_numeric_point(
                    picked.position_px,
                    unit=MeasurementUnit.PIXEL,
                    position_resolution=pick_res,
                    input_mode=input_mode,
                )
            return self.geometry_controller.preview_numeric_point(
                Point2D(payload["x"], payload["y"]),
                unit=unit,
                input_mode=input_mode,
            )
        if g_type == GeometryType.LINE:
            start_pt = picked.position_px if has_valid_pick else Point2D(payload["start_x"], payload["start_y"])
            ref_line = payload.get("reference_line")
            if ref_line is not None:
                return self.geometry_controller.preview_numeric_line_from_reference(
                    start_pt,
                    payload["length"],
                    ref_line,
                    payload["relationship"],
                    direction=int(payload.get("direction", 1)),
                    angular_offset_deg=float(payload.get("angular_offset_deg", 0.0)),
                    unit=unit,
                    start_resolution=pick_res,
                    input_mode=GeometryInputMode.HYBRID,
                    angle_in_physical_space=bool(payload.get("angle_in_physical_space", False)),
                )
            return self.geometry_controller.preview_numeric_line(
                start_pt,
                payload["length"],
                payload["angle_deg"],
                unit=unit,
                start_resolution=pick_res,
                input_mode=input_mode,
                angle_in_physical_space=bool(payload.get("angle_in_physical_space", False)),
            )
        if g_type == GeometryType.CIRCLE:
            size_mode = payload.get("size_mode", "radius")
            val = payload["value"]
            center_pt = picked.position_px if has_valid_pick else Point2D(payload["center_x"], payload["center_y"])
            return self.geometry_controller.preview_numeric_circle(
                center_pt,
                radius=val if size_mode == "radius" else None,
                diameter=val if size_mode == "diameter" else None,
                unit=unit,
                center_resolution=pick_res,
                input_mode=input_mode,
            )
        if g_type == GeometryType.RECTANGLE:
            origin_pt = picked.position_px if has_valid_pick else Point2D(payload["origin_x"], payload["origin_y"])
            return self.geometry_controller.preview_numeric_rectangle(
                origin_pt,
                payload["width"],
                payload["height"],
                unit=unit,
                origin_resolution=pick_res,
                input_mode=input_mode,
            )
        raise ValueError(f"Unsupported geometry type for numeric construction: {g_type!r}")

    def _on_inspector_construction_preview(self, payload: dict) -> None:
        fp = payload.get("_fingerprint") or self.geometry_inspector.current_construction_fingerprint()
        try:
            res = self._preview_construction_from_payload(payload)
        except Exception as exc:
            # Invalid preview must NOT replace a previously valid preview
            self.geometry_inspector.set_construction_feedback(str(exc), is_error=True)
            return
        self._last_preview_result = res
        self._last_preview_fingerprint = fp
        summary = self._format_construction_preview_summary(payload, res)
        self.geometry_inspector.mark_preview_valid(fp, summary_text=summary)
        self.viewport.set_numeric_geometry_preview(res.geometry)

    def _on_inspector_construction_apply(self, payload: dict) -> None:
        from app.constants import MeasurementUnit

        current_fp = self.geometry_inspector.current_construction_fingerprint()
        if (
            self._last_preview_result is None
            or self._last_preview_fingerprint != current_fp
            or self.viewport.numeric_geometry_preview is None
        ):
            self.geometry_inspector.invalidate_preview()
            self.geometry_inspector.set_construction_feedback(
                "Preview is missing or outdated — click Preview before Apply.",
                is_error=True,
            )
            return

        # Revalidate reference snapshot and calibration before committing
        ref_line = payload.get("reference_line")
        if ref_line is not None:
            try:
                self.geometry_controller._validate_reference_line_snapshot(ref_line)
            except Exception as exc:
                self._last_preview_result = None
                self._last_preview_fingerprint = None
                self.viewport.clear_numeric_geometry_preview()
                self.geometry_inspector.invalidate_preview()
                self.geometry_inspector.set_construction_feedback(str(exc), is_error=True)
                return

        needs_cal = (
            payload.get("unit") != MeasurementUnit.PIXEL
            or bool(payload.get("angle_in_physical_space", False))
        )
        if needs_cal:
            snap, _ = self.geometry_controller._active_calibration_snapshot_and_unit()
            prev_geom = getattr(self._last_preview_result, "geometry", None)
            prev_spec = getattr(prev_geom, "definition_spec", None)
            if (
                snap is None
                or not snap.is_valid
                or (
                    prev_spec is not None
                    and (
                        prev_spec.calibration_id != snap.calibration_id
                        or prev_spec.calibration_version != snap.version
                    )
                )
            ):
                self._last_preview_result = None
                self._last_preview_fingerprint = None
                self.viewport.clear_numeric_geometry_preview()
                self.geometry_inspector.invalidate_preview()
                self.geometry_inspector.set_construction_feedback(
                    "Active calibration is missing or changed since preview — click Preview before Apply.",
                    is_error=True,
                )
                return

        try:
            self.geometry_controller.commit_construction(
                self._last_preview_result, select=True  # type: ignore[arg-type]
            )
        except Exception as exc:
            # Failed Apply preserves existing preview and inputs
            self.geometry_inspector.set_construction_feedback(str(exc), is_error=True)
            return
        self._last_preview_result = None
        self._last_preview_fingerprint = None
        self._last_ref_preview_result = None
        self._last_ref_preview_fingerprint = None
        self.viewport.clear_numeric_geometry_preview()
        self.viewport.set_active_reference_line_id(None)
        self.geometry_inspector.reset_construction_inputs()

    def _on_inspector_construction_cancel(self) -> None:
        self._last_preview_result = None
        self._last_preview_fingerprint = None
        self._last_ref_preview_result = None
        self._last_ref_preview_fingerprint = None
        self.viewport.clear_numeric_geometry_preview()
        self.geometry_inspector.invalidate_preview(clear_feedback=True)

    def _on_inspector_construction_mode_changed(self, mode: str, tool_mode: object) -> None:
        from ui.geometry_overlay_renderer import GeometryToolMode

        self._last_preview_result = None
        self._last_preview_fingerprint = None
        self._last_ref_preview_result = None
        self._last_ref_preview_fingerprint = None
        self.geometry_inspector.invalidate_preview(clear_feedback=True)
        if mode == "interactive":
            self.viewport.clear_numeric_geometry_preview()
            if isinstance(tool_mode, GeometryToolMode):
                self.viewport.set_geometry_tool(tool_mode)
        else:
            # Switching to numeric mode must not commit incomplete interactive drafts
            self.viewport.cancel_geometry_interaction()
            if self.viewport.geometry_tool != GeometryToolMode.NONE:
                self.viewport.set_geometry_tool(GeometryToolMode.NONE)

    def _preview_refinement_from_payload(self, payload: dict):
        from core.geometry_overlay.geometry_models import GeometryType

        gid = str(payload["geometry_id"])
        g_type = payload["geometry_type"]
        unit = payload["unit"]
        if g_type == GeometryType.POINT:
            return self.geometry_controller.preview_refine_geometry(
                gid,
                x=payload["x"],
                y=payload["y"],
                unit=unit,
            )
        if g_type == GeometryType.LINE:
            return self.geometry_controller.preview_refine_geometry(
                gid,
                start_x=payload.get("start_x"),
                start_y=payload.get("start_y"),
                length=payload["length"],
                angle_deg=payload["angle_deg"],
                unit=unit,
                angle_in_physical_space=bool(payload.get("angle_in_physical_space", False)),
            )
        if g_type == GeometryType.CIRCLE:
            size_mode = payload.get("size_mode", "radius")
            val = payload["value"]
            return self.geometry_controller.preview_refine_geometry(
                gid,
                center_x=payload.get("center_x"),
                center_y=payload.get("center_y"),
                radius=val if (val is not None and size_mode == "radius") else None,
                diameter=val if (val is not None and size_mode == "diameter") else None,
                unit=unit,
            )
        if g_type == GeometryType.RECTANGLE:
            return self.geometry_controller.preview_refine_geometry(
                gid,
                origin_x=payload.get("origin_x"),
                origin_y=payload.get("origin_y"),
                width=payload["width"],
                height=payload["height"],
                unit=unit,
            )
        raise ValueError(f"Unsupported geometry type for numeric refinement: {g_type!r}")

    def _on_inspector_refinement_preview(self, payload: dict) -> None:
        fp = payload.get("_fingerprint") or self.geometry_inspector.current_refinement_fingerprint()
        try:
            res = self._preview_refinement_from_payload(payload)
        except Exception as exc:
            self.geometry_inspector.set_refinement_feedback(str(exc), is_error=True)
            return
        self._last_ref_preview_result = res
        self._last_ref_preview_fingerprint = fp
        self.geometry_inspector.mark_refinement_preview_valid(fp)
        self.viewport.set_numeric_geometry_preview(res.geometry)

    def _on_inspector_refinement_apply(self, payload: dict) -> None:
        current_fp = self.geometry_inspector.current_refinement_fingerprint()
        gid = str(payload.get("geometry_id", ""))
        try:
            existing = self.geometry_controller.get_geometry(gid)
        except KeyError:
            self._last_ref_preview_result = None
            self._last_ref_preview_fingerprint = None
            self.geometry_inspector.invalidate_refinement_preview()
            self.geometry_inspector.set_refinement_feedback(
                "Target geometry no longer exists.", is_error=True
            )
            return
        if existing.locked:
            self._last_ref_preview_result = None
            self._last_ref_preview_fingerprint = None
            self.geometry_inspector.invalidate_refinement_preview()
            self.geometry_inspector.set_refinement_feedback(
                "Geometry is locked — unlock to refine.", is_error=True
            )
            return
        if (
            self._last_ref_preview_result is None
            or current_fp is None
            or self._last_ref_preview_fingerprint != current_fp
            or self.viewport.numeric_geometry_preview is None
        ):
            self.geometry_inspector.invalidate_refinement_preview()
            self.geometry_inspector.set_refinement_feedback(
                "Refinement preview is missing or outdated — click Preview before Apply.",
                is_error=True,
            )
            return
        try:
            self.geometry_controller.commit_construction(
                self._last_ref_preview_result  # type: ignore[arg-type]
            )
        except Exception as exc:
            self.geometry_inspector.set_refinement_feedback(str(exc), is_error=True)
            return
        self._last_ref_preview_result = None
        self._last_ref_preview_fingerprint = None
        self.viewport.clear_numeric_geometry_preview()
        self.geometry_inspector.invalidate_refinement_preview(clear_feedback=True)

    def _on_inspector_refinement_cancel(self) -> None:
        self._last_ref_preview_result = None
        self._last_ref_preview_fingerprint = None
        self.viewport.clear_numeric_geometry_preview()
        self.geometry_inspector.invalidate_refinement_preview(clear_feedback=True)

    def _on_inspector_reference_dimension_assign(self, geometry_id: str, payload: dict) -> None:
        from core.geometry_overlay.geometry_models import ReferenceDimensionAssignment

        try:
            assignment = ReferenceDimensionAssignment(
                assigned_value=payload["assigned_value"],
                unit=payload["unit"],
                dimension_property=payload.get("dimension_property"),
                reference_id=payload.get("reference_id"),
                reference_description=payload.get("reference_description", ""),
                reference_source=payload.get("reference_source", ""),
                certificate_reference=payload.get("certificate_reference", ""),
                reference_uncertainty=payload.get("reference_uncertainty"),
                operator_identity=payload.get("operator_identity"),
            )
            self.geometry_controller.assign_reference_dimension(geometry_id, assignment)
        except Exception as exc:
            self.geometry_inspector.set_reference_dimension_feedback(str(exc), is_error=True)

    def _on_inspector_reference_dimension_clear(self, geometry_id: str) -> None:
        try:
            self.geometry_controller.clear_reference_dimension(geometry_id)
        except Exception as exc:
            self.geometry_inspector.set_reference_dimension_feedback(str(exc), is_error=True)

    def _on_inspector_appearance_preview(self, geometry_id: str, updates: dict) -> None:
        from core.geometry_overlay.geometry_models import GeometryAppearance

        try:
            current = self.geometry_controller.get_geometry(geometry_id)
        except KeyError:
            self.viewport.clear_appearance_preview()
            return
        if current.locked or self.geometry_controller.selected_ids != [geometry_id]:
            self.viewport.clear_appearance_preview()
            return
        cur_app = current.appearance
        try:
            preview_app = GeometryAppearance(
                line_width_px=updates.get("line_width_px", cur_app.line_width_px),
                line_pattern=updates.get("line_pattern", cur_app.line_pattern),
                opacity=updates.get("opacity", cur_app.opacity),
            )
        except ValueError:
            return
        self.viewport.set_appearance_preview(
            geometry_id,
            appearance=preview_app,
            color=updates.get("color"),
        )

    def _on_inspector_appearance_update(self, geometry_id: str, updates: dict) -> None:
        self.viewport.clear_appearance_preview()
        try:
            current = self.geometry_controller.get_geometry(geometry_id)
        except KeyError:
            self._refresh_geometry_inspector_all()
            return
        if current.locked or self.geometry_controller.selected_ids != [geometry_id]:
            self._refresh_geometry_inspector_all()
            return
        try:
            self.geometry_controller.update_properties(
                geometry_id,
                color=updates.get("color"),
                line_width_px=updates.get("line_width_px"),
                line_pattern=updates.get("line_pattern"),
                opacity=updates.get("opacity"),
            )
        except Exception:
            self._refresh_geometry_inspector_all()

    def _on_viewport_geometry_resize(self, geometry_id: str, handle_index: int, new_pt: object) -> None:
        snap = self.geometry_controller.is_edge_snap_enabled()
        res_list = self.viewport.last_commit_resolutions
        res0 = res_list[0] if res_list else None
        self.geometry_controller.resize_geometry(
            geometry_id,
            handle_index,
            new_pt,  # type: ignore[arg-type]
            snap=snap,
            resolution=res0,
        )

    def _sync_geometry_overlays_to_viewport(self, *_args: object) -> None:
        self.viewport.set_geometry_overlays(
            self.geometry_controller.list_geometries(include_hidden=False),
            self.geometry_controller.selected_ids,
            self.geometry_controller.cached_dimensions,
        )
        self.viewport.set_dimension_annotations(
            self._prepare_dimension_annotations(),
            selected_annotation_id=self.geometry_controller.selected_annotation_id,
        )

    def _prepare_dimension_annotations(self) -> list[PreparedDimensionAnnotation]:
        geoms = self.geometry_controller.list_geometries(include_hidden=True)
        color_by_gid = {g.geometry_id: g.color for g in geoms}
        defn_by_id = {d.definition_id: d for d in self.geometry_controller.list_dimension_definitions()}
        ann_by_def = {a.definition_id: a for a in self.geometry_controller.list_annotations()}
        selected_ann_id = self.geometry_controller.selected_annotation_id
        dim_by_def = {
            d.definition_id: d
            for d in self.geometry_controller.list_defined_dimension_results()
            if d.definition_id is not None
        }
        prepared: list[PreparedDimensionAnnotation] = []
        for gen in self.geometry_controller.generate_annotation_geometries():
            defn = defn_by_id.get(gen.definition_id)
            dim = dim_by_def.get(gen.definition_id)
            if defn is None or dim is None:
                continue
            ann = ann_by_def.get(gen.definition_id)
            ann_vis = ann.visible if ann is not None else True
            is_selected = ann is not None and ann.annotation_id == selected_ann_id
            is_locked = ann.locked if ann is not None else False
            color = (
                color_by_gid.get(defn.source_geometry_ids[0], "#38BDF8")
                if defn.source_geometry_ids
                else "#38BDF8"
            )
            prepared.append(
                PreparedDimensionAnnotation(
                    generated=gen,
                    dimension=dim,
                    definition_visible=defn.visible,
                    annotation_visible=ann_vis,
                    color=color,
                    is_selected=is_selected,
                    is_locked=is_locked,
                )
            )
        return prepared

    def _init_ui(self) -> None:
        """Construct the resizable Qt splitter layout matching Section 5.3."""
        # 1. Menu Bar
        self.menu_bar = MicroscopeMenuBar(self)
        self.setMenuBar(self.menu_bar)

        # 2. Central Container & Splitters
        central_widget = QWidget(self)
        central_layout = QVBoxLayout(central_widget)
        central_layout.setContentsMargins(4, 4, 4, 2)
        central_layout.setSpacing(0)

        # Horizontal splitter: Left Toolbar | Image Viewport | Right Toolbar
        self.top_horizontal_splitter = QSplitter(Qt.Orientation.Horizontal, central_widget)
        self.top_horizontal_splitter.setChildrenCollapsible(False)

        self.left_toolbar = LeftToolbarPanel(self.top_horizontal_splitter)
        self.viewport = MicroscopeViewport(self.top_horizontal_splitter)
        self.right_toolbar = RightToolbarPanel(self.top_horizontal_splitter)

        self.top_horizontal_splitter.addWidget(self.left_toolbar)
        self.top_horizontal_splitter.addWidget(self.viewport)
        self.top_horizontal_splitter.addWidget(self.right_toolbar)
        self.top_horizontal_splitter.setCollapsible(0, False)
        self.top_horizontal_splitter.setCollapsible(1, False)
        self.top_horizontal_splitter.setCollapsible(2, False)
        self.top_horizontal_splitter.setStretchFactor(0, 0)
        self.top_horizontal_splitter.setStretchFactor(1, 1)
        self.top_horizontal_splitter.setStretchFactor(2, 0)
        sizes = list(self.config.window.main_splitter_sizes)
        if len(sizes) == 3:
            sizes[0] = max(sizes[0], self.left_toolbar.minimumWidth())
            sizes[2] = max(sizes[2], self.right_toolbar.minimumWidth())
        else:
            sizes = [260, 900, 320]
        self.top_horizontal_splitter.setSizes(sizes)

        # Vertical splitter: Top Workspace | Collapsible Bottom Measurement Results
        self.main_vertical_splitter = QSplitter(Qt.Orientation.Vertical, central_widget)
        self.main_vertical_splitter.setChildrenCollapsible(False)

        self.results_panel = MeasurementResultsPanel(self.main_vertical_splitter)
        self.main_vertical_splitter.addWidget(self.top_horizontal_splitter)
        self.main_vertical_splitter.addWidget(self.results_panel)
        self.main_vertical_splitter.setStretchFactor(0, 1)
        self.main_vertical_splitter.setStretchFactor(1, 0)
        self.main_vertical_splitter.setSizes(self.config.window.center_vertical_splitter_sizes)

        central_layout.addWidget(self.main_vertical_splitter)
        self.setCentralWidget(central_widget)

        # 3. Status Bar
        self.status_bar = MicroscopeStatusBar(self)
        self.setStatusBar(self.status_bar)

        # 4. Dockable QC Inspection Workspace (v1.2.0 — hidden until toggled via Tools menu)
        self.inspection_workspace = InspectionWorkspace(self)
        self.inspection_dock = QDockWidget("QC Tolerance & Inspection Workspace", self)
        self.inspection_dock.setWidget(self.inspection_workspace)
        self.inspection_dock.setAllowedAreas(
            Qt.DockWidgetArea.BottomDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.inspection_dock)
        self.inspection_dock.setVisible(False)

        # 5. Dockable Geometry Inspector (v1.3.0 Phase 5C.3.2 — hidden until toggled via Tools menu)
        self.geometry_inspector = GeometryInspectorPanel(self)
        self.geometry_inspector_dock = QDockWidget("Geometry Inspector", self)
        self.geometry_inspector_dock.setWidget(self.geometry_inspector)
        self.geometry_inspector_dock.setAllowedAreas(
            Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.BottomDockWidgetArea
        )
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.geometry_inspector_dock)
        self.geometry_inspector_dock.setVisible(False)

    def _connect_signals(self) -> None:
        """Wire signals between Menu Bar, Left/Right Toolbars, Viewport, Results Panel, and Status Bar."""
        # Viewport feedback -> Status Bar
        self.viewport.cursor_moved.connect(self.status_bar.update_cursor_position)
        self.viewport.zoom_changed.connect(self.status_bar.update_zoom)
        self.viewport.image_loaded.connect(self.status_bar.update_resolution)

        # Zoom & Fit actions
        self.left_toolbar.zoom_in_requested.connect(self.viewport.zoom_in)
        self.left_toolbar.zoom_out_requested.connect(self.viewport.zoom_out)
        self.left_toolbar.zoom_fit_requested.connect(self.viewport.fit_to_window)
        self.left_toolbar.zoom_100_requested.connect(self.viewport.reset_zoom_100)

        self.menu_bar.zoom_in_requested.connect(self.viewport.zoom_in)
        self.menu_bar.zoom_out_requested.connect(self.viewport.zoom_out)
        self.menu_bar.zoom_fit_requested.connect(self.viewport.fit_to_window)
        self.menu_bar.zoom_100_requested.connect(self.viewport.reset_zoom_100)

        # Crosshair / Grid / Rulers synchronization
        self.left_toolbar.crosshair_toggled.connect(self._set_crosshair_enabled)
        self.menu_bar.crosshair_toggled.connect(self._set_crosshair_enabled)

        self.left_toolbar.grid_toggled.connect(self._set_grid_enabled)
        self.menu_bar.grid_toggled.connect(self._set_grid_enabled)

        self.left_toolbar.rulers_toggled.connect(self._set_rulers_enabled)
        self.menu_bar.rulers_toggled.connect(self._set_rulers_enabled)

        # Panel visibility toggles
        self.menu_bar.left_panel_toggled.connect(self.left_toolbar.setVisible)
        self.menu_bar.right_panel_toggled.connect(self.right_toolbar.setVisible)
        self.menu_bar.results_panel_toggled.connect(self.results_panel.setVisible)
        self.menu_bar.qc_inspection_toggled.connect(self.inspection_dock.setVisible)
        self.inspection_dock.visibilityChanged.connect(self.menu_bar.act_qc_inspection.setChecked)
        self.menu_bar.geometry_inspector_toggled.connect(self._set_geometry_inspector_visible)
        self.left_toolbar.geometry_inspector_toggled.connect(self._set_geometry_inspector_visible)
        self.geometry_inspector_dock.visibilityChanged.connect(
            self._on_geometry_inspector_dock_visibility_changed
        )
        self.results_panel.collapse_toggled.connect(self._on_results_panel_collapsed)

        # Future-phase transparent notifications
        self.left_toolbar.phase_feature_requested.connect(self._on_phase_feature_requested)
        self.right_toolbar.phase_feature_requested.connect(self._on_phase_feature_requested)
        self.results_panel.phase_feature_requested.connect(self._on_phase_feature_requested)
        self.menu_bar.phase_feature_requested.connect(self._on_phase_feature_requested)

        # About & Exit
        self.menu_bar.about_requested.connect(self._show_about_dialog)
        self.menu_bar.exit_requested.connect(self.close)

    def _sync_initial_state(self) -> None:
        """Synchronize initial status bar indicators with active viewport state."""
        w, h = self.viewport.image_dimensions
        self.status_bar.update_resolution(w, h)
        self.status_bar.update_zoom(self.viewport.transform.zoom)
        self.calibration_controller.refresh_calibration_ui()
        initial_osnap = self.config.osnap.to_snap_settings()
        self._apply_osnap_settings_everywhere(initial_osnap, save=False)
        initial_ortho = self.config.ortho.to_ortho_settings()
        self._apply_ortho_settings_everywhere(initial_ortho, save=False)
        initial_tracking = self.config.tracking.to_tracking_settings()
        self._apply_tracking_settings_everywhere(initial_tracking, save=False)

    def _on_osnap_settings_changed(self, settings: object) -> None:
        if getattr(self, "_syncing_osnap", False):
            return
        self._apply_osnap_settings_everywhere(settings, save=True)

    def _apply_osnap_settings_everywhere(self, settings: object, *, save: bool) -> None:
        self._syncing_osnap = True
        try:
            self.viewport.set_osnap_settings(settings)  # type: ignore[arg-type]
            self.left_toolbar.apply_osnap_settings(settings)  # type: ignore[arg-type]
            self.status_bar.update_osnap_state(settings)  # type: ignore[arg-type]
            self.config.osnap.apply_snap_settings(settings)  # type: ignore[arg-type]
            if save:
                self.config_manager.save()
        finally:
            self._syncing_osnap = False

    def _on_ortho_menu_toggled(self, checked: bool) -> None:
        if getattr(self, "_syncing_ortho", False):
            return
        cur = self.viewport.ortho_settings
        self._apply_ortho_settings_everywhere(
            OrthoSettings(enabled=bool(checked), show_guide_line=cur.show_guide_line),
            save=True,
        )

    def _on_ortho_settings_changed(self, settings: object) -> None:
        if getattr(self, "_syncing_ortho", False):
            return
        self._apply_ortho_settings_everywhere(settings, save=True)

    def _apply_ortho_settings_everywhere(self, settings: object, *, save: bool) -> None:
        self._syncing_ortho = True
        try:
            self.viewport.set_ortho_settings(settings)  # type: ignore[arg-type]
            self.left_toolbar.apply_ortho_settings(settings)  # type: ignore[arg-type]
            self.status_bar.update_ortho_state(settings)  # type: ignore[arg-type]
            self.menu_bar.act_ortho.blockSignals(True)
            self.menu_bar.act_ortho.setChecked(bool(getattr(settings, "enabled", False)))
            self.menu_bar.act_ortho.blockSignals(False)
            self.config.ortho.apply_ortho_settings(settings)  # type: ignore[arg-type]
            if save:
                self.config_manager.save()
        finally:
            self._syncing_ortho = False

    def _on_ost_menu_toggled(self, checked: bool) -> None:
        if getattr(self, "_syncing_ost", False):
            return
        cur = self.viewport.tracking_settings
        self._apply_tracking_settings_everywhere(
            TrackingSettings(
                enabled=bool(checked),
                acquisition_tolerance_px=cur.acquisition_tolerance_px,
                tracking_tolerance_px=cur.tracking_tolerance_px,
                dwell_ms=cur.dwell_ms,
                max_references=cur.max_references,
            ),
            save=True,
        )

    def _on_tracking_settings_changed(self, settings: object) -> None:
        if getattr(self, "_syncing_ost", False):
            return
        self._apply_tracking_settings_everywhere(settings, save=True)

    def _apply_tracking_settings_everywhere(self, settings: object, *, save: bool) -> None:
        self._syncing_ost = True
        try:
            self.viewport.set_tracking_settings(settings)  # type: ignore[arg-type]
            self.left_toolbar.apply_tracking_settings(settings)  # type: ignore[arg-type]
            self.status_bar.update_tracking_state(settings)  # type: ignore[arg-type]
            self.menu_bar.act_ost.blockSignals(True)
            self.menu_bar.act_ost.setChecked(bool(getattr(settings, "enabled", False)))
            self.menu_bar.act_ost.blockSignals(False)
            self.config.tracking.apply_tracking_settings(settings)  # type: ignore[arg-type]
            if save:
                self.config_manager.save()
        finally:
            self._syncing_ost = False

    def _set_crosshair_enabled(self, enabled: bool) -> None:
        self.viewport.set_show_crosshair(enabled)
        self.left_toolbar.btn_crosshair.blockSignals(True)
        self.left_toolbar.btn_crosshair.setChecked(enabled)
        self.left_toolbar.btn_crosshair.blockSignals(False)
        self.menu_bar.act_crosshair.blockSignals(True)
        self.menu_bar.act_crosshair.setChecked(enabled)
        self.menu_bar.act_crosshair.blockSignals(False)

    def _set_grid_enabled(self, enabled: bool) -> None:
        self.viewport.set_show_grid(enabled)
        self.left_toolbar.btn_grid.blockSignals(True)
        self.left_toolbar.btn_grid.setChecked(enabled)
        self.left_toolbar.btn_grid.blockSignals(False)
        self.menu_bar.act_grid.blockSignals(True)
        self.menu_bar.act_grid.setChecked(enabled)
        self.menu_bar.act_grid.blockSignals(False)

    def _set_rulers_enabled(self, enabled: bool) -> None:
        self.viewport.set_show_rulers(enabled)
        self.left_toolbar.btn_rulers.blockSignals(True)
        self.left_toolbar.btn_rulers.setChecked(enabled)
        self.left_toolbar.btn_rulers.blockSignals(False)
        self.menu_bar.act_rulers.blockSignals(True)
        self.menu_bar.act_rulers.setChecked(enabled)
        self.menu_bar.act_rulers.blockSignals(False)

    def _set_geometry_inspector_visible(self, visible: bool) -> None:
        visible_bool = bool(visible)
        if self.geometry_inspector_dock.isVisible() != visible_bool:
            self.geometry_inspector_dock.setVisible(visible_bool)
        if visible_bool:
            self.geometry_inspector_dock.raise_()
            self.geometry_inspector.ensure_usable_tab_on_open()
        self._sync_geometry_inspector_toggle_controls(visible_bool)

    def _on_geometry_inspector_dock_visibility_changed(self, visible: bool) -> None:
        visible_bool = bool(visible)
        if visible_bool:
            self.geometry_inspector.ensure_usable_tab_on_open()
        else:
            self.viewport.cancel_anchor_pick(emit_signal=True)
            self.viewport.cancel_reference_line_pick(emit_signal=True)
        self._sync_geometry_inspector_toggle_controls(visible_bool)

    def _sync_geometry_inspector_toggle_controls(self, visible: bool) -> None:
        self.menu_bar.act_geometry_inspector.blockSignals(True)
        self.menu_bar.act_geometry_inspector.setChecked(visible)
        self.menu_bar.act_geometry_inspector.blockSignals(False)
        self.left_toolbar.set_geometry_inspector_visible(visible)

    def _on_results_panel_collapsed(self, collapsed: bool) -> None:
        if collapsed:
            self.main_vertical_splitter.setSizes([self.height() - 40, 36])
        else:
            self.main_vertical_splitter.setSizes([int(self.height() * 0.72), int(self.height() * 0.28)])

    def _on_phase_feature_requested(self, feature_name: str, phase_name: str) -> None:
        self.status_bar.showMessage(f"{feature_name} is scheduled for {phase_name}.")
        show_phase_notice(self, feature_name, phase_name)

    def _show_about_dialog(self) -> None:
        dlg = AboutDialog(self)
        dlg.exec()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Stop active camera stream and persist window geometry on clean exit."""
        self.calibration_controller.shutdown()
        self.camera_controller.shutdown()
        self.db_manager.close()
        self.config.window.width = self.width()
        self.config.window.height = self.height()
        self.config.window.maximized = self.isMaximized()
        self.config.window.main_splitter_sizes = self.top_horizontal_splitter.sizes()
        if not self.results_panel.is_collapsed:
            self.config.window.center_vertical_splitter_sizes = self.main_vertical_splitter.sizes()
        self.config_manager.save()
        logger.info("MicroMeasure main window closed cleanly.")
        super().closeEvent(event)
