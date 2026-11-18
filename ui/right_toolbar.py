"""Right Toolbar housing Measurement Tools, Auto Detection, Comparison, and Calibration panels."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationMode
from core.calibration.digital_reticle import DigitalReticleConfig, ReticleAlignment, ReticleType
from core.comparison.image_difference import DifferenceVisualizationMode
from core.detection.contour_detection import ContourSegmentationMode
from core.detection.edge_detection import EdgeAlgorithm
from core.detection.line_detection import HoughLineMode
from core.detection.object_detection import ObjectCountingMethod
from core.edge_detection.edge_snap_models import (
    EdgeSnapConfig,
    EdgeSnapResult,
    EdgeSnapStatus,
    GradientOperator,
)
from resources.icons.icon_factory import get_icon
from ui.widgets.calibration_panel import CalibrationMagnifierPanel


class RightToolbarPanel(QWidget):
    """Right-side multi-tab engineering tool panel modeled after ISM-PRO layout."""

    tool_selected = Signal(MeasurementToolType)
    unit_changed = Signal(str)
    decimals_changed = Signal(int)
    default_color_pick_requested = Signal()
    undo_requested = Signal()
    redo_requested = Signal()
    clear_measurements_requested = Signal()
    edge_snap_config_changed = Signal()
    calibration_snap_toggled = Signal(bool)
    accept_edge_snap_requested = Signal()
    reject_edge_snap_requested = Signal()
    calibration_profile_selected = Signal(object)
    calibration_mode_changed = Signal(str)
    start_reference_line_requested = Signal()
    target_selection_toggled = Signal(bool)
    save_calibration_requested = Signal()
    manage_profiles_requested = Signal()
    verify_calibration_requested = Signal()
    auto_detect_reference_requested = Signal()
    revalidate_calibration_requested = Signal()
    reset_calibration_requested = Signal()
    apply_working_distance_estimate_requested = Signal()
    load_multi_ref_target_requested = Signal()
    reticle_config_changed = Signal()
    run_edge_detection_requested = Signal()
    run_circle_detection_requested = Signal()
    run_line_detection_requested = Signal()
    run_contour_detection_requested = Signal()
    run_object_counting_requested = Signal()
    review_detection_candidates_requested = Signal()
    confirm_detection_candidates_requested = Signal()
    clear_detection_preview_requested = Signal()
    load_comparison_image_requested = Signal()
    generate_synthetic_comparison_requested = Signal()
    side_by_side_comparison_requested = Signal()
    overlay_comparison_requested = Signal()
    difference_comparison_requested = Signal()
    exit_comparison_requested = Signal()
    comparison_opacity_changed = Signal(int)
    difference_settings_changed = Signal()
    manual_alignment_requested = Signal()
    auto_orb_alignment_requested = Signal()
    reset_alignment_requested = Signal()
    phase_feature_requested = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(290)
        self.setMaximumWidth(520)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(False)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.tabBar().setElideMode(Qt.TextElideMode.ElideNone)
        self.tabs.tabBar().setExpanding(False)

        self._tool_button_group = QButtonGroup(self)
        self._tool_button_group.setExclusive(True)

        self.tabs.addTab(self._create_scrollable(self._build_measurement_tab()), "Measurement")
        self.tabs.addTab(self._create_scrollable(self._build_detection_tab()), "Auto Detect")
        self.tabs.addTab(self._create_scrollable(self._build_comparison_tab()), "Comparison")
        self.tabs.addTab(self._create_scrollable(self._build_calibration_tab()), "Calibration")

        layout.addWidget(self.tabs)

    @staticmethod
    def _create_scrollable(content: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.MinimumExpanding)
        scroll.setWidget(content)
        return scroll

    @staticmethod
    def _create_tab_container() -> tuple[QWidget, QVBoxLayout]:
        panel = QWidget()
        vbox = QVBoxLayout(panel)
        vbox.setContentsMargins(8, 8, 8, 8)
        vbox.setSpacing(10)
        return panel, vbox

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
    def _create_sub_form() -> QFormLayout:
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(8)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return form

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

    @staticmethod
    def _style_input(widget: QWidget) -> QWidget:
        widget.setMinimumHeight(26)
        widget.setMinimumWidth(0)
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return widget

    @staticmethod
    def _create_wrapped_label(text: str, style: str = "") -> QLabel:
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setMinimumHeight(20)
        lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        if style:
            lbl.setStyleSheet(style)
        return lbl

    # ------------------------------------------------------------------
    # Tab 1: Measurement Tools
    # ------------------------------------------------------------------

    def _build_measurement_tab(self) -> QWidget:
        panel, vbox = self._create_tab_container()

        # Basic Linear & Angular Tools
        grp_basic = self._create_group_box("Basic Measurement Tools")
        grid_basic = self._configure_group_grid(grp_basic)

        basic_specs: list[tuple[str, str, MeasurementToolType]] = [
            ("Point (X,Y)", "point", MeasurementToolType.POINT),
            ("Distance", "distance", MeasurementToolType.DISTANCE),
            ("Polyline", "polyline", MeasurementToolType.POLYLINE),
            ("Horizontal", "horizontal_distance", MeasurementToolType.HORIZONTAL_DISTANCE),
            ("Vertical", "vertical_distance", MeasurementToolType.VERTICAL_DISTANCE),
            ("Parallel Line", "parallel_line", MeasurementToolType.PARALLEL_LINE),
            ("3-Pt Angle", "angle", MeasurementToolType.ANGLE),
        ]
        for idx, (label, icon_name, tool_enum) in enumerate(basic_specs):
            btn = self._create_tool_button(label, icon_name, tool_enum)
            grid_basic.addWidget(btn, idx // 2, idx % 2)
        vbox.addWidget(grp_basic)

        # Geometric 2D Tools
        grp_geom = self._create_group_box("Geometric & Area Tools")
        grid_geom = self._configure_group_grid(grp_geom)

        geom_specs: list[tuple[str, str, MeasurementToolType]] = [
            ("Rectangle", "rectangle", MeasurementToolType.RECTANGLE),
            ("Circle (C-R)", "circle_center", MeasurementToolType.CIRCLE_CENTER),
            ("3-Pt Circle", "circle_three_point", MeasurementToolType.CIRCLE_THREE_POINT),
            ("Radius", "radius", MeasurementToolType.RADIUS),
            ("Diameter", "diameter", MeasurementToolType.DIAMETER),
            ("Ellipse", "ellipse", MeasurementToolType.ELLIPSE),
            ("Polygon", "polygon", MeasurementToolType.POLYGON),
            ("Arc", "arc", MeasurementToolType.ARC),
            ("Freehand Area", "freehand_area", MeasurementToolType.FREEHAND_AREA),
        ]
        for idx, (label, icon_name, tool_enum) in enumerate(geom_specs):
            btn = self._create_tool_button(label, icon_name, tool_enum)
            grid_geom.addWidget(btn, idx // 2, idx % 2)
        vbox.addWidget(grp_geom)

        # Overlay & Display Settings
        grp_overlay = self._create_group_box("Overlay & Display Options")
        vbox_overlay = self._configure_group_vbox(grp_overlay)
        form = self._create_sub_form()

        self.cmb_unit = self._style_combo(QComboBox())
        for unit in MeasurementUnit:
            self.cmb_unit.addItem(f"{unit.name.title()} ({unit.value})", unit.value)
        self.cmb_unit.currentIndexChanged.connect(
            lambda: self.unit_changed.emit(self.cmb_unit.currentData())
        )
        form.addRow("Display Unit:", self.cmb_unit)

        self.spn_decimals = QSpinBox()
        self._style_input(self.spn_decimals)
        self.spn_decimals.setRange(0, 5)
        self.spn_decimals.setValue(2)
        self.spn_decimals.valueChanged.connect(self.decimals_changed.emit)
        form.addRow("Precision:", self.spn_decimals)

        self.btn_default_color = self._style_button(QPushButton("Default Overlay Color..."))
        self.btn_default_color.clicked.connect(self.default_color_pick_requested.emit)
        form.addRow("Overlay Color:", self.btn_default_color)
        vbox_overlay.addLayout(form)

        row_actions = QHBoxLayout()
        row_actions.setContentsMargins(0, 0, 0, 0)
        row_actions.setSpacing(6)
        btn_undo = self._style_button(QPushButton("Undo"))
        btn_undo.clicked.connect(self.undo_requested.emit)
        btn_redo = self._style_button(QPushButton("Redo"))
        btn_redo.clicked.connect(self.redo_requested.emit)
        btn_clear = self._style_button(QPushButton(get_icon("clear"), "Clear All"))
        btn_clear.clicked.connect(self.clear_measurements_requested.emit)
        row_actions.addWidget(btn_undo)
        row_actions.addWidget(btn_redo)
        row_actions.addWidget(btn_clear)
        vbox_overlay.addLayout(row_actions)

        vbox.addWidget(grp_overlay)

        # Sub-Pixel Edge Snapping (v1.1.0)
        grp_snap = self._create_group_box("Sub-Pixel Edge Snapping")
        vbox_snap = self._configure_group_vbox(grp_snap)

        self.chk_meas_snap_enabled = QCheckBox("Enable Sub-Pixel Edge Snapping")
        self.chk_meas_snap_enabled.setMinimumHeight(22)
        self.chk_meas_snap_enabled.setChecked(False)
        self.chk_meas_snap_enabled.setToolTip(
            "Refine manually clicked measurement vertices to fractional-pixel edge coordinates"
        )
        self.chk_meas_snap_enabled.toggled.connect(lambda _: self.edge_snap_config_changed.emit())
        vbox_snap.addWidget(self.chk_meas_snap_enabled)

        form_snap = self._create_sub_form()
        self.cmb_snap_operator = self._style_combo(QComboBox())
        self.cmb_snap_operator.addItem("Scharr 3×3 (Default)", GradientOperator.SCHARR.value)
        self.cmb_snap_operator.addItem("Sobel 3×3", GradientOperator.SOBEL.value)
        self.cmb_snap_operator.currentIndexChanged.connect(
            lambda _: self.edge_snap_config_changed.emit()
        )
        form_snap.addRow("Operator:", self.cmb_snap_operator)

        self.spn_snap_radius = QSpinBox()
        self._style_input(self.spn_snap_radius)
        self.spn_snap_radius.setRange(1, 50)
        self.spn_snap_radius.setValue(5)
        self.spn_snap_radius.setSuffix(" px")
        self.spn_snap_radius.valueChanged.connect(lambda _: self.edge_snap_config_changed.emit())
        form_snap.addRow("Search Radius:", self.spn_snap_radius)

        self.spn_snap_confidence = QDoubleSpinBox()
        self._style_input(self.spn_snap_confidence)
        self.spn_snap_confidence.setRange(0.05, 0.99)
        self.spn_snap_confidence.setSingleStep(0.05)
        self.spn_snap_confidence.setDecimals(2)
        self.spn_snap_confidence.setValue(0.55)
        self.spn_snap_confidence.valueChanged.connect(lambda _: self.edge_snap_config_changed.emit())
        form_snap.addRow("Min Confidence:", self.spn_snap_confidence)
        vbox_snap.addLayout(form_snap)

        self.chk_snap_subpixel = QCheckBox("Parabolic Sub-Pixel Interpolation")
        self.chk_snap_subpixel.setMinimumHeight(22)
        self.chk_snap_subpixel.setChecked(True)
        self.chk_snap_subpixel.toggled.connect(lambda _: self.edge_snap_config_changed.emit())
        vbox_snap.addWidget(self.chk_snap_subpixel)

        self.chk_snap_preview = QCheckBox("Preview Refined Point & Search Region")
        self.chk_snap_preview.setMinimumHeight(22)
        self.chk_snap_preview.setChecked(True)
        self.chk_snap_preview.toggled.connect(lambda _: self.edge_snap_config_changed.emit())
        vbox_snap.addWidget(self.chk_snap_preview)

        self.chk_snap_hover_preview = QCheckBox("Live Hover Snap Preview (Throttled)")
        self.chk_snap_hover_preview.setMinimumHeight(22)
        self.chk_snap_hover_preview.setChecked(False)
        self.chk_snap_hover_preview.setToolTip(
            "Preview nearby candidate sub-pixel edges live while moving the cursor"
        )
        self.chk_snap_hover_preview.toggled.connect(lambda _: self.edge_snap_config_changed.emit())
        vbox_snap.addWidget(self.chk_snap_hover_preview)

        self.chk_snap_auto_accept = QCheckBox("Auto-Accept Refined Coordinate")
        self.chk_snap_auto_accept.setMinimumHeight(22)
        self.chk_snap_auto_accept.setChecked(False)
        self.chk_snap_auto_accept.toggled.connect(lambda _: self.edge_snap_config_changed.emit())
        vbox_snap.addWidget(self.chk_snap_auto_accept)

        self.lbl_snap_status = self._create_wrapped_label(
            "Edge Snap: OFF (Manual pixel coordinates)",
            style="color: #64748B; font-weight: 600;",
        )
        vbox_snap.addWidget(self.lbl_snap_status)

        row_snap_btns = QHBoxLayout()
        row_snap_btns.setContentsMargins(0, 0, 0, 0)
        row_snap_btns.setSpacing(6)
        self.btn_accept_snap = self._style_button(QPushButton("Accept Snap"))
        self.btn_accept_snap.setToolTip("Accept proposed sub-pixel refined coordinate (Enter / Space)")
        self.btn_accept_snap.setEnabled(False)
        self.btn_accept_snap.clicked.connect(self.accept_edge_snap_requested.emit)
        self.btn_reject_snap = self._style_button(QPushButton("Keep Original"))
        self.btn_reject_snap.setToolTip("Reject refined point and keep original click (Backspace)")
        self.btn_reject_snap.setEnabled(False)
        self.btn_reject_snap.clicked.connect(self.reject_edge_snap_requested.emit)
        row_snap_btns.addWidget(self.btn_accept_snap)
        row_snap_btns.addWidget(self.btn_reject_snap)
        vbox_snap.addLayout(row_snap_btns)

        vbox.addWidget(grp_snap)
        vbox.addStretch(1)
        return panel

    def clear_tool_selection(self) -> None:
        """Uncheck all measurement tool buttons when Select/Pan is chosen."""
        self._tool_button_group.setExclusive(False)
        for btn in self._tool_button_group.buttons():
            btn.setChecked(False)
        self._tool_button_group.setExclusive(True)

    def _create_tool_button(
        self,
        label: str,
        icon_name: str,
        tool_type: MeasurementToolType,
    ) -> QPushButton:
        btn = self._style_button(QPushButton(get_icon(icon_name), label))
        btn.setCheckable(True)
        btn.setToolTip(f"Select {label} measurement tool")
        self._tool_button_group.addButton(btn)
        btn.clicked.connect(lambda: self.tool_selected.emit(tool_type))
        return btn

    # ------------------------------------------------------------------
    # Tab 2: Automatic Detection
    # ------------------------------------------------------------------

    def _build_detection_tab(self) -> QWidget:
        panel, vbox = self._create_tab_container()

        # 1. Edge & Threshold Segmentation
        grp_edge = self._create_group_box("Edge & Segmentation")
        vbox_edge = self._configure_group_vbox(grp_edge)
        form_edge = self._create_sub_form()

        self.cmb_edge_algo = self._style_combo(QComboBox())
        edge_items = [
            ("Canny Edge Detector", EdgeAlgorithm.CANNY.value),
            ("Sobel Gradient", EdgeAlgorithm.SOBEL.value),
            ("Laplacian", EdgeAlgorithm.LAPLACIAN.value),
            ("Binary Threshold", EdgeAlgorithm.BINARY_THRESHOLD.value),
            ("Otsu Auto-Threshold", EdgeAlgorithm.OTSU_THRESHOLD.value),
            ("Adaptive Mean", EdgeAlgorithm.ADAPTIVE_MEAN.value),
            ("Adaptive Gaussian", EdgeAlgorithm.ADAPTIVE_GAUSSIAN.value),
        ]
        for label, val in edge_items:
            self.cmb_edge_algo.addItem(label, val)
        form_edge.addRow("Algorithm:", self.cmb_edge_algo)

        self.spn_edge_t1 = QSpinBox()
        self._style_input(self.spn_edge_t1)
        self.spn_edge_t1.setRange(0, 255)
        self.spn_edge_t1.setValue(80)
        form_edge.addRow("Low / Thresh:", self.spn_edge_t1)

        self.spn_edge_t2 = QSpinBox()
        self._style_input(self.spn_edge_t2)
        self.spn_edge_t2.setRange(0, 255)
        self.spn_edge_t2.setValue(180)
        form_edge.addRow("High Thresh:", self.spn_edge_t2)
        vbox_edge.addLayout(form_edge)

        self.chk_edge_invert = QCheckBox("Invert (Dark Foreground)")
        self.chk_edge_invert.setMinimumHeight(22)
        self.chk_edge_invert.setChecked(True)
        vbox_edge.addWidget(self.chk_edge_invert)

        self.btn_run_edge = self._style_button(
            QPushButton(get_icon("detect"), "Preview Edge / Segmentation")
        )
        self.btn_run_edge.clicked.connect(self.run_edge_detection_requested.emit)
        vbox_edge.addWidget(self.btn_run_edge)
        vbox.addWidget(grp_edge)

        # 2. Hough Circle Detection
        grp_circles = self._create_group_box("Hough Circle Detection")
        vbox_cir = self._configure_group_vbox(grp_circles)
        form_cir = self._create_sub_form()

        self.spn_cir_min_r = QSpinBox()
        self._style_input(self.spn_cir_min_r)
        self.spn_cir_min_r.setRange(1, 5000)
        self.spn_cir_min_r.setValue(12)
        self.spn_cir_min_r.setSuffix(" px")
        form_cir.addRow("Min Radius:", self.spn_cir_min_r)

        self.spn_cir_max_r = QSpinBox()
        self._style_input(self.spn_cir_max_r)
        self.spn_cir_max_r.setRange(2, 5000)
        self.spn_cir_max_r.setValue(350)
        self.spn_cir_max_r.setSuffix(" px")
        form_cir.addRow("Max Radius:", self.spn_cir_max_r)

        self.spn_cir_min_dist = QSpinBox()
        self._style_input(self.spn_cir_min_dist)
        self.spn_cir_min_dist.setRange(1, 5000)
        self.spn_cir_min_dist.setValue(40)
        self.spn_cir_min_dist.setSuffix(" px")
        form_cir.addRow("Min Center Dist:", self.spn_cir_min_dist)

        self.spn_cir_sens = QSpinBox()
        self._style_input(self.spn_cir_sens)
        self.spn_cir_sens.setRange(5, 200)
        self.spn_cir_sens.setValue(32)
        self.spn_cir_sens.setToolTip("Hough accumulator threshold (lower = more sensitive)")
        form_cir.addRow("Accum. Thresh:", self.spn_cir_sens)
        vbox_cir.addLayout(form_cir)

        self.btn_detect_circles = self._style_button(
            QPushButton(get_icon("circle_center"), "Detect Circles (Hough)")
        )
        self.btn_detect_circles.clicked.connect(self.run_circle_detection_requested.emit)
        vbox_cir.addWidget(self.btn_detect_circles)
        vbox.addWidget(grp_circles)

        # 3. Hough Line Detection
        grp_lines = self._create_group_box("Hough Line Detection")
        vbox_lin = self._configure_group_vbox(grp_lines)
        form_lin = self._create_sub_form()

        self.cmb_line_mode = self._style_combo(QComboBox())
        self.cmb_line_mode.addItem("Probabilistic (HoughLinesP)", HoughLineMode.PROBABILISTIC.value)
        self.cmb_line_mode.addItem("Standard (HoughLines)", HoughLineMode.STANDARD.value)
        form_lin.addRow("Mode:", self.cmb_line_mode)

        self.spn_line_thresh = QSpinBox()
        self._style_input(self.spn_line_thresh)
        self.spn_line_thresh.setRange(5, 500)
        self.spn_line_thresh.setValue(50)
        form_lin.addRow("Vote Threshold:", self.spn_line_thresh)

        self.spn_line_min_len = QSpinBox()
        self._style_input(self.spn_line_min_len)
        self.spn_line_min_len.setRange(5, 5000)
        self.spn_line_min_len.setValue(45)
        self.spn_line_min_len.setSuffix(" px")
        form_lin.addRow("Min Line Length:", self.spn_line_min_len)

        self.spn_line_max_gap = QSpinBox()
        self._style_input(self.spn_line_max_gap)
        self.spn_line_max_gap.setRange(0, 500)
        self.spn_line_max_gap.setValue(12)
        self.spn_line_max_gap.setSuffix(" px")
        form_lin.addRow("Max Line Gap:", self.spn_line_max_gap)
        vbox_lin.addLayout(form_lin)

        self.btn_detect_lines = self._style_button(
            QPushButton(get_icon("distance"), "Detect Straight Lines")
        )
        self.btn_detect_lines.clicked.connect(self.run_line_detection_requested.emit)
        vbox_lin.addWidget(self.btn_detect_lines)
        vbox.addWidget(grp_lines)

        # 4. Contours & Object Counting
        grp_contours = self._create_group_box("Contours & Object Counting")
        vbox_cnt = self._configure_group_vbox(grp_contours)
        form_cnt = self._create_sub_form()

        self.cmb_seg_mode = self._style_combo(QComboBox())
        self.cmb_seg_mode.addItem("Binary Threshold", ContourSegmentationMode.BINARY_THRESHOLD.value)
        self.cmb_seg_mode.addItem("Otsu Auto-Threshold", ContourSegmentationMode.OTSU_THRESHOLD.value)
        self.cmb_seg_mode.addItem("Adaptive Mean", ContourSegmentationMode.ADAPTIVE_MEAN.value)
        self.cmb_seg_mode.addItem("Adaptive Gaussian", ContourSegmentationMode.ADAPTIVE_GAUSSIAN.value)
        self.cmb_seg_mode.addItem("Canny Edge Closure", ContourSegmentationMode.CANNY_EDGES.value)
        form_cnt.addRow("Segmentation:", self.cmb_seg_mode)

        self.cmb_obj_method = self._style_combo(QComboBox())
        self.cmb_obj_method.addItem("Connected Components", ObjectCountingMethod.CONNECTED_COMPONENTS.value)
        self.cmb_obj_method.addItem("Contour Based", ObjectCountingMethod.CONTOUR_BASED.value)
        form_cnt.addRow("Count Method:", self.cmb_obj_method)

        self.spn_cnt_min_area = QDoubleSpinBox()
        self._style_input(self.spn_cnt_min_area)
        self.spn_cnt_min_area.setRange(1.0, 10_000_000.0)
        self.spn_cnt_min_area.setDecimals(1)
        self.spn_cnt_min_area.setValue(40.0)
        self.spn_cnt_min_area.setSuffix(" px²")
        form_cnt.addRow("Min Area:", self.spn_cnt_min_area)

        self.spn_cnt_max_area = QDoubleSpinBox()
        self._style_input(self.spn_cnt_max_area)
        self.spn_cnt_max_area.setRange(10.0, 50_000_000.0)
        self.spn_cnt_max_area.setDecimals(1)
        self.spn_cnt_max_area.setValue(500_000.0)
        self.spn_cnt_max_area.setSuffix(" px²")
        form_cnt.addRow("Max Area:", self.spn_cnt_max_area)

        self.spn_obj_min_ar = QDoubleSpinBox()
        self._style_input(self.spn_obj_min_ar)
        self.spn_obj_min_ar.setRange(0.01, 100.0)
        self.spn_obj_min_ar.setDecimals(2)
        self.spn_obj_min_ar.setValue(0.10)
        form_cnt.addRow("Min Aspect (W/H):", self.spn_obj_min_ar)

        self.spn_obj_max_ar = QDoubleSpinBox()
        self._style_input(self.spn_obj_max_ar)
        self.spn_obj_max_ar.setRange(0.05, 100.0)
        self.spn_obj_max_ar.setDecimals(2)
        self.spn_obj_max_ar.setValue(10.00)
        form_cnt.addRow("Max Aspect (W/H):", self.spn_obj_max_ar)
        vbox_cnt.addLayout(form_cnt)

        self.btn_detect_contours = self._style_button(
            QPushButton(get_icon("polygon"), "Extract & Filter Contours")
        )
        self.btn_detect_contours.clicked.connect(self.run_contour_detection_requested.emit)
        vbox_cnt.addWidget(self.btn_detect_contours)

        self.btn_count_objects = self._style_button(QPushButton("Count & Filter Objects"))
        self.btn_count_objects.clicked.connect(self.run_object_counting_requested.emit)
        vbox_cnt.addWidget(self.btn_count_objects)
        vbox.addWidget(grp_contours)

        # 5. Candidate Review & Confirmation
        grp_confirm = self._create_group_box("Candidate Review & Confirmation")
        vbox_conf = self._configure_group_vbox(grp_confirm)
        self.lbl_detection_summary = self._create_wrapped_label(
            "No active detection candidates.",
            style="color: #0284C7; font-weight: 600;",
        )
        vbox_conf.addWidget(self.lbl_detection_summary)

        self.btn_review_candidates = self._style_button(
            QPushButton("Review & Filter Candidates...")
        )
        self.btn_review_candidates.clicked.connect(self.review_detection_candidates_requested.emit)
        vbox_conf.addWidget(self.btn_review_candidates)

        self.btn_confirm_candidates = self._style_button(
            QPushButton("Confirm Selected → Measurements")
        )
        self.btn_confirm_candidates.setObjectName("primaryActionButton")
        self.btn_confirm_candidates.clicked.connect(self.confirm_detection_candidates_requested.emit)
        vbox_conf.addWidget(self.btn_confirm_candidates)

        self.btn_clear_detection = self._style_button(
            QPushButton(get_icon("clear"), "Clear Detection Preview")
        )
        self.btn_clear_detection.clicked.connect(self.clear_detection_preview_requested.emit)
        vbox_conf.addWidget(self.btn_clear_detection)
        vbox.addWidget(grp_confirm)

        vbox.addStretch(1)
        return panel

    # ------------------------------------------------------------------
    # Tab 3: Image Comparison
    # ------------------------------------------------------------------

    def _build_comparison_tab(self) -> QWidget:
        panel, vbox = self._create_tab_container()

        # 1. Comparison Image B Source
        grp_source = self._create_group_box("Comparison Target (Image B)")
        vbox_src = self._configure_group_vbox(grp_source)
        self.lbl_comp_source = self._create_wrapped_label(
            "Image B: Not Loaded",
            style="color: #0284C7; font-weight: 600;",
        )
        vbox_src.addWidget(self.lbl_comp_source)

        self.btn_load_comp = self._style_button(
            QPushButton(get_icon("open"), "Load Comparison Image B...")
        )
        self.btn_load_comp.setObjectName("primaryActionButton")
        self.btn_load_comp.clicked.connect(self.load_comparison_image_requested.emit)
        vbox_src.addWidget(self.btn_load_comp)

        self.btn_synth_comp = self._style_button(
            QPushButton("Generate Shifted / Defect Test Image B")
        )
        self.btn_synth_comp.setToolTip(
            "Generate a synthetic shifted & rotated inspection sample from Reference Image A for testing"
        )
        self.btn_synth_comp.clicked.connect(self.generate_synthetic_comparison_requested.emit)
        vbox_src.addWidget(self.btn_synth_comp)
        vbox.addWidget(grp_source)

        # 2. Comparison Mode & Parameters
        grp_mode = self._create_group_box("Comparison Visualization Mode")
        vbox_mode = self._configure_group_vbox(grp_mode)

        self.btn_comp_side = self._style_button(
            QPushButton(get_icon("compare"), "Side-by-Side Synchronized View")
        )
        self.btn_comp_side.clicked.connect(self.side_by_side_comparison_requested.emit)
        self.btn_comp_overlay = self._style_button(QPushButton("Alpha Overlay Blend Mode"))
        self.btn_comp_overlay.clicked.connect(self.overlay_comparison_requested.emit)
        self.btn_comp_diff = self._style_button(QPushButton("Pixel Difference Heatmap"))
        self.btn_comp_diff.clicked.connect(self.difference_comparison_requested.emit)
        self.btn_comp_exit = self._style_button(
            QPushButton(get_icon("clear"), "Exit Comparison View")
        )
        self.btn_comp_exit.clicked.connect(self.exit_comparison_requested.emit)

        vbox_mode.addWidget(self.btn_comp_side)
        vbox_mode.addWidget(self.btn_comp_overlay)
        vbox_mode.addWidget(self.btn_comp_diff)
        vbox_mode.addWidget(self.btn_comp_exit)

        opacity_box = QVBoxLayout()
        opacity_box.setContentsMargins(0, 2, 0, 2)
        opacity_box.setSpacing(2)
        self.lbl_comp_opacity = QLabel("Overlay Opacity (50%):")
        self.lbl_comp_opacity.setMinimumHeight(20)
        self.lbl_comp_opacity.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
        )
        self.sld_comp_opacity = QSlider(Qt.Orientation.Horizontal)
        self.sld_comp_opacity.setMinimumHeight(22)
        self.sld_comp_opacity.setRange(0, 100)
        self.sld_comp_opacity.setValue(50)
        self.sld_comp_opacity.valueChanged.connect(self._on_opacity_slider_changed)
        opacity_box.addWidget(self.lbl_comp_opacity)
        opacity_box.addWidget(self.sld_comp_opacity)
        vbox_mode.addLayout(opacity_box)

        form_diff = self._create_sub_form()
        self.cmb_diff_mode = self._style_combo(QComboBox())
        self.cmb_diff_mode.addItem(
            "Threshold Highlight", DifferenceVisualizationMode.THRESHOLD_HIGHLIGHT.value
        )
        self.cmb_diff_mode.addItem("Jet Color Heatmap", DifferenceVisualizationMode.HEATMAP.value)
        self.cmb_diff_mode.addItem(
            "Absolute Grayscale", DifferenceVisualizationMode.ABSOLUTE_GRAY.value
        )
        self.cmb_diff_mode.currentIndexChanged.connect(
            lambda _: self.difference_settings_changed.emit()
        )
        form_diff.addRow("Diff Style:", self.cmb_diff_mode)

        self.spn_diff_thresh = QSpinBox()
        self._style_input(self.spn_diff_thresh)
        self.spn_diff_thresh.setRange(1, 255)
        self.spn_diff_thresh.setValue(25)
        self.spn_diff_thresh.valueChanged.connect(
            lambda _: self.difference_settings_changed.emit()
        )
        form_diff.addRow("Diff Thresh:", self.spn_diff_thresh)
        vbox_mode.addLayout(form_diff)

        self.lbl_diff_metrics = self._create_wrapped_label("Difference Metrics: —")
        vbox_mode.addWidget(self.lbl_diff_metrics)
        vbox.addWidget(grp_mode)

        # 3. Registration & Alignment
        grp_align = self._create_group_box("Image Registration & Alignment")
        vbox_align = self._configure_group_vbox(grp_align)
        self.lbl_align_status = self._create_wrapped_label(
            "Alignment Status: Unaligned (Raw Coordinates)"
        )
        self.btn_manual_align = self._style_button(
            QPushButton("Manual Offset / Rotation Alignment...")
        )
        self.btn_manual_align.clicked.connect(self.manual_alignment_requested.emit)
        self.btn_auto_align = self._style_button(
            QPushButton("Feature-Based ORB Registration")
        )
        self.btn_auto_align.clicked.connect(self.auto_orb_alignment_requested.emit)
        self.btn_reset_align = self._style_button(QPushButton("Reset Alignment to Raw"))
        self.btn_reset_align.clicked.connect(self.reset_alignment_requested.emit)

        vbox_align.addWidget(self.lbl_align_status)
        vbox_align.addWidget(self.btn_manual_align)
        vbox_align.addWidget(self.btn_auto_align)
        vbox_align.addWidget(self.btn_reset_align)
        vbox.addWidget(grp_align)

        vbox.addStretch(1)
        return panel

    def _on_opacity_slider_changed(self, value: int) -> None:
        self.lbl_comp_opacity.setText(f"Overlay Opacity ({value}%):")
        self.comparison_opacity_changed.emit(value)

    # ------------------------------------------------------------------
    # Tab 4: Calibration
    # ------------------------------------------------------------------

    def _build_calibration_tab(self) -> QWidget:
        panel, vbox = self._create_tab_container()

        # 1. Calibration Magnifier & Cursor Tracking Panel (Reference UI)
        self.calibration_magnifier_panel = CalibrationMagnifierPanel()
        self.calibration_magnifier_panel.target_mode_toggled.connect(
            self.target_selection_toggled.emit
        )
        vbox.addWidget(self.calibration_magnifier_panel)

        # 2. Active Calibration Profile & Mode
        grp_active = self._create_group_box("Active Calibration Profile")
        vbox_active = self._configure_group_vbox(grp_active)
        form_active = self._create_sub_form()

        self.cmb_cal_mode = self._style_combo(QComboBox())
        self.cmb_cal_mode.addItem("Hybrid (Profile + Live Ref)", CalibrationMode.HYBRID.value)
        self.cmb_cal_mode.addItem("Manual 2-Point Reference", CalibrationMode.MANUAL.value)
        self.cmb_cal_mode.addItem("Automatic Reference Detection", CalibrationMode.AUTOMATIC.value)
        self.cmb_cal_mode.addItem("Saved Profile / WD Curve", CalibrationMode.PROFILE.value)
        self.cmb_cal_mode.currentIndexChanged.connect(
            lambda: self.calibration_mode_changed.emit(str(self.cmb_cal_mode.currentData() or "HYBRID"))
        )
        form_active.addRow("Cal Mode:", self.cmb_cal_mode)

        self.cmb_cal_profile = self._style_combo(QComboBox())
        self.cmb_cal_profile.addItem("Uncalibrated (Pixel Mode Only)", None)
        self.cmb_cal_profile.currentIndexChanged.connect(
            lambda: self.calibration_profile_selected.emit(self.cmb_cal_profile.currentData())
        )
        form_active.addRow("Profile:", self.cmb_cal_profile)
        vbox_active.addLayout(form_active)

        self.lbl_cal_factor = self._create_wrapped_label(
            "Scale Factor: — (Requires Reference Calibration)"
        )
        vbox_active.addWidget(self.lbl_cal_factor)

        self.lbl_cal_xy_scale = self._create_wrapped_label(
            "X / Y Scale: —"
        )
        vbox_active.addWidget(self.lbl_cal_xy_scale)

        self.lbl_cal_quality = self._create_wrapped_label(
            "Quality / Refs: —"
        )
        vbox_active.addWidget(self.lbl_cal_quality)

        self.lbl_cal_validity = self._create_wrapped_label(
            "Status: Uncalibrated (Pixel coordinates only)",
            style="color: #B45309; font-weight: 600;",
        )
        vbox_active.addWidget(self.lbl_cal_validity)

        row_profile_btns = QHBoxLayout()
        row_profile_btns.setContentsMargins(0, 0, 0, 0)
        row_profile_btns.setSpacing(6)
        self.btn_manage_profiles = self._style_button(QPushButton("Manage Profiles..."))
        self.btn_manage_profiles.clicked.connect(self.manage_profiles_requested.emit)
        self.btn_verify_cal = self._style_button(QPushButton("Verify Calibration..."))
        self.btn_verify_cal.clicked.connect(self.verify_calibration_requested.emit)
        row_profile_btns.addWidget(self.btn_manage_profiles)
        row_profile_btns.addWidget(self.btn_verify_cal)
        vbox_active.addLayout(row_profile_btns)

        row_status_btns = QHBoxLayout()
        row_status_btns.setContentsMargins(0, 0, 0, 0)
        row_status_btns.setSpacing(6)
        self.btn_revalidate_cal = self._style_button(QPushButton("Revalidate"))
        self.btn_revalidate_cal.setToolTip("Confirm or revalidate active calibration against current optical context")
        self.btn_revalidate_cal.clicked.connect(self.revalidate_calibration_requested.emit)
        self.btn_reset_cal = self._style_button(QPushButton("Reset Calibration"))
        self.btn_reset_cal.setToolTip("Reset active calibration to Uncalibrated (Pixel Mode Only)")
        self.btn_reset_cal.clicked.connect(self.reset_calibration_requested.emit)
        row_status_btns.addWidget(self.btn_revalidate_cal)
        row_status_btns.addWidget(self.btn_reset_cal)
        vbox_active.addLayout(row_status_btns)
        vbox.addWidget(grp_active)

        # 3. Manual Reference Calibration
        grp_manual = self._create_group_box("Manual Reference Calibration")
        vbox_cal = self._configure_group_vbox(grp_manual)

        self.chk_cal_snap_enabled = QCheckBox("Enable Sub-Pixel Edge Snapping (Calibration)")
        self.chk_cal_snap_enabled.setMinimumHeight(22)
        self.chk_cal_snap_enabled.setChecked(False)
        self.chk_cal_snap_enabled.setToolTip(
            "Independently enable sub-pixel edge snapping when selecting manual calibration reference points"
        )
        self.chk_cal_snap_enabled.toggled.connect(self.calibration_snap_toggled.emit)
        vbox_cal.addWidget(self.chk_cal_snap_enabled)

        self.btn_draw_ref = self._style_button(
            QPushButton(get_icon("calibrate"), "1. Draw Reference Line on Image")
        )
        self.btn_draw_ref.setObjectName("primaryActionButton")
        self.btn_draw_ref.setToolTip(
            "Click or drag a 2-point reference line along a known physical standard on the viewport"
        )
        self.btn_draw_ref.clicked.connect(self.start_reference_line_requested.emit)
        vbox_cal.addWidget(self.btn_draw_ref)

        form_cal = self._create_sub_form()
        self.txt_cal_name = QLineEdit()
        self._style_input(self.txt_cal_name)
        self.txt_cal_name.setPlaceholderText("e.g., 4x Objective @ 1280x800")
        form_cal.addRow("Profile Name:", self.txt_cal_name)

        self.txt_cal_mag = QLineEdit()
        self._style_input(self.txt_cal_mag)
        self.txt_cal_mag.setPlaceholderText("Optional (e.g., 4x, 10x, 50x)")
        form_cal.addRow("Magnification:", self.txt_cal_mag)

        self.spn_working_distance_mm = QDoubleSpinBox()
        self._style_input(self.spn_working_distance_mm)
        self.spn_working_distance_mm.setRange(0.0, 500.0)
        self.spn_working_distance_mm.setDecimals(2)
        self.spn_working_distance_mm.setValue(0.0)
        self.spn_working_distance_mm.setSpecialValueText("Not Set")
        self.spn_working_distance_mm.setSuffix(" mm (User)")
        self.spn_working_distance_mm.setToolTip(
            "Optional user-entered working distance (mm) from lens to specimen"
        )
        form_cal.addRow("Working Dist:", self.spn_working_distance_mm)

        self.spn_pixel_dist = QDoubleSpinBox()
        self._style_input(self.spn_pixel_dist)
        self.spn_pixel_dist.setRange(0.0, 1000000.0)
        self.spn_pixel_dist.setDecimals(4)
        self.spn_pixel_dist.setValue(0.0)
        self.spn_pixel_dist.setSuffix(" px")
        self.spn_pixel_dist.valueChanged.connect(self._on_pixel_dist_changed)
        form_cal.addRow("Measured Pixels:", self.spn_pixel_dist)

        self.spn_ref_len = QDoubleSpinBox()
        self._style_input(self.spn_ref_len)
        self.spn_ref_len.setRange(0.0001, 1000000.0)
        self.spn_ref_len.setDecimals(4)
        self.spn_ref_len.setValue(1.0000)
        self.spn_ref_len.valueChanged.connect(self._on_ref_len_changed)
        form_cal.addRow("Known Length:", self.spn_ref_len)

        # Bidirectional sync between CalibrationMagnifierPanel and Manual Reference Calibration fields
        self.calibration_magnifier_panel.scale_value_changed.connect(
            self._on_magnifier_scale_changed
        )
        self.calibration_magnifier_panel.measured_pixels_changed.connect(
            self._on_magnifier_pixels_changed
        )

        self.cmb_cal_unit = self._style_combo(QComboBox())
        for u in (
            MeasurementUnit.MILLIMETER,
            MeasurementUnit.MICROMETER,
            MeasurementUnit.CENTIMETER,
            MeasurementUnit.INCH,
            MeasurementUnit.MIL,
        ):
            self.cmb_cal_unit.addItem(f"{u.name.title()} ({u.value})", u.value)
        self.cmb_cal_unit.currentIndexChanged.connect(self._update_calibration_preview_label)
        form_cal.addRow("Physical Unit:", self.cmb_cal_unit)
        vbox_cal.addLayout(form_cal)

        self.lbl_live_scale_preview = self._create_wrapped_label(
            "Preview: Draw reference line or enter pixel distance",
            style="color: #0284C7; font-weight: 600;",
        )
        vbox_cal.addWidget(self.lbl_live_scale_preview)

        self.btn_save_cal = self._style_button(
            QPushButton("2. Create & Save Calibration Profile")
        )
        self.btn_save_cal.setObjectName("primaryActionButton")
        self.btn_save_cal.clicked.connect(self.save_calibration_requested.emit)
        vbox_cal.addWidget(self.btn_save_cal)

        vbox.addWidget(grp_manual)

        # 4. Multi-Reference Detection & Working Distance Curve
        grp_multiref = self._create_group_box("Multi-Reference & WD Estimation")
        vbox_mref = self._configure_group_vbox(grp_multiref)
        form_mref = self._create_sub_form()

        self.spn_ref_pitch_um = QDoubleSpinBox()
        self._style_input(self.spn_ref_pitch_um)
        self.spn_ref_pitch_um.setRange(1.0, 100000.0)
        self.spn_ref_pitch_um.setDecimals(2)
        self.spn_ref_pitch_um.setValue(100.0)
        self.spn_ref_pitch_um.setSuffix(" µm")
        self.spn_ref_pitch_um.setToolTip("Known physical spacing between reference ticks or grid dots (µm)")
        form_mref.addRow("Ref Pitch:", self.spn_ref_pitch_um)
        vbox_mref.addLayout(form_mref)

        self.btn_auto_detect_ref = self._style_button(
            QPushButton(get_icon("detect"), "Detect Multi-Reference Markings")
        )
        self.btn_auto_detect_ref.setObjectName("primaryActionButton")
        self.btn_auto_detect_ref.clicked.connect(self.auto_detect_reference_requested.emit)
        vbox_mref.addWidget(self.btn_auto_detect_ref)

        self.btn_load_multi_ref_target = self._style_button(
            QPushButton("Load Multi-Reference Test Slide")
        )
        self.btn_load_multi_ref_target.setToolTip(
            "Load a synthetic 2D calibration grid + horizontal/vertical micrometer slide for multi-reference calibration"
        )
        self.btn_load_multi_ref_target.clicked.connect(self.load_multi_ref_target_requested.emit)
        vbox_mref.addWidget(self.btn_load_multi_ref_target)

        self.lbl_wd_expected_scale = self._create_wrapped_label(
            "WD Curve: Add >=2 profiles with Working Dist to interpolate"
        )
        vbox_mref.addWidget(self.lbl_wd_expected_scale)

        self.btn_apply_wd_estimate = self._style_button(
            QPushButton("Estimate Scale from WD Curve")
        )
        self.btn_apply_wd_estimate.setToolTip(
            "Interpolate scale (µm/px) at the user-entered Working Distance using validated calibration points"
        )
        self.btn_apply_wd_estimate.clicked.connect(self.apply_working_distance_estimate_requested.emit)
        vbox_mref.addWidget(self.btn_apply_wd_estimate)
        vbox.addWidget(grp_multiref)

        # 5. Digital Reticle Overlay
        grp_reticle = self._create_group_box("Digital Reticle Overlay")
        vbox_ret = self._configure_group_vbox(grp_reticle)

        self.chk_reticle_enabled = QCheckBox("Enable Digital Reticle Overlay")
        self.chk_reticle_enabled.setMinimumHeight(22)
        self.chk_reticle_enabled.setChecked(False)
        self.chk_reticle_enabled.toggled.connect(lambda _: self.reticle_config_changed.emit())
        vbox_ret.addWidget(self.chk_reticle_enabled)

        form_ret = self._create_sub_form()
        self.cmb_reticle_type = self._style_combo(QComboBox())
        self.cmb_reticle_type.addItem("Full Measurement Reticle", ReticleType.FULL_RETICLE.value)
        self.cmb_reticle_type.addItem("Center Crosshair", ReticleType.CROSSHAIR.value)
        self.cmb_reticle_type.addItem("Horizontal Scale Ruler", ReticleType.HORIZONTAL_RULER.value)
        self.cmb_reticle_type.addItem("Vertical Scale Ruler", ReticleType.VERTICAL_RULER.value)
        self.cmb_reticle_type.addItem("2D Cartesian Grid", ReticleType.CARTESIAN_GRID.value)
        self.cmb_reticle_type.currentIndexChanged.connect(lambda _: self.reticle_config_changed.emit())
        form_ret.addRow("Reticle Type:", self.cmb_reticle_type)

        self.cmb_reticle_unit = self._style_combo(QComboBox())
        self.cmb_reticle_unit.addItem("Micrometer (µm)", "µm")
        self.cmb_reticle_unit.addItem("Millimeter (mm)", "mm")
        self.cmb_reticle_unit.currentIndexChanged.connect(lambda _: self.reticle_config_changed.emit())
        form_ret.addRow("Reticle Unit:", self.cmb_reticle_unit)

        self.spn_reticle_major = QDoubleSpinBox()
        self._style_input(self.spn_reticle_major)
        self.spn_reticle_major.setRange(0.01, 100000.0)
        self.spn_reticle_major.setDecimals(2)
        self.spn_reticle_major.setValue(100.0)
        self.spn_reticle_major.valueChanged.connect(lambda _: self.reticle_config_changed.emit())
        form_ret.addRow("Major Div:", self.spn_reticle_major)

        self.spn_reticle_minor = QDoubleSpinBox()
        self._style_input(self.spn_reticle_minor)
        self.spn_reticle_minor.setRange(0.001, 50000.0)
        self.spn_reticle_minor.setDecimals(2)
        self.spn_reticle_minor.setValue(10.0)
        self.spn_reticle_minor.valueChanged.connect(lambda _: self.reticle_config_changed.emit())
        form_ret.addRow("Minor Div:", self.spn_reticle_minor)

        self.spn_reticle_thickness = QDoubleSpinBox()
        self._style_input(self.spn_reticle_thickness)
        self.spn_reticle_thickness.setRange(0.5, 6.0)
        self.spn_reticle_thickness.setSingleStep(0.2)
        self.spn_reticle_thickness.setDecimals(1)
        self.spn_reticle_thickness.setValue(1.2)
        self.spn_reticle_thickness.setSuffix(" px")
        self.spn_reticle_thickness.valueChanged.connect(lambda _: self.reticle_config_changed.emit())
        form_ret.addRow("Line Width:", self.spn_reticle_thickness)

        self.spn_reticle_opacity = QSpinBox()
        self._style_input(self.spn_reticle_opacity)
        self.spn_reticle_opacity.setRange(10, 100)
        self.spn_reticle_opacity.setValue(82)
        self.spn_reticle_opacity.setSuffix(" %")
        self.spn_reticle_opacity.valueChanged.connect(lambda _: self.reticle_config_changed.emit())
        form_ret.addRow("Opacity:", self.spn_reticle_opacity)

        self.spn_reticle_rotation = QDoubleSpinBox()
        self._style_input(self.spn_reticle_rotation)
        self.spn_reticle_rotation.setRange(-180.0, 180.0)
        self.spn_reticle_rotation.setDecimals(1)
        self.spn_reticle_rotation.setValue(0.0)
        self.spn_reticle_rotation.setSuffix(" °")
        self.spn_reticle_rotation.valueChanged.connect(lambda _: self.reticle_config_changed.emit())
        form_ret.addRow("Rotation:", self.spn_reticle_rotation)

        self.spn_reticle_offset_x = QDoubleSpinBox()
        self._style_input(self.spn_reticle_offset_x)
        self.spn_reticle_offset_x.setRange(-5000.0, 5000.0)
        self.spn_reticle_offset_x.setDecimals(1)
        self.spn_reticle_offset_x.setValue(0.0)
        self.spn_reticle_offset_x.setSuffix(" px")
        self.spn_reticle_offset_x.valueChanged.connect(lambda _: self.reticle_config_changed.emit())
        form_ret.addRow("Offset X:", self.spn_reticle_offset_x)

        self.spn_reticle_offset_y = QDoubleSpinBox()
        self._style_input(self.spn_reticle_offset_y)
        self.spn_reticle_offset_y.setRange(-5000.0, 5000.0)
        self.spn_reticle_offset_y.setDecimals(1)
        self.spn_reticle_offset_y.setValue(0.0)
        self.spn_reticle_offset_y.setSuffix(" px")
        self.spn_reticle_offset_y.valueChanged.connect(lambda _: self.reticle_config_changed.emit())
        form_ret.addRow("Offset Y:", self.spn_reticle_offset_y)

        self.cmb_reticle_alignment = self._style_combo(QComboBox())
        self.cmb_reticle_alignment.addItem("Image Coordinates", ReticleAlignment.IMAGE.value)
        self.cmb_reticle_alignment.addItem("Screen Coordinates", ReticleAlignment.SCREEN.value)
        self.cmb_reticle_alignment.currentIndexChanged.connect(lambda _: self.reticle_config_changed.emit())
        form_ret.addRow("Alignment:", self.cmb_reticle_alignment)
        vbox_ret.addLayout(form_ret)

        self.chk_reticle_labels = QCheckBox("Show Division Labels")
        self.chk_reticle_labels.setMinimumHeight(22)
        self.chk_reticle_labels.setChecked(True)
        self.chk_reticle_labels.toggled.connect(lambda _: self.reticle_config_changed.emit())
        vbox_ret.addWidget(self.chk_reticle_labels)

        self.chk_reticle_minor_ticks = QCheckBox("Show Minor Sub-Divisions")
        self.chk_reticle_minor_ticks.setMinimumHeight(22)
        self.chk_reticle_minor_ticks.setChecked(True)
        self.chk_reticle_minor_ticks.toggled.connect(lambda _: self.reticle_config_changed.emit())
        vbox_ret.addWidget(self.chk_reticle_minor_ticks)
        vbox.addWidget(grp_reticle)

        vbox.addStretch(1)
        return panel

    def _on_pixel_dist_changed(self, value: float) -> None:
        self.calibration_magnifier_panel.set_measured_pixels_value(value)
        self._update_calibration_preview_label()

    def _on_ref_len_changed(self, value: float) -> None:
        self.calibration_magnifier_panel.set_scale_value(value)
        self._update_calibration_preview_label()

    def _on_magnifier_scale_changed(self, value: float) -> None:
        self.spn_ref_len.blockSignals(True)
        self.spn_ref_len.setValue(max(0.0001, float(value)))
        self.spn_ref_len.blockSignals(False)
        self._update_calibration_preview_label()

    def _on_magnifier_pixels_changed(self, value: float) -> None:
        self.spn_pixel_dist.blockSignals(True)
        self.spn_pixel_dist.setValue(max(0.0, float(value)))
        self.spn_pixel_dist.blockSignals(False)
        self._update_calibration_preview_label()

    def _update_calibration_preview_label(self) -> None:
        px = self.spn_pixel_dist.value()
        ref = self.spn_ref_len.value()
        unit_str = str(self.cmb_cal_unit.currentData() or "mm")
        if px <= 0.0:
            self.lbl_live_scale_preview.setText("Preview: Draw reference line or enter pixel distance")
        else:
            scale = ref / px
            self.lbl_live_scale_preview.setText(
                f"Preview Scale: {scale:.6f} {unit_str}/px ({px / ref:.2f} px/{unit_str})"
            )

    def populate_calibration_profiles(
        self,
        profiles: list[tuple[str, str]],
        active_profile_id: str | None,
    ) -> None:
        """Populate the calibration profile selector without emitting spurious signals."""
        self.cmb_cal_profile.blockSignals(True)
        self.cmb_cal_profile.clear()
        self.cmb_cal_profile.addItem("Uncalibrated (Pixel Mode Only)", None)
        selected_idx = 0
        for idx, (pid, label) in enumerate(profiles, start=1):
            self.cmb_cal_profile.addItem(label, pid)
            if pid == active_profile_id:
                selected_idx = idx
        self.cmb_cal_profile.setCurrentIndex(selected_idx)
        self.cmb_cal_profile.blockSignals(False)

    def set_display_unit_selection(self, unit: MeasurementUnit | str) -> None:
        """Synchronize the Display Unit combo box without firing unit_changed."""
        unit_val = unit.value if isinstance(unit, MeasurementUnit) else str(unit)
        self.cmb_unit.blockSignals(True)
        for i in range(self.cmb_unit.count()):
            if self.cmb_unit.itemData(i) == unit_val:
                self.cmb_unit.setCurrentIndex(i)
                break
        self.cmb_unit.blockSignals(False)

    def read_reticle_config(self) -> DigitalReticleConfig:
        """Read current DigitalReticleConfig from the Digital Reticle Overlay controls."""
        try:
            rtype = ReticleType(str(self.cmb_reticle_type.currentData() or "FULL_RETICLE"))
        except ValueError:
            rtype = ReticleType.FULL_RETICLE
        try:
            align = ReticleAlignment(str(self.cmb_reticle_alignment.currentData() or "IMAGE"))
        except ValueError:
            align = ReticleAlignment.IMAGE
        return DigitalReticleConfig(
            enabled=self.chk_reticle_enabled.isChecked(),
            reticle_type=rtype,
            unit=str(self.cmb_reticle_unit.currentData() or "µm"),
            major_division=float(self.spn_reticle_major.value()),
            minor_division=float(self.spn_reticle_minor.value()),
            line_thickness=float(self.spn_reticle_thickness.value()),
            opacity=float(self.spn_reticle_opacity.value()) / 100.0,
            rotation_deg=float(self.spn_reticle_rotation.value()),
            offset_x_px=float(self.spn_reticle_offset_x.value()),
            offset_y_px=float(self.spn_reticle_offset_y.value()),
            show_labels=self.chk_reticle_labels.isChecked(),
            show_minor_ticks=self.chk_reticle_minor_ticks.isChecked(),
            alignment=align,
        )

    def apply_reticle_config(self, cfg: DigitalReticleConfig) -> None:
        """Populate Digital Reticle Overlay controls without firing reticle_config_changed."""
        widgets = (
            self.chk_reticle_enabled,
            self.cmb_reticle_type,
            self.cmb_reticle_unit,
            self.spn_reticle_major,
            self.spn_reticle_minor,
            self.spn_reticle_thickness,
            self.spn_reticle_opacity,
            self.spn_reticle_rotation,
            self.spn_reticle_offset_x,
            self.spn_reticle_offset_y,
            self.cmb_reticle_alignment,
            self.chk_reticle_labels,
            self.chk_reticle_minor_ticks,
        )
        for w in widgets:
            w.blockSignals(True)
        try:
            self.chk_reticle_enabled.setChecked(bool(cfg.enabled))
            for i in range(self.cmb_reticle_type.count()):
                if self.cmb_reticle_type.itemData(i) == cfg.reticle_type.value:
                    self.cmb_reticle_type.setCurrentIndex(i)
                    break
            for i in range(self.cmb_reticle_unit.count()):
                if self.cmb_reticle_unit.itemData(i) == cfg.unit:
                    self.cmb_reticle_unit.setCurrentIndex(i)
                    break
            self.spn_reticle_major.setValue(float(cfg.major_division))
            self.spn_reticle_minor.setValue(float(cfg.minor_division))
            self.spn_reticle_thickness.setValue(float(cfg.line_thickness))
            self.spn_reticle_opacity.setValue(int(round(float(cfg.opacity) * 100.0)))
            self.spn_reticle_rotation.setValue(float(cfg.rotation_deg))
            self.spn_reticle_offset_x.setValue(float(cfg.offset_x_px))
            self.spn_reticle_offset_y.setValue(float(cfg.offset_y_px))
            for i in range(self.cmb_reticle_alignment.count()):
                if self.cmb_reticle_alignment.itemData(i) == cfg.alignment.value:
                    self.cmb_reticle_alignment.setCurrentIndex(i)
                    break
            self.chk_reticle_labels.setChecked(bool(cfg.show_labels))
            self.chk_reticle_minor_ticks.setChecked(bool(cfg.show_minor_ticks))
        finally:
            for w in widgets:
                w.blockSignals(False)

    def read_edge_snap_config(self) -> EdgeSnapConfig:
        """Read current EdgeSnapConfig from the Sub-Pixel Edge Snapping controls."""
        try:
            op = GradientOperator(str(self.cmb_snap_operator.currentData() or "scharr"))
        except ValueError:
            op = GradientOperator.SCHARR
        return EdgeSnapConfig(
            enabled=self.chk_meas_snap_enabled.isChecked(),
            operator=op,
            search_radius_px=int(self.spn_snap_radius.value()),
            subpixel_interpolation=self.chk_snap_subpixel.isChecked(),
            min_confidence=float(self.spn_snap_confidence.value()),
            preview_enabled=self.chk_snap_preview.isChecked(),
            auto_accept=self.chk_snap_auto_accept.isChecked(),
            hover_preview=self.chk_snap_hover_preview.isChecked(),
        )

    def apply_edge_snap_config(
        self,
        cfg: EdgeSnapConfig,
        *,
        calibration_enabled: bool | None = None,
    ) -> None:
        """Populate Sub-Pixel Edge Snapping controls without emitting spurious signals."""
        widgets = (
            self.chk_meas_snap_enabled,
            self.cmb_snap_operator,
            self.spn_snap_radius,
            self.spn_snap_confidence,
            self.chk_snap_subpixel,
            self.chk_snap_preview,
            self.chk_snap_hover_preview,
            self.chk_snap_auto_accept,
            self.chk_cal_snap_enabled,
        )
        for w in widgets:
            w.blockSignals(True)
        try:
            self.chk_meas_snap_enabled.setChecked(bool(cfg.enabled))
            for i in range(self.cmb_snap_operator.count()):
                if self.cmb_snap_operator.itemData(i) == cfg.operator.value:
                    self.cmb_snap_operator.setCurrentIndex(i)
                    break
            self.spn_snap_radius.setValue(int(cfg.search_radius_px))
            self.spn_snap_confidence.setValue(float(cfg.min_confidence))
            self.chk_snap_subpixel.setChecked(bool(cfg.subpixel_interpolation))
            self.chk_snap_preview.setChecked(bool(cfg.preview_enabled))
            self.chk_snap_hover_preview.setChecked(bool(cfg.hover_preview))
            self.chk_snap_auto_accept.setChecked(bool(cfg.auto_accept))
            if calibration_enabled is not None:
                self.chk_cal_snap_enabled.setChecked(bool(calibration_enabled))
        finally:
            for w in widgets:
                w.blockSignals(False)

    def update_edge_snap_status(
        self,
        result: EdgeSnapResult | None,
        *,
        enabled: bool,
        is_pending: bool = False,
    ) -> None:
        """Update the Sub-Pixel Edge Snapping status label and Accept/Reject button state."""
        self.btn_accept_snap.setEnabled(bool(is_pending and result is not None and result.is_success))
        self.btn_reject_snap.setEnabled(bool(is_pending and result is not None))

        if not enabled:
            self.lbl_snap_status.setText("Edge Snap: OFF (Manual pixel coordinates)")
            self.lbl_snap_status.setStyleSheet("color: #64748B; font-weight: 600;")
            return

        if result is None:
            self.lbl_snap_status.setText("Edge Snap: Ready — Click boundary on image")
            self.lbl_snap_status.setStyleSheet("color: #0284C7; font-weight: 600;")
            return

        if result.status == EdgeSnapStatus.SUCCESS:
            action_tag = "Pending Accept/Reject" if is_pending else "Accepted"
            self.lbl_snap_status.setText(
                f"✓ {action_tag}: ({result.refined_point.x:.3f}, {result.refined_point.y:.3f}) "
                f"| Conf: {result.confidence * 100.0:.0f}% | Δ={result.search_distance_px:.2f} px"
            )
            self.lbl_snap_status.setStyleSheet("color: #15803D; font-weight: 600;")
        else:
            self.lbl_snap_status.setText(
                f"⚠ {result.status.value}: Preserved ({result.original_point.x:.2f}, "
                f"{result.original_point.y:.2f}) | {result.rejection_reason}"
            )
            self.lbl_snap_status.setStyleSheet("color: #D97706; font-weight: 600;")
