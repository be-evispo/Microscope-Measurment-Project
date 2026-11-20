"""Main Window Menu Bar (`File | Edit | View | Camera | Measurement | Tools | Settings | Help`)."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMenuBar, QWidget

from app.constants import MeasurementToolType
from resources.icons.icon_factory import get_icon
from ui.geometry_overlay_renderer import GeometryToolMode


class MicroscopeMenuBar(QMenuBar):
    """Comprehensive menu bar with keyboard shortcuts and panel visibility toggles."""

    zoom_in_requested = Signal()
    zoom_out_requested = Signal()
    zoom_fit_requested = Signal()
    zoom_100_requested = Signal()
    crosshair_toggled = Signal(bool)
    grid_toggled = Signal(bool)
    rulers_toggled = Signal(bool)
    left_panel_toggled = Signal(bool)
    right_panel_toggled = Signal(bool)
    results_panel_toggled = Signal(bool)
    new_project_requested = Signal()
    manage_projects_requested = Signal()
    save_project_requested = Signal()
    open_image_requested = Signal()
    open_recent_image_requested = Signal(str)
    save_image_requested = Signal()
    save_image_as_requested = Signal()
    save_original_image_as_requested = Signal()
    export_annotated_image_requested = Signal()
    export_excel_requested = Signal()
    export_pdf_requested = Signal()
    load_reticle_requested = Signal()
    clear_viewport_requested = Signal()
    crop_requested = Signal()
    rotate_cw_requested = Signal()
    rotate_ccw_requested = Signal()
    rotate_180_requested = Signal()
    flip_h_requested = Signal()
    flip_v_requested = Signal()
    reset_image_requested = Signal()
    detect_cameras_requested = Signal()
    connect_selected_camera_requested = Signal()
    disconnect_camera_requested = Signal()
    reconnect_camera_requested = Signal()
    start_stream_requested = Signal()
    stop_stream_requested = Signal()
    capture_snapshot_requested = Signal()
    camera_settings_requested = Signal()
    tool_selected = Signal(MeasurementToolType)
    geometry_tool_selected = Signal(object)
    geometry_inspector_toggled = Signal(bool)
    ortho_toggled = Signal(bool)
    ost_toggled = Signal(bool)
    undo_requested = Signal()
    redo_requested = Signal()
    geometry_undo_requested = Signal()
    geometry_redo_requested = Signal()
    clear_measurements_requested = Signal()
    start_reference_line_requested = Signal()
    manage_profiles_requested = Signal()
    verify_calibration_requested = Signal()
    auto_detection_requested = Signal()
    image_comparison_requested = Signal()
    qc_inspection_toggled = Signal(bool)
    about_requested = Signal()
    exit_requested = Signal()
    phase_feature_requested = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._build_file_menu()
        self._build_edit_menu()
        self._build_view_menu()
        self._build_camera_menu()
        self._build_measurement_menu()
        self._build_tools_menu()
        self._build_settings_menu()
        self._build_help_menu()

    def _build_file_menu(self) -> None:
        menu = self.addMenu("&File")

        act_new_proj = QAction("New Inspection Project...", self)
        act_new_proj.setShortcut(QKeySequence("Ctrl+N"))
        act_new_proj.triggered.connect(self.new_project_requested.emit)
        menu.addAction(act_new_proj)

        act_manage_proj = QAction("Open / Manage Inspection Projects (SQLite)...", self)
        act_manage_proj.setShortcut(QKeySequence("Ctrl+Shift+O"))
        act_manage_proj.triggered.connect(self.manage_projects_requested.emit)
        menu.addAction(act_manage_proj)

        act_save_proj = QAction(get_icon("save"), "Save Workspace to Active Project", self)
        act_save_proj.setShortcut(QKeySequence("Ctrl+Alt+S"))
        act_save_proj.triggered.connect(self.save_project_requested.emit)
        menu.addAction(act_save_proj)

        menu.addSeparator()

        act_open = QAction(get_icon("open"), "&Open Image...", self)
        act_open.setShortcut(QKeySequence.StandardKey.Open)
        act_open.triggered.connect(self.open_image_requested.emit)
        menu.addAction(act_open)

        self.recent_images_menu = menu.addMenu("Open &Recent Image")
        self.update_recent_images([])

        act_reticle = QAction(get_icon("calibrate"), "Load Synthetic Calibration &Reticle", self)
        act_reticle.setShortcut(QKeySequence("Ctrl+R"))
        act_reticle.triggered.connect(self.load_reticle_requested.emit)
        menu.addAction(act_reticle)

        menu.addSeparator()

        act_save = QAction(get_icon("save"), "&Save Image", self)
        act_save.setShortcut(QKeySequence.StandardKey.Save)
        act_save.triggered.connect(self.save_image_requested.emit)
        menu.addAction(act_save)

        act_save_as = QAction("Save Processed Image &As...", self)
        act_save_as.setShortcut(QKeySequence("Ctrl+Shift+S"))
        act_save_as.triggered.connect(self.save_image_as_requested.emit)
        menu.addAction(act_save_as)

        act_save_orig = QAction("Save Unmodified &Original Image As...", self)
        act_save_orig.triggered.connect(self.save_original_image_as_requested.emit)
        menu.addAction(act_save_orig)

        act_export_annot = QAction(get_icon("save"), "Export &Annotated Image with Overlays...", self)
        act_export_annot.triggered.connect(self.export_annotated_image_requested.emit)
        menu.addAction(act_export_annot)

        menu.addSeparator()

        act_excel = QAction(get_icon("export_excel"), "Export Measurements to &Excel (.xlsx)...", self)
        act_excel.triggered.connect(self.export_excel_requested.emit)
        menu.addAction(act_excel)

        act_pdf = QAction(get_icon("export_pdf"), "Generate &PDF Inspection Report (.pdf)...", self)
        act_pdf.triggered.connect(self.export_pdf_requested.emit)
        menu.addAction(act_pdf)

        menu.addSeparator()

        act_exit = QAction("E&xit", self)
        act_exit.setShortcut(QKeySequence("Alt+F4"))
        act_exit.triggered.connect(self.exit_requested.emit)
        menu.addAction(act_exit)

    def _build_edit_menu(self) -> None:
        menu = self.addMenu("&Edit")

        act_undo = QAction("&Undo Measurement Action", self)
        act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        act_undo.triggered.connect(self.undo_requested.emit)
        menu.addAction(act_undo)

        act_redo = QAction("&Redo Measurement Action", self)
        act_redo.setShortcut(QKeySequence.StandardKey.Redo)
        act_redo.triggered.connect(self.redo_requested.emit)
        menu.addAction(act_redo)

        self.act_geometry_undo = QAction("Undo &Geometry Action", self)
        self.act_geometry_undo.setShortcut(QKeySequence("Ctrl+Alt+Z"))
        self.act_geometry_undo.setEnabled(False)
        self.act_geometry_undo.triggered.connect(self.geometry_undo_requested.emit)
        menu.addAction(self.act_geometry_undo)

        self.act_geometry_redo = QAction("Redo G&eometry Action", self)
        self.act_geometry_redo.setShortcut(QKeySequence("Ctrl+Alt+Y"))
        self.act_geometry_redo.setEnabled(False)
        self.act_geometry_redo.triggered.connect(self.geometry_redo_requested.emit)
        menu.addAction(self.act_geometry_redo)

        menu.addSeparator()

        act_clear_meas = QAction(get_icon("clear"), "&Clear All Measurement Overlays", self)
        act_clear_meas.triggered.connect(self.clear_measurements_requested.emit)
        menu.addAction(act_clear_meas)

        act_clear_vp = QAction("Unload Viewport Image", self)
        act_clear_vp.triggered.connect(self.clear_viewport_requested.emit)
        menu.addAction(act_clear_vp)

        menu.addSeparator()

        act_crop = QAction(get_icon("crop"), "&Crop Image...", self)
        act_crop.triggered.connect(self.crop_requested.emit)
        menu.addAction(act_crop)

        act_rot_cw = QAction(get_icon("rotate"), "Rotate 90° &Clockwise", self)
        act_rot_cw.triggered.connect(self.rotate_cw_requested.emit)
        menu.addAction(act_rot_cw)

        act_rot_ccw = QAction(get_icon("rotate"), "Rotate 90° Counter-C&lockwise", self)
        act_rot_ccw.triggered.connect(self.rotate_ccw_requested.emit)
        menu.addAction(act_rot_ccw)

        act_rot_180 = QAction(get_icon("rotate"), "Rotate &180°", self)
        act_rot_180.triggered.connect(self.rotate_180_requested.emit)
        menu.addAction(act_rot_180)

        act_fh = QAction(get_icon("flip_h"), "Flip &Horizontally", self)
        act_fh.triggered.connect(self.flip_h_requested.emit)
        menu.addAction(act_fh)

        act_fv = QAction(get_icon("flip_v"), "Flip &Vertically", self)
        act_fv.triggered.connect(self.flip_v_requested.emit)
        menu.addAction(act_fv)

        menu.addSeparator()

        act_reset_img = QAction("Reset Image to &Original Source", self)
        act_reset_img.triggered.connect(self.reset_image_requested.emit)
        menu.addAction(act_reset_img)

    def update_recent_images(self, paths: list[str]) -> None:
        """Populate the Recent Images submenu."""
        self.recent_images_menu.clear()
        if not paths:
            empty_act = QAction("(No Recent Images)", self)
            empty_act.setEnabled(False)
            self.recent_images_menu.addAction(empty_act)
            return
        for p in paths:
            act = QAction(p, self)
            act.triggered.connect(lambda _checked=False, path_str=p: self.open_recent_image_requested.emit(path_str))
            self.recent_images_menu.addAction(act)

    def _build_view_menu(self) -> None:
        menu = self.addMenu("&View")

        act_zin = QAction(get_icon("zoom_in"), "Zoom &In", self)
        act_zin.setShortcut(QKeySequence.StandardKey.ZoomIn)
        act_zin.triggered.connect(self.zoom_in_requested.emit)
        menu.addAction(act_zin)

        act_zout = QAction(get_icon("zoom_out"), "Zoom &Out", self)
        act_zout.setShortcut(QKeySequence.StandardKey.ZoomOut)
        act_zout.triggered.connect(self.zoom_out_requested.emit)
        menu.addAction(act_zout)

        act_fit = QAction(get_icon("zoom_fit"), "&Fit to Viewport", self)
        act_fit.setShortcut(QKeySequence("Ctrl+0"))
        act_fit.triggered.connect(self.zoom_fit_requested.emit)
        menu.addAction(act_fit)

        act_100 = QAction(get_icon("zoom_100"), "Actual &Pixel Size (1:1)", self)
        act_100.setShortcut(QKeySequence("Ctrl+1"))
        act_100.triggered.connect(self.zoom_100_requested.emit)
        menu.addAction(act_100)

        menu.addSeparator()

        self.act_crosshair = QAction("Show &Crosshair Overlay", self)
        self.act_crosshair.setCheckable(True)
        self.act_crosshair.setChecked(True)
        self.act_crosshair.toggled.connect(self.crosshair_toggled.emit)
        menu.addAction(self.act_crosshair)

        self.act_grid = QAction("Show Image-Space &Grid", self)
        self.act_grid.setCheckable(True)
        self.act_grid.setChecked(False)
        self.act_grid.toggled.connect(self.grid_toggled.emit)
        menu.addAction(self.act_grid)

        self.act_rulers = QAction("Show Coordinate &Rulers", self)
        self.act_rulers.setCheckable(True)
        self.act_rulers.setChecked(True)
        self.act_rulers.toggled.connect(self.rulers_toggled.emit)
        menu.addAction(self.act_rulers)

        menu.addSeparator()

        self.act_left_panel = QAction("Show &Left Toolbar Panel", self)
        self.act_left_panel.setCheckable(True)
        self.act_left_panel.setChecked(True)
        self.act_left_panel.toggled.connect(self.left_panel_toggled.emit)
        menu.addAction(self.act_left_panel)

        self.act_right_panel = QAction("Show &Right Tools Panel", self)
        self.act_right_panel.setCheckable(True)
        self.act_right_panel.setChecked(True)
        self.act_right_panel.toggled.connect(self.right_panel_toggled.emit)
        menu.addAction(self.act_right_panel)

        self.act_results_panel = QAction("Show Bottom &Measurement Results Panel", self)
        self.act_results_panel.setCheckable(True)
        self.act_results_panel.setChecked(True)
        self.act_results_panel.toggled.connect(self.results_panel_toggled.emit)
        menu.addAction(self.act_results_panel)

        self.act_geometry_inspector = QAction("Geometry &Inspector", self)
        self.act_geometry_inspector.setCheckable(True)
        self.act_geometry_inspector.setChecked(False)
        self.act_geometry_inspector.setShortcut(QKeySequence("Ctrl+Shift+G"))
        self.act_geometry_inspector.toggled.connect(self.geometry_inspector_toggled.emit)
        menu.addAction(self.act_geometry_inspector)

    def _build_camera_menu(self) -> None:
        menu = self.addMenu("&Camera")

        act_detect = QAction(get_icon("camera"), "&Detect USB Cameras", self)
        act_detect.setShortcut(QKeySequence("F5"))
        act_detect.triggered.connect(self.detect_cameras_requested.emit)
        menu.addAction(act_detect)

        act_connect = QAction("&Connect Selected Camera", self)
        act_connect.triggered.connect(self.connect_selected_camera_requested.emit)
        menu.addAction(act_connect)

        act_disconnect = QAction("D&isconnect Camera", self)
        act_disconnect.triggered.connect(self.disconnect_camera_requested.emit)
        menu.addAction(act_disconnect)

        act_reconnect = QAction("&Reconnect Active Camera", self)
        act_reconnect.triggered.connect(self.reconnect_camera_requested.emit)
        menu.addAction(act_reconnect)

        menu.addSeparator()

        act_start = QAction(get_icon("stream_start"), "&Start Live Video Stream", self)
        act_start.setShortcut(QKeySequence("F6"))
        act_start.triggered.connect(self.start_stream_requested.emit)
        menu.addAction(act_start)

        act_stop = QAction(get_icon("stream_stop"), "S&top Live Video Stream", self)
        act_stop.setShortcut(QKeySequence("F7"))
        act_stop.triggered.connect(self.stop_stream_requested.emit)
        menu.addAction(act_stop)

        act_snap = QAction(get_icon("snapshot"), "Capture &Snapshot Frame", self)
        act_snap.setShortcut(QKeySequence("F8"))
        act_snap.triggered.connect(self.capture_snapshot_requested.emit)
        menu.addAction(act_snap)

        menu.addSeparator()

        act_hw = QAction("&Hardware Exposure / White Balance Settings...", self)
        act_hw.triggered.connect(self.camera_settings_requested.emit)
        menu.addAction(act_hw)

    def _build_measurement_menu(self) -> None:
        menu = self.addMenu("&Measurement")

        tool_items: list[tuple[str, MeasurementToolType]] = [
            ("Point Coordinates", MeasurementToolType.POINT),
            ("Point-to-Point Distance", MeasurementToolType.DISTANCE),
            ("Polyline Distance", MeasurementToolType.POLYLINE),
            ("Horizontal Distance", MeasurementToolType.HORIZONTAL_DISTANCE),
            ("Vertical Distance", MeasurementToolType.VERTICAL_DISTANCE),
            ("Parallel Line Distance", MeasurementToolType.PARALLEL_LINE),
            ("Three-Point Angle", MeasurementToolType.ANGLE),
            ("Rectangle", MeasurementToolType.RECTANGLE),
            ("Circle (Center-Radius)", MeasurementToolType.CIRCLE_CENTER),
            ("Three-Point Circle", MeasurementToolType.CIRCLE_THREE_POINT),
            ("Radius", MeasurementToolType.RADIUS),
            ("Diameter", MeasurementToolType.DIAMETER),
            ("Ellipse", MeasurementToolType.ELLIPSE),
            ("Polygon Area", MeasurementToolType.POLYGON),
            ("Arc", MeasurementToolType.ARC),
            ("Freehand Area", MeasurementToolType.FREEHAND_AREA),
        ]
        for label, tool_enum in tool_items:
            act = QAction(label, self)
            act.triggered.connect(
                lambda _checked=False, t=tool_enum: self.tool_selected.emit(t)
            )
            menu.addAction(act)

    def _build_tools_menu(self) -> None:
        menu = self.addMenu("&Tools")

        act_cal = QAction(get_icon("calibrate"), "Manual Reference &Calibration...", self)
        act_cal.triggered.connect(self.start_reference_line_requested.emit)
        menu.addAction(act_cal)

        act_verify = QAction("Verify Active Calibration...", self)
        act_verify.triggered.connect(self.verify_calibration_requested.emit)
        menu.addAction(act_verify)

        menu.addSeparator()

        act_detect = QAction(get_icon("detect"), "&Automatic Shape & Edge Detection...", self)
        act_detect.triggered.connect(self.auto_detection_requested.emit)
        menu.addAction(act_detect)

        act_compare = QAction(get_icon("compare"), "Image &Comparison & Alignment...", self)
        act_compare.triggered.connect(self.image_comparison_requested.emit)
        menu.addAction(act_compare)

        menu.addSeparator()

        self.act_qc_inspection = QAction("&QC Tolerance & Inspection Workspace", self)
        self.act_qc_inspection.setCheckable(True)
        self.act_qc_inspection.setChecked(False)
        self.act_qc_inspection.toggled.connect(self.qc_inspection_toggled.emit)
        menu.addAction(self.act_qc_inspection)

        menu.addSeparator()
        geom_menu = menu.addMenu("&Geometry Overlay")
        self._geometry_actions: dict[GeometryToolMode, QAction] = {}
        for mode, label in (
            (GeometryToolMode.SELECT, "Select / Edit Geometry"),
            (GeometryToolMode.POINT, "Draw Point"),
            (GeometryToolMode.LINE, "Draw Line"),
            (GeometryToolMode.CIRCLE, "Draw Circle (Center + Radius)"),
            (GeometryToolMode.RECTANGLE, "Draw Rectangle"),
        ):
            act = QAction(label, self)
            act.setCheckable(True)
            act.triggered.connect(
                lambda checked=False, m=mode: self._on_geometry_action(m, checked)
            )
            self._geometry_actions[mode] = act
            geom_menu.addAction(act)

        act_none = QAction("Deactivate Geometry Mode", self)
        act_none.triggered.connect(lambda: self._on_geometry_action(GeometryToolMode.NONE, False))
        geom_menu.addSeparator()
        geom_menu.addAction(act_none)
        geom_menu.addSeparator()
        geom_menu.addAction(self.act_geometry_undo)
        geom_menu.addAction(self.act_geometry_redo)

        # Reuse the shared View -> Geometry Inspector QAction so both menus & shortcut stay in sync
        menu.addAction(self.act_geometry_inspector)

        self.act_ortho = QAction("&Ortho Tracking", self)
        self.act_ortho.setCheckable(True)
        self.act_ortho.setChecked(False)
        self.act_ortho.setShortcut(QKeySequence("F9"))
        self.act_ortho.toggled.connect(self.ortho_toggled.emit)
        menu.addAction(self.act_ortho)

        self.act_ost = QAction("Object Snap &Tracking", self)
        self.act_ost.setCheckable(True)
        self.act_ost.setChecked(False)
        self.act_ost.setShortcut(QKeySequence("F11"))
        self.act_ost.toggled.connect(self.ost_toggled.emit)
        menu.addAction(self.act_ost)

    def _on_geometry_action(self, mode: GeometryToolMode, checked: bool) -> None:
        chosen = mode if checked else GeometryToolMode.NONE
        self.set_active_geometry_tool(chosen)
        self.geometry_tool_selected.emit(chosen)

    def set_active_geometry_tool(self, mode: GeometryToolMode) -> None:
        """Synchronize checked state of Geometry Overlay menu actions."""
        for m, act in getattr(self, "_geometry_actions", {}).items():
            act.blockSignals(True)
            act.setChecked(m == mode)
            act.blockSignals(False)

    def set_geometry_undo_redo_state(self, can_undo: bool, can_redo: bool) -> None:
        """Synchronize enabled state of shared Geometry Undo/Redo menu actions."""
        self.act_geometry_undo.setEnabled(bool(can_undo))
        self.act_geometry_redo.setEnabled(bool(can_redo))

    def _build_settings_menu(self) -> None:
        menu = self.addMenu("&Settings")

        act_profiles = QAction("Calibration Profile Manager...", self)
        act_profiles.triggered.connect(self.manage_profiles_requested.emit)
        menu.addAction(act_profiles)

        act_reset_layout = QAction("Reset Default Window Layout", self)
        act_reset_layout.triggered.connect(self.zoom_fit_requested.emit)
        menu.addAction(act_reset_layout)

    def _build_help_menu(self) -> None:
        menu = self.addMenu("&Help")

        act_about = QAction("&About MicroMeasure & Metrology Limitations...", self)
        act_about.triggered.connect(self.about_requested.emit)
        menu.addAction(act_about)
