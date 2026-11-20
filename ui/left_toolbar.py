"""Left Toolbar providing quick access to Camera, Viewport Navigation, and Image Operations."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from app.constants import CameraState, MeasurementToolType
from core.camera.camera_device import COMMON_MICROSCOPE_RESOLUTIONS, CameraDeviceInfo
from core.camera.camera_settings import CameraBackend
from core.drafting_assistance.ortho_settings import OrthoSettings
from core.drafting_assistance.snap_models import SnapMode
from core.drafting_assistance.snap_settings import SnapSettings
from core.drafting_assistance.tracking_settings import TrackingSettings
from core.imaging.image_processor import ImageProcessingParameters
from resources.icons.icon_factory import get_icon
from ui.geometry_overlay_renderer import GeometryToolMode


class LeftToolbarPanel(QWidget):
    """Compact left-hand operational toolbar modeled on INSIZE ISM-PRO workflow."""

    # Camera signals (Phase 2)
    detect_cameras_requested = Signal()
    connect_camera_requested = Signal(int, str, int, int, float)
    disconnect_camera_requested = Signal()
    start_stream_requested = Signal()
    stop_stream_requested = Signal()
    capture_snapshot_requested = Signal()
    resolution_change_requested = Signal(int, int)
    fps_change_requested = Signal(float)
    camera_settings_requested = Signal()

    # Viewport & Navigation signals
    tool_selected = Signal(MeasurementToolType)
    geometry_tool_selected = Signal(object)
    geometry_inspector_toggled = Signal(bool)
    osnap_settings_changed = Signal(object)
    ortho_settings_changed = Signal(object)
    ost_settings_changed = Signal(object)
    zoom_in_requested = Signal()
    zoom_out_requested = Signal()
    zoom_fit_requested = Signal()
    zoom_100_requested = Signal()
    crosshair_toggled = Signal(bool)
    grid_toggled = Signal(bool)
    rulers_toggled = Signal(bool)

    # Image Management & Non-Destructive Processing signals (Phase 3)
    open_image_requested = Signal()
    save_image_requested = Signal()
    save_image_as_requested = Signal()
    load_reticle_requested = Signal()
    clear_viewport_requested = Signal()
    crop_requested = Signal()
    rotate_cw_requested = Signal()
    rotate_ccw_requested = Signal()
    rotate_180_requested = Signal()
    flip_h_requested = Signal()
    flip_v_requested = Signal()
    brightness_changed = Signal(float)
    contrast_changed = Signal(float)
    sharpen_changed = Signal(float)
    grayscale_toggled = Signal(bool)
    reset_image_requested = Signal()

    phase_feature_requested = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(250)
        self.setMaximumWidth(420)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self._is_connected: bool = False
        self._is_streaming: bool = False
        self._updating_osnap_ui: bool = False
        self._osnap_settings: SnapSettings = SnapSettings()
        self._updating_ortho_ui: bool = False
        self._ortho_settings: OrthoSettings = OrthoSettings()
        self._updating_ost_ui: bool = False
        self._tracking_settings: TrackingSettings = TrackingSettings()

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        container = QWidget()
        container.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.MinimumExpanding)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        layout.addWidget(self._build_camera_group())
        layout.addWidget(self._build_viewport_group())
        layout.addWidget(self._build_geometry_overlay_group())
        layout.addWidget(self._build_image_ops_group())
        layout.addWidget(self._build_image_adjustments_group())
        layout.addStretch(1)

        self.scroll_area.setWidget(container)
        outer_layout.addWidget(self.scroll_area)

    @staticmethod
    def _create_group_box(title: str) -> QGroupBox:
        group = QGroupBox(title)
        group.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        return group

    @staticmethod
    def _configure_group_vbox(group: QGroupBox) -> QVBoxLayout:
        vbox = QVBoxLayout(group)
        vbox.setContentsMargins(10, 14, 10, 10)
        vbox.setSpacing(8)
        return vbox

    @staticmethod
    def _configure_group_grid(group: QGroupBox) -> QGridLayout:
        grid = QGridLayout(group)
        grid.setContentsMargins(10, 14, 10, 10)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        return grid

    @staticmethod
    def _style_button(btn: QPushButton) -> QPushButton:
        btn.setMinimumHeight(28)
        btn.setMinimumWidth(0)
        btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return btn

    @staticmethod
    def _style_combo(cmb: QComboBox) -> QComboBox:
        cmb.setMinimumHeight(26)
        cmb.setMinimumContentsLength(8)
        cmb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        cmb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return cmb

    def _build_camera_group(self) -> QGroupBox:
        group = self._create_group_box("USB Camera Control")
        vbox = self._configure_group_vbox(group)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(8)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.cmb_camera = self._style_combo(QComboBox())
        self.cmb_camera.addItem("Camera #0 (Default)", 0)
        self.cmb_camera.currentIndexChanged.connect(self._on_device_selection_changed)
        form.addRow("Device:", self.cmb_camera)

        self.cmb_backend = self._style_combo(QComboBox())
        for backend in CameraBackend:
            self.cmb_backend.addItem(backend.value, backend.value)
        self.cmb_backend.setCurrentText(CameraBackend.DIRECTSHOW.value)
        form.addRow("Backend:", self.cmb_backend)

        self.cmb_resolution = self._style_combo(QComboBox())
        for w, h in COMMON_MICROSCOPE_RESOLUTIONS:
            self.cmb_resolution.addItem(f"{w} × {h}", (w, h))
        self.cmb_resolution.setCurrentIndex(3)  # 1280 x 720 default
        self.cmb_resolution.currentIndexChanged.connect(self._on_resolution_combo_changed)
        form.addRow("Resolution:", self.cmb_resolution)

        self.spn_fps = QSpinBox()
        self.spn_fps.setMinimumHeight(26)
        self.spn_fps.setMinimumWidth(0)
        self.spn_fps.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.spn_fps.setRange(1, 120)
        self.spn_fps.setValue(30)
        self.spn_fps.setSuffix(" FPS")
        self.spn_fps.valueChanged.connect(lambda v: self.fps_change_requested.emit(float(v)))
        form.addRow("Frame Rate:", self.spn_fps)

        vbox.addLayout(form)

        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(6)
        self.btn_detect = self._style_button(QPushButton(get_icon("camera"), "Detect"))
        self.btn_detect.setToolTip("Scan for connected USB Microscope Cameras (F5)")
        self.btn_detect.clicked.connect(self.detect_cameras_requested.emit)

        self.btn_connect = self._style_button(QPushButton("Connect"))
        self.btn_connect.setToolTip("Connect or disconnect the selected USB camera")
        self.btn_connect.clicked.connect(self._on_connect_clicked)
        row1.addWidget(self.btn_detect)
        row1.addWidget(self.btn_connect)
        vbox.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(6)
        self.btn_live = self._style_button(QPushButton(get_icon("stream_start"), "Start Live"))
        self.btn_live.setEnabled(False)
        self.btn_live.setToolTip("Start or stop real-time video streaming (F6/F7)")
        self.btn_live.clicked.connect(self._on_live_clicked)

        self.btn_snap = self._style_button(QPushButton(get_icon("snapshot"), "Capture"))
        self.btn_snap.setObjectName("primaryActionButton")
        self.btn_snap.setEnabled(False)
        self.btn_snap.setToolTip("Capture high-resolution snapshot from camera (F8)")
        self.btn_snap.clicked.connect(self.capture_snapshot_requested.emit)
        row2.addWidget(self.btn_live)
        row2.addWidget(self.btn_snap)
        vbox.addLayout(row2)

        self.btn_hw_settings = self._style_button(QPushButton("Hardware Exposure / Focus..."))
        self.btn_hw_settings.setToolTip("Configure Brightness, Contrast, Exposure, Gain, Focus, WB")
        self.btn_hw_settings.clicked.connect(self.camera_settings_requested.emit)
        vbox.addWidget(self.btn_hw_settings)

        return group

    def _build_viewport_group(self) -> QGroupBox:
        group = self._create_group_box("Viewport & Navigation")
        grid = self._configure_group_grid(group)

        self.btn_select = self._style_button(QPushButton(get_icon("select"), "Select"))
        self.btn_select.setCheckable(True)
        self.btn_select.setChecked(True)
        self.btn_select.setToolTip("Select / Inspect Mode (Shortcut: V)")
        self.btn_select.clicked.connect(lambda: self._on_cursor_mode(MeasurementToolType.SELECT))

        self.btn_pan = self._style_button(QPushButton(get_icon("pan"), "Pan"))
        self.btn_pan.setCheckable(True)
        self.btn_pan.setToolTip("Pan Viewport Mode (Shortcut: H or Middle Mouse Drag)")
        self.btn_pan.clicked.connect(lambda: self._on_cursor_mode(MeasurementToolType.PAN))

        grid.addWidget(self.btn_select, 0, 0)
        grid.addWidget(self.btn_pan, 0, 1)

        btn_zin = self._style_button(QPushButton(get_icon("zoom_in"), "Zoom In"))
        btn_zin.setToolTip("Zoom In 25% (Ctrl++)")
        btn_zin.clicked.connect(self.zoom_in_requested.emit)

        btn_zout = self._style_button(QPushButton(get_icon("zoom_out"), "Zoom Out"))
        btn_zout.setToolTip("Zoom Out 20% (Ctrl+-)")
        btn_zout.clicked.connect(self.zoom_out_requested.emit)

        grid.addWidget(btn_zin, 1, 0)
        grid.addWidget(btn_zout, 1, 1)

        btn_fit = self._style_button(QPushButton(get_icon("zoom_fit"), "Fit View"))
        btn_fit.setToolTip("Fit Image to Viewport (Ctrl+0)")
        btn_fit.clicked.connect(self.zoom_fit_requested.emit)

        btn_100 = self._style_button(QPushButton(get_icon("zoom_100"), "1:1 Pixel"))
        btn_100.setToolTip("Actual Pixel Size 100% (Ctrl+1)")
        btn_100.clicked.connect(self.zoom_100_requested.emit)

        grid.addWidget(btn_fit, 2, 0)
        grid.addWidget(btn_100, 2, 1)

        self.btn_crosshair = self._style_button(QPushButton(get_icon("crosshair"), "Crosshair"))
        self.btn_crosshair.setCheckable(True)
        self.btn_crosshair.setChecked(True)
        self.btn_crosshair.setToolTip("Toggle Viewport Crosshair & Coordinate Readout")
        self.btn_crosshair.toggled.connect(self.crosshair_toggled.emit)

        self.btn_grid = self._style_button(QPushButton(get_icon("grid"), "Grid"))
        self.btn_grid.setCheckable(True)
        self.btn_grid.setChecked(False)
        self.btn_grid.setToolTip("Toggle Image-Space Pixel Grid")
        self.btn_grid.toggled.connect(self.grid_toggled.emit)

        grid.addWidget(self.btn_crosshair, 3, 0)
        grid.addWidget(self.btn_grid, 3, 1)

        self.btn_rulers = self._style_button(QPushButton("Toggle Coordinate Rulers"))
        self.btn_rulers.setCheckable(True)
        self.btn_rulers.setChecked(True)
        self.btn_rulers.toggled.connect(self.rulers_toggled.emit)
        grid.addWidget(self.btn_rulers, 4, 0, 1, 2)

        return group

    def _build_geometry_overlay_group(self) -> QFrame:
        panel = QFrame()
        panel.setFrameShape(QFrame.Shape.StyledPanel)
        panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        vbox = QVBoxLayout(panel)
        vbox.setContentsMargins(10, 8, 10, 10)
        vbox.setSpacing(6)

        hdr = QLabel("Geometry Overlay")
        hdr.setStyleSheet("font-weight: 600; color: #D0D7DE;")
        vbox.addWidget(hdr)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        vbox.addLayout(grid)

        self._geometry_buttons: dict[GeometryToolMode, QPushButton] = {}

        specs = [
            (GeometryToolMode.SELECT, "Select", 0, 0),
            (GeometryToolMode.POINT, "Point", 0, 1),
            (GeometryToolMode.LINE, "Line", 1, 0),
            (GeometryToolMode.CIRCLE, "Circle", 1, 1),
            (GeometryToolMode.RECTANGLE, "Rectangle", 2, 0),
        ]
        for mode, label, row, col in specs:
            btn = self._style_button(QPushButton(label))
            btn.setCheckable(True)
            btn.setToolTip(f"Geometry Overlay: {label}")
            btn.clicked.connect(
                lambda checked=False, m=mode: self._on_geometry_btn_clicked(m, checked)
            )
            self._geometry_buttons[mode] = btn
            grid.addWidget(btn, row, col)

        self.btn_geometry_inspector = self._style_button(QPushButton("Exact Dimensions"))
        self.btn_geometry_inspector.setCheckable(True)
        self.btn_geometry_inspector.setChecked(False)
        self.btn_geometry_inspector.setToolTip(
            "Open Geometry Inspector for exact numeric dimensions, refinement, appearance, "
            "and reference dimensions (Ctrl+Shift+G)"
        )
        self.btn_geometry_inspector.toggled.connect(self.geometry_inspector_toggled.emit)
        grid.addWidget(self.btn_geometry_inspector, 2, 1)

        osnap_row = QHBoxLayout()
        osnap_row.setContentsMargins(0, 4, 0, 0)
        osnap_row.setSpacing(6)

        self.btn_osnap_toggle = self._style_button(QPushButton("OSNAP: ON"))
        self.btn_osnap_toggle.setCheckable(True)
        self.btn_osnap_toggle.setChecked(True)
        self.btn_osnap_toggle.setToolTip(
            "Toggle CAD Object Snap (Endpoint, Midpoint, Center, Intersection, etc.). "
            "Independent from Sub-Pixel Edge Snapping."
        )
        self.btn_osnap_toggle.toggled.connect(self._on_osnap_global_toggled)

        self.btn_osnap_modes = QToolButton()
        self.btn_osnap_modes.setText("Modes ▾")
        self.btn_osnap_modes.setMinimumHeight(28)
        self.btn_osnap_modes.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_osnap_modes.setToolTip("Configure individual OSNAP modes and tolerance")

        self.osnap_menu = QMenu(self.btn_osnap_modes)
        popup_widget = QWidget(self.osnap_menu)
        popup_layout = QVBoxLayout(popup_widget)
        popup_layout.setContentsMargins(10, 8, 10, 8)
        popup_layout.setSpacing(4)

        self._osnap_mode_checkboxes: dict[SnapMode, QCheckBox] = {}
        mode_labels = [
            (SnapMode.ENDPOINT, "Endpoint"),
            (SnapMode.MIDPOINT, "Midpoint"),
            (SnapMode.CENTER, "Center"),
            (SnapMode.QUADRANT, "Quadrant"),
            (SnapMode.INTERSECTION, "Intersection"),
            (SnapMode.PERPENDICULAR, "Perpendicular"),
            (SnapMode.TANGENT, "Tangent"),
            (SnapMode.NEAREST, "Nearest"),
        ]
        for mode, title in mode_labels:
            chk = QCheckBox(title, popup_widget)
            chk.setChecked(True)
            chk.toggled.connect(self._on_osnap_controls_changed)
            self._osnap_mode_checkboxes[mode] = chk
            popup_layout.addWidget(chk)

        tol_row = QHBoxLayout()
        tol_row.setContentsMargins(0, 4, 0, 0)
        tol_row.addWidget(QLabel("Tolerance:", popup_widget))
        self.spn_osnap_tolerance = QDoubleSpinBox(popup_widget)
        self.spn_osnap_tolerance.setRange(2.0, 30.0)
        self.spn_osnap_tolerance.setDecimals(1)
        self.spn_osnap_tolerance.setSingleStep(1.0)
        self.spn_osnap_tolerance.setSuffix(" px")
        self.spn_osnap_tolerance.setValue(8.0)
        self.spn_osnap_tolerance.setKeyboardTracking(False)
        self.spn_osnap_tolerance.valueChanged.connect(self._on_osnap_controls_changed)
        tol_row.addWidget(self.spn_osnap_tolerance)
        popup_layout.addLayout(tol_row)

        self.btn_osnap_reset = QPushButton("Reset Defaults", popup_widget)
        self.btn_osnap_reset.clicked.connect(self._on_osnap_reset_clicked)
        popup_layout.addWidget(self.btn_osnap_reset)

        menu_action = QWidgetAction(self.osnap_menu)
        menu_action.setDefaultWidget(popup_widget)
        self.osnap_menu.addAction(menu_action)
        self.btn_osnap_modes.setMenu(self.osnap_menu)

        osnap_row.addWidget(self.btn_osnap_toggle, 1)
        osnap_row.addWidget(self.btn_osnap_modes)
        vbox.addLayout(osnap_row)

        self.btn_ortho_toggle = self._style_button(QPushButton("ORTHO: OFF"))
        self.btn_ortho_toggle.setCheckable(True)
        self.btn_ortho_toggle.setChecked(False)
        self.btn_ortho_toggle.setToolTip(
            "Toggle Ortho Tracking (F9): constrain Line/Circle radius direction horizontally or vertically"
        )
        self.btn_ortho_toggle.toggled.connect(self._on_ortho_toggled)

        self.btn_ost_toggle = self._style_button(QPushButton("OST: OFF"))
        self.btn_ost_toggle.setCheckable(True)
        self.btn_ost_toggle.setChecked(False)
        self.btn_ost_toggle.setToolTip(
            "Toggle Object Snap Tracking (F11): acquire temporary alignment guides from existing geometry"
        )
        self.btn_ost_toggle.toggled.connect(self._on_ost_toggled)

        track_row = QHBoxLayout()
        track_row.setContentsMargins(0, 0, 0, 0)
        track_row.setSpacing(6)
        track_row.addWidget(self.btn_ortho_toggle, 1)
        track_row.addWidget(self.btn_ost_toggle, 1)
        vbox.addLayout(track_row)

        return panel

    def _on_ost_toggled(self, checked: bool) -> None:
        if self._updating_ost_ui:
            return
        self.btn_ost_toggle.setText("OST: ON" if checked else "OST: OFF")
        new_settings = TrackingSettings(
            enabled=bool(checked),
            acquisition_tolerance_px=self._tracking_settings.acquisition_tolerance_px,
            tracking_tolerance_px=self._tracking_settings.tracking_tolerance_px,
            dwell_ms=self._tracking_settings.dwell_ms,
            max_references=self._tracking_settings.max_references,
        )
        if new_settings == self._tracking_settings:
            return
        self._tracking_settings = new_settings
        self.ost_settings_changed.emit(new_settings)

    def apply_tracking_settings(self, settings: TrackingSettings) -> None:
        """Synchronize OST UI toggle with an authoritative TrackingSettings object."""
        self._updating_ost_ui = True
        try:
            self._tracking_settings = settings
            self.btn_ost_toggle.setChecked(bool(settings.enabled))
            self.btn_ost_toggle.setText("OST: ON" if settings.enabled else "OST: OFF")
        finally:
            self._updating_ost_ui = False

    def _on_ortho_toggled(self, checked: bool) -> None:
        if self._updating_ortho_ui:
            return
        self.btn_ortho_toggle.setText("ORTHO: ON" if checked else "ORTHO: OFF")
        new_settings = OrthoSettings(
            enabled=bool(checked),
            show_guide_line=self._ortho_settings.show_guide_line,
        )
        if new_settings == self._ortho_settings:
            return
        self._ortho_settings = new_settings
        self.ortho_settings_changed.emit(new_settings)

    def apply_ortho_settings(self, settings: OrthoSettings) -> None:
        """Synchronize Ortho UI toggle with an authoritative OrthoSettings object."""
        self._updating_ortho_ui = True
        try:
            self._ortho_settings = settings
            self.btn_ortho_toggle.setChecked(bool(settings.enabled))
            self.btn_ortho_toggle.setText("ORTHO: ON" if settings.enabled else "ORTHO: OFF")
        finally:
            self._updating_ortho_ui = False

    def _on_osnap_global_toggled(self, checked: bool) -> None:
        if self._updating_osnap_ui:
            return
        self.btn_osnap_toggle.setText("OSNAP: ON" if checked else "OSNAP: OFF")
        self._sync_osnap_mode_widgets_enabled(checked)
        self._emit_osnap_settings()

    def _on_osnap_controls_changed(self, *_args: object) -> None:
        if self._updating_osnap_ui:
            return
        self._emit_osnap_settings()

    def _on_osnap_reset_clicked(self) -> None:
        defaults = SnapSettings()
        self.apply_osnap_settings(defaults)
        self.osnap_settings_changed.emit(defaults)

    def _sync_osnap_mode_widgets_enabled(self, global_enabled: bool) -> None:
        for chk in self._osnap_mode_checkboxes.values():
            chk.setEnabled(global_enabled)
        self.spn_osnap_tolerance.setEnabled(global_enabled)

    def _emit_osnap_settings(self) -> None:
        new_settings = SnapSettings(
            enabled=bool(self.btn_osnap_toggle.isChecked()),
            enabled_modes={
                mode: bool(chk.isChecked())
                for mode, chk in self._osnap_mode_checkboxes.items()
            },
            tolerance_px=float(self.spn_osnap_tolerance.value()),
            priority_order=self._osnap_settings.priority_order,
            exclude_locked=self._osnap_settings.exclude_locked,
        )
        if new_settings == self._osnap_settings:
            return
        self._osnap_settings = new_settings
        self.osnap_settings_changed.emit(new_settings)

    def apply_osnap_settings(self, settings: SnapSettings) -> None:
        """Synchronize OSNAP UI controls with an authoritative SnapSettings object."""
        self._updating_osnap_ui = True
        try:
            self._osnap_settings = settings
            self.btn_osnap_toggle.setChecked(bool(settings.enabled))
            self.btn_osnap_toggle.setText("OSNAP: ON" if settings.enabled else "OSNAP: OFF")
            for mode, chk in self._osnap_mode_checkboxes.items():
                chk.setChecked(bool(settings.enabled_modes.get(mode, True)))
            self.spn_osnap_tolerance.setValue(float(settings.tolerance_px))
            self._sync_osnap_mode_widgets_enabled(bool(settings.enabled))
        finally:
            self._updating_osnap_ui = False

    def _on_geometry_btn_clicked(self, mode: GeometryToolMode, checked: bool) -> None:
        chosen = mode if checked else GeometryToolMode.NONE
        self.set_active_geometry_tool(chosen)
        self.geometry_tool_selected.emit(chosen)

    def set_active_geometry_tool(self, mode: GeometryToolMode) -> None:
        """Highlight the active Geometry Overlay button without re-emitting signals."""
        for m, btn in getattr(self, "_geometry_buttons", {}).items():
            btn.blockSignals(True)
            btn.setChecked(m == mode)
            btn.blockSignals(False)

    def _build_image_ops_group(self) -> QGroupBox:
        group = self._create_group_box("Image File & Geometry")
        vbox = self._configure_group_vbox(group)

        row_io = QHBoxLayout()
        row_io.setContentsMargins(0, 0, 0, 0)
        row_io.setSpacing(6)
        self.btn_open = self._style_button(QPushButton(get_icon("open"), "Open..."))
        self.btn_open.setToolTip("Open Microscope Image (JPG, PNG, BMP, TIFF) [Ctrl+O]")
        self.btn_open.clicked.connect(self.open_image_requested.emit)

        self.btn_save = self._style_button(QPushButton(get_icon("save"), "Save"))
        self.btn_save.setToolTip("Save Active Image [Ctrl+S]")
        self.btn_save.clicked.connect(self.save_image_requested.emit)
        row_io.addWidget(self.btn_open)
        row_io.addWidget(self.btn_save)
        vbox.addLayout(row_io)

        self.btn_save_as = self._style_button(QPushButton(get_icon("save"), "Save Image As..."))
        self.btn_save_as.setToolTip("Save Processed or Original Image to a new file [Ctrl+Shift+S]")
        self.btn_save_as.clicked.connect(self.save_image_as_requested.emit)
        vbox.addWidget(self.btn_save_as)

        grid_tf = QGridLayout()
        grid_tf.setContentsMargins(0, 0, 0, 0)
        grid_tf.setHorizontalSpacing(6)
        grid_tf.setVerticalSpacing(6)
        grid_tf.setColumnStretch(0, 1)
        grid_tf.setColumnStretch(1, 1)

        self.btn_crop = self._style_button(QPushButton(get_icon("crop"), "Crop..."))
        self.btn_crop.setToolTip("Crop Image Region (Non-Destructive)")
        self.btn_crop.clicked.connect(self.crop_requested.emit)

        self.btn_rot_cw = self._style_button(QPushButton(get_icon("rotate"), "Rot 90° CW"))
        self.btn_rot_cw.setToolTip("Rotate 90° Clockwise")
        self.btn_rot_cw.clicked.connect(self.rotate_cw_requested.emit)

        self.btn_rot_ccw = self._style_button(QPushButton(get_icon("rotate"), "Rot 90° CCW"))
        self.btn_rot_ccw.setToolTip("Rotate 90° Counter-Clockwise")
        self.btn_rot_ccw.clicked.connect(self.rotate_ccw_requested.emit)

        self.btn_rot_180 = self._style_button(QPushButton(get_icon("rotate"), "Rot 180°"))
        self.btn_rot_180.setToolTip("Rotate 180°")
        self.btn_rot_180.clicked.connect(self.rotate_180_requested.emit)

        self.btn_fh = self._style_button(QPushButton(get_icon("flip_h"), "Flip Horiz"))
        self.btn_fh.setToolTip("Flip Image Horizontally")
        self.btn_fh.clicked.connect(self.flip_h_requested.emit)

        self.btn_fv = self._style_button(QPushButton(get_icon("flip_v"), "Flip Vert"))
        self.btn_fv.setToolTip("Flip Image Vertically")
        self.btn_fv.clicked.connect(self.flip_v_requested.emit)

        grid_tf.addWidget(self.btn_crop, 0, 0)
        grid_tf.addWidget(self.btn_rot_cw, 0, 1)
        grid_tf.addWidget(self.btn_rot_ccw, 1, 0)
        grid_tf.addWidget(self.btn_rot_180, 1, 1)
        grid_tf.addWidget(self.btn_fh, 2, 0)
        grid_tf.addWidget(self.btn_fv, 2, 1)
        vbox.addLayout(grid_tf)

        btn_reticle = self._style_button(QPushButton(get_icon("calibrate"), "Load Test Reticle"))
        btn_reticle.setToolTip("Load Synthetic Stage Micrometer & Fiducial Target into Viewport")
        btn_reticle.clicked.connect(self.load_reticle_requested.emit)
        vbox.addWidget(btn_reticle)

        btn_clear_img = self._style_button(QPushButton(get_icon("clear"), "Unload Viewport Image"))
        btn_clear_img.setToolTip("Clear the active image from the viewport")
        btn_clear_img.clicked.connect(self.clear_viewport_requested.emit)
        vbox.addWidget(btn_clear_img)

        return group

    def _build_image_adjustments_group(self) -> QGroupBox:
        group = self._create_group_box("Image Enhancement")
        vbox = self._configure_group_vbox(group)

        # Brightness slider group
        b_box = QVBoxLayout()
        b_box.setContentsMargins(0, 0, 0, 0)
        b_box.setSpacing(2)
        self.lbl_brightness = QLabel("Brightness: 0")
        self.lbl_brightness.setMinimumHeight(20)
        self.lbl_brightness.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.sld_brightness = QSlider(Qt.Orientation.Horizontal)
        self.sld_brightness.setMinimumHeight(22)
        self.sld_brightness.setRange(-100, 100)
        self.sld_brightness.setValue(0)
        self.sld_brightness.valueChanged.connect(self._on_brightness_slider)
        b_box.addWidget(self.lbl_brightness)
        b_box.addWidget(self.sld_brightness)
        vbox.addLayout(b_box)

        # Contrast slider group
        c_box = QVBoxLayout()
        c_box.setContentsMargins(0, 0, 0, 0)
        c_box.setSpacing(2)
        self.lbl_contrast = QLabel("Contrast: 1.00×")
        self.lbl_contrast.setMinimumHeight(20)
        self.lbl_contrast.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.sld_contrast = QSlider(Qt.Orientation.Horizontal)
        self.sld_contrast.setMinimumHeight(22)
        self.sld_contrast.setRange(20, 300)  # Maps to 0.20 .. 3.00
        self.sld_contrast.setValue(100)
        self.sld_contrast.valueChanged.connect(self._on_contrast_slider)
        c_box.addWidget(self.lbl_contrast)
        c_box.addWidget(self.sld_contrast)
        vbox.addLayout(c_box)

        # Sharpening slider group
        s_box = QVBoxLayout()
        s_box.setContentsMargins(0, 0, 0, 0)
        s_box.setSpacing(2)
        self.lbl_sharpen = QLabel("Sharpening: 0.00")
        self.lbl_sharpen.setMinimumHeight(20)
        self.lbl_sharpen.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.sld_sharpen = QSlider(Qt.Orientation.Horizontal)
        self.sld_sharpen.setMinimumHeight(22)
        self.sld_sharpen.setRange(0, 200)  # Maps to 0.00 .. 2.00
        self.sld_sharpen.setValue(0)
        self.sld_sharpen.valueChanged.connect(self._on_sharpen_slider)
        s_box.addWidget(self.lbl_sharpen)
        s_box.addWidget(self.sld_sharpen)
        vbox.addLayout(s_box)

        self.chk_grayscale = QCheckBox("Grayscale Conversion")
        self.chk_grayscale.setMinimumHeight(22)
        self.chk_grayscale.toggled.connect(self.grayscale_toggled.emit)
        vbox.addWidget(self.chk_grayscale)

        self.btn_reset_image = self._style_button(QPushButton("Reset Image to Original"))
        self.btn_reset_image.setToolTip(
            "Discard all crop, rotation, flip, and enhancement adjustments and restore the original image"
        )
        self.btn_reset_image.clicked.connect(self.reset_image_requested.emit)
        vbox.addWidget(self.btn_reset_image)

        return group

    def sync_processing_controls(self, params: ImageProcessingParameters) -> None:
        """Synchronize enhancement sliders/checkbox with ImageProcessingParameters without re-emitting."""
        self.sld_brightness.blockSignals(True)
        self.sld_brightness.setValue(int(round(params.brightness)))
        self.lbl_brightness.setText(f"Brightness: {int(round(params.brightness)):+d}")
        self.sld_brightness.blockSignals(False)

        self.sld_contrast.blockSignals(True)
        self.sld_contrast.setValue(int(round(params.contrast * 100.0)))
        self.lbl_contrast.setText(f"Contrast: {params.contrast:.2f}×")
        self.sld_contrast.blockSignals(False)

        self.sld_sharpen.blockSignals(True)
        self.sld_sharpen.setValue(int(round(params.sharpen_strength * 100.0)))
        self.lbl_sharpen.setText(f"Sharpening: {params.sharpen_strength:.2f}")
        self.sld_sharpen.blockSignals(False)

        self.chk_grayscale.blockSignals(True)
        self.chk_grayscale.setChecked(params.grayscale)
        self.chk_grayscale.blockSignals(False)

    def _on_brightness_slider(self, value: int) -> None:
        self.lbl_brightness.setText(f"Brightness: {value:+d}")
        self.brightness_changed.emit(float(value))

    def _on_contrast_slider(self, value: int) -> None:
        contrast = value / 100.0
        self.lbl_contrast.setText(f"Contrast: {contrast:.2f}×")
        self.contrast_changed.emit(contrast)

    def _on_sharpen_slider(self, value: int) -> None:
        strength = value / 100.0
        self.lbl_sharpen.setText(f"Sharpening: {strength:.2f}")
        self.sharpen_changed.emit(strength)

    def populate_camera_devices(self, devices: list[CameraDeviceInfo]) -> None:
        """Update the camera selector combo box with discovered USB devices."""
        self.cmb_camera.blockSignals(True)
        self.cmb_camera.clear()
        if not devices:
            self.cmb_camera.addItem("No USB Camera Detected (Try #0)", 0)
        else:
            for dev in devices:
                res_str = f"{dev.default_resolution[0]}×{dev.default_resolution[1]}"
                self.cmb_camera.addItem(f"#{dev.device_index}: {dev.name} ({res_str})", dev.device_index)
        self.cmb_camera.blockSignals(False)

    def sync_camera_state(self, state: CameraState) -> None:
        """Synchronize button labels and enabled states with CameraManager state."""
        self._is_connected = state in (CameraState.CONNECTED, CameraState.STREAMING)
        self._is_streaming = state == CameraState.STREAMING

        if self._is_connected:
            self.btn_connect.setText("Disconnect")
            self.btn_live.setEnabled(True)
            self.btn_snap.setEnabled(True)
        else:
            self.btn_connect.setText("Connect")
            self.btn_live.setEnabled(False)
            self.btn_snap.setEnabled(False)

        if self._is_streaming:
            self.btn_live.setText("Stop Live")
            self.btn_live.setIcon(get_icon("stream_stop"))
        else:
            self.btn_live.setText("Start Live")
            self.btn_live.setIcon(get_icon("stream_start"))

    def set_displayed_resolution(self, width: int, height: int) -> None:
        """Select or add the active camera's negotiated resolution in the combo box."""
        self.cmb_resolution.blockSignals(True)
        target = (width, height)
        found = False
        for i in range(self.cmb_resolution.count()):
            if self.cmb_resolution.itemData(i) == target:
                self.cmb_resolution.setCurrentIndex(i)
                found = True
                break
        if not found and width > 0 and height > 0:
            self.cmb_resolution.insertItem(0, f"{width} × {height}", target)
            self.cmb_resolution.setCurrentIndex(0)
        self.cmb_resolution.blockSignals(False)

    def selected_camera_parameters(self) -> tuple[int, str, int, int, float]:
        """Return (device_index, backend_str, width, height, fps) currently selected in UI."""
        idx_data = self.cmb_camera.currentData()
        dev_index = int(idx_data) if idx_data is not None else 0
        backend_str = str(self.cmb_backend.currentData() or CameraBackend.DIRECTSHOW.value)
        res_data = self.cmb_resolution.currentData()
        w, h = res_data if isinstance(res_data, tuple) else (1280, 720)
        fps = float(self.spn_fps.value())
        return (dev_index, backend_str, int(w), int(h), fps)

    def _on_connect_clicked(self) -> None:
        if self._is_connected:
            self.disconnect_camera_requested.emit()
        else:
            dev_idx, backend_str, w, h, fps = self.selected_camera_parameters()
            self.connect_camera_requested.emit(dev_idx, backend_str, w, h, fps)

    def _on_live_clicked(self) -> None:
        if self._is_streaming:
            self.stop_stream_requested.emit()
        else:
            self.start_stream_requested.emit()

    def _on_device_selection_changed(self) -> None:
        if self._is_connected:
            dev_idx, backend_str, w, h, fps = self.selected_camera_parameters()
            self.connect_camera_requested.emit(dev_idx, backend_str, w, h, fps)

    def _on_resolution_combo_changed(self) -> None:
        if self._is_connected:
            res_data = self.cmb_resolution.currentData()
            if isinstance(res_data, tuple):
                self.resolution_change_requested.emit(int(res_data[0]), int(res_data[1]))

    def _on_cursor_mode(self, mode: MeasurementToolType) -> None:
        self.btn_select.setChecked(mode == MeasurementToolType.SELECT)
        self.btn_pan.setChecked(mode == MeasurementToolType.PAN)
        self.tool_selected.emit(mode)

    def set_geometry_inspector_visible(self, visible: bool) -> None:
        """Synchronize the Exact Dimensions / Geometry Inspector toggle without signal loops."""
        self.btn_geometry_inspector.blockSignals(True)
        self.btn_geometry_inspector.setChecked(bool(visible))
        self.btn_geometry_inspector.blockSignals(False)
