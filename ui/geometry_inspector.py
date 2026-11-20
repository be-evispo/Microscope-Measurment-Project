"""Dockable Geometry Inspector Panel for MicroMeasure v1.3.0.

Displays object properties for 0/1/multi-selected geometries, compatible
derived dimension creation controls, and the Derived Dimensions table.
All state mutations and calculations remain delegated to GeometryController.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
import math
from typing import Any, Sequence

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.constants import MeasurementUnit
from core.drafting_assistance.ortho_models import DraftingPointResolution, WinningConstraint
from core.geometry_overlay.geometry_constructor import (
    LineAngleRelationship,
    ReferenceLineSnapshot,
)
from core.geometry_overlay.geometry_models import (
    ALLOWED_REFERENCE_PROPERTIES_BY_TYPE,
    CircleGeometry,
    DimensionStatus,
    GeometryAppearance,
    GeometryDimension,
    GeometryDimensionAnnotation,
    GeometryDimensionDefinition,
    GeometryDimensionType,
    GeometryLinePattern,
    GeometryObject,
    GeometryType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    ReferenceDimensionAssignment,
    ReferenceDimensionProperty,
    compatible_dimension_types,
)
from core.measurement.coordinate_transform import Point2D
from ui.construction_hud_renderer import format_constraint_label
from ui.geometry_overlay_renderer import GeometryToolMode


@dataclass(frozen=True)
class PickedAnchorContext:
    """Authoritative viewport-acquired anchor preserving exact pixel coordinates and provenance."""

    image_id: str | None
    position_px: Point2D
    resolution: DraftingPointResolution

_DIM_TYPE_LABELS: dict[GeometryDimensionType, str] = {
    GeometryDimensionType.POINT_TO_POINT_DISTANCE: "Point-to-Point Distance",
    GeometryDimensionType.LINE_LENGTH: "Line Length",
    GeometryDimensionType.LINE_ORIENTATION: "Line Orientation",
    GeometryDimensionType.CIRCLE_RADIUS: "Circle Radius",
    GeometryDimensionType.CIRCLE_DIAMETER: "Circle Diameter",
    GeometryDimensionType.CIRCLE_CENTER_DISTANCE: "Circle Center Distance",
    GeometryDimensionType.CIRCLE_EDGE_CLEARANCE: "Circle Edge Clearance",
    GeometryDimensionType.POINT_TO_LINE_DISTANCE: "Point-to-Line Distance",
    GeometryDimensionType.PARALLEL_LINE_SEPARATION: "Parallel-Line Separation",
    GeometryDimensionType.LINE_TO_LINE_ANGLE: "Line-to-Line Angle",
    GeometryDimensionType.RECTANGLE_WIDTH: "Rectangle Width",
    GeometryDimensionType.RECTANGLE_HEIGHT: "Rectangle Height",
    GeometryDimensionType.RECTANGLE_AREA: "Rectangle Area",
    GeometryDimensionType.RECTANGLE_PERIMETER: "Rectangle Perimeter",
}


class GeometryInspectorPanel(QWidget):
    """Geometry Inspector dock panel (Object Properties + Derived Dimensions)."""

    property_update_requested = Signal(str, object, object)
    visibility_toggled = Signal(str, bool)
    lock_toggled = Signal(str, bool)
    create_dimension_requested = Signal(object, tuple, str)
    dimension_label_changed = Signal(str, str)
    dimension_visibility_toggled = Signal(str, bool)
    dimension_delete_requested = Signal(str)
    annotation_update_requested = Signal(str, dict)
    annotation_reset_requested = Signal(str)
    construction_preview_requested = Signal(dict)
    construction_apply_requested = Signal(dict)
    construction_cancel_requested = Signal()
    construction_mode_changed = Signal(str, object)
    refinement_preview_requested = Signal(dict)
    refinement_apply_requested = Signal(dict)
    refinement_cancel_requested = Signal()
    reference_dimension_assign_requested = Signal(str, dict)
    reference_dimension_clear_requested = Signal(str)
    appearance_preview_requested = Signal(str, dict)
    appearance_preview_cancelled = Signal()
    appearance_update_requested = Signal(str, dict)
    geometry_undo_requested = Signal()
    geometry_redo_requested = Signal()
    anchor_pick_requested = Signal(bool)
    reference_line_pick_requested = Signal(bool)
    reference_line_cleared = Signal()

    DIM_COLUMNS: tuple[str, ...] = (
        "Name",
        "Type",
        "References",
        "Pixel Value",
        "Physical Value",
        "Unit",
        "Status",
        "Visible",
        "Delete",
    )

    def __init__(self, parent: QWidget | None = None, *, decimal_places: int = 2) -> None:
        super().__init__(parent)
        self._decimal_places = max(0, int(decimal_places))
        self._updating_ui = False
        self._current_single_id: str | None = None
        self._current_single_label: str = ""
        self._current_selected_ids: tuple[str, ...] = ()
        self._current_color_hex: str = "#38BDF8"
        self._current_single_appearance: GeometryAppearance = GeometryAppearance()
        self._opacity_commit_timer = QTimer(self)
        self._opacity_commit_timer.setSingleShot(True)
        self._opacity_commit_timer.setInterval(250)
        self._opacity_commit_timer.timeout.connect(self._commit_pending_opacity)
        self._pending_opacity_pct: int | None = None
        self._current_annotation_id: str | None = None
        self._current_annotation: GeometryDimensionAnnotation | None = None
        self._calibration_valid: bool = False
        self._calibration_anisotropic: bool = False
        self._calibration_fingerprint: tuple[Any, ...] | None = None
        self._active_image_id: str | None = None
        self._previewed_fingerprint: tuple[Any, ...] | None = None
        self._picked_anchor: PickedAnchorContext | None = None
        self._picked_anchor_texts: dict[str, str] = {}
        self._reference_line_snapshot: ReferenceLineSnapshot | None = None
        self._reference_line_label: str = ""
        self._ref_source_geometry: GeometryObject | None = None
        self._ref_source_signature: tuple[Any, ...] | None = None
        self._ref_previewed_fingerprint: tuple[Any, ...] | None = None
        self._ref_initial_texts: dict[str, str] = {}
        self._refdim_target_geometry: GeometryObject | None = None

        self.setMinimumWidth(300)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # Compact Geometry History header bar (always accessible across all tabs)
        history_bar = QHBoxLayout()
        history_bar.setContentsMargins(0, 0, 0, 0)
        history_bar.setSpacing(6)
        self.btn_geom_undo = QPushButton("Undo")
        self.btn_geom_undo.setEnabled(False)
        self.btn_geom_undo.setToolTip("Undo Geometry Action (Ctrl+Alt+Z)")
        self.btn_geom_undo.clicked.connect(self.geometry_undo_requested.emit)
        self.btn_geom_redo = QPushButton("Redo")
        self.btn_geom_redo.setEnabled(False)
        self.btn_geom_redo.setToolTip("Redo Geometry Action (Ctrl+Alt+Y)")
        self.btn_geom_redo.clicked.connect(self.geometry_redo_requested.emit)
        history_bar.addWidget(self.btn_geom_undo)
        history_bar.addWidget(self.btn_geom_redo)
        history_bar.addStretch(1)
        layout.addLayout(history_bar)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)

        # Build all section widgets (preserving all public attribute names)
        grp_construction = self._build_construction_section()
        grp_properties = self._build_properties_section()
        grp_refinement = self._build_refinement_section()
        grp_refdim = self._build_reference_dimension_section()
        self.grp_annotation = self._build_annotation_section()
        self.grp_annotation.setVisible(False)
        grp_dimensions = self._build_dimensions_section()

        def _wrap_tab(*widgets: QWidget, add_stretch: bool = True) -> QScrollArea:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            container = QWidget()
            cvbox = QVBoxLayout(container)
            cvbox.setContentsMargins(4, 6, 4, 6)
            cvbox.setSpacing(8)
            for idx, w in enumerate(widgets):
                if not add_stretch and idx == 0:
                    cvbox.addWidget(w, stretch=1)
                else:
                    cvbox.addWidget(w)
            if add_stretch:
                cvbox.addStretch(1)
            scroll.setWidget(container)
            return scroll

        self.tab_object = _wrap_tab(grp_properties)
        self.tab_construct = _wrap_tab(grp_construction, grp_refinement)
        self.tab_reference = _wrap_tab(grp_refdim)
        self.tab_dimensions = _wrap_tab(grp_dimensions, self.grp_annotation, add_stretch=False)

        self.tabs.addTab(self.tab_object, "Object")
        self.tabs.addTab(self.tab_construct, "Construct")
        self.tabs.addTab(self.tab_reference, "Reference")
        self.tabs.addTab(self.tab_dimensions, "Dimensions")
        layout.addWidget(self.tabs)

        self.set_calibration_state(False, False)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_construction_section(self) -> QGroupBox:
        group = QGroupBox("Geometry Construction")
        vbox = QVBoxLayout(group)
        vbox.setContentsMargins(8, 12, 8, 8)
        vbox.setSpacing(6)

        top_form = QFormLayout()
        top_form.setContentsMargins(0, 0, 0, 0)
        top_form.setSpacing(6)

        self.cmb_const_type = QComboBox()
        self.cmb_const_type.addItem("Point", GeometryType.POINT)
        self.cmb_const_type.addItem("Line", GeometryType.LINE)
        self.cmb_const_type.addItem("Circle", GeometryType.CIRCLE)
        self.cmb_const_type.addItem("Rectangle", GeometryType.RECTANGLE)
        self.cmb_const_type.setCurrentIndex(1)  # Default to Line
        self.cmb_const_type.currentIndexChanged.connect(self._on_const_type_changed)

        self.cmb_const_mode = QComboBox()
        self.cmb_const_mode.addItem("Numeric", "numeric")
        self.cmb_const_mode.addItem("Interactive", "interactive")
        self.cmb_const_mode.currentIndexChanged.connect(self._on_const_mode_changed)

        self.cmb_const_unit = QComboBox()
        for unit in (
            MeasurementUnit.PIXEL,
            MeasurementUnit.MICROMETER,
            MeasurementUnit.MILLIMETER,
            MeasurementUnit.CENTIMETER,
        ):
            self.cmb_const_unit.addItem(unit.value, unit)
        self.cmb_const_unit.currentIndexChanged.connect(self._on_const_unit_changed)

        top_form.addRow("Geometry:", self.cmb_const_type)
        top_form.addRow("Mode:", self.cmb_const_mode)
        top_form.addRow("Unit:", self.cmb_const_unit)
        vbox.addLayout(top_form)

        self.lbl_const_cal_status = QLabel("Calibration: Unavailable (pixel mode only)")
        self.lbl_const_cal_status.setStyleSheet("color: #8B949E; font-size: 11px;")
        self.lbl_const_cal_status.setWordWrap(True)
        vbox.addWidget(self.lbl_const_cal_status)

        self.const_numeric_container = QWidget()
        num_vbox = QVBoxLayout(self.const_numeric_container)
        num_vbox.setContentsMargins(0, 0, 0, 0)
        num_vbox.setSpacing(6)

        pick_row = QHBoxLayout()
        pick_row.setContentsMargins(0, 0, 0, 0)
        pick_row.setSpacing(6)
        self.btn_const_pick_anchor = QPushButton("Pick Anchor")
        self.btn_const_pick_anchor.setCheckable(True)
        self.btn_const_pick_anchor.setChecked(False)
        self.btn_const_pick_anchor.setToolTip(
            "Click on the viewport to acquire an exact anchor point using OSNAP / OST"
        )
        self.btn_const_pick_anchor.toggled.connect(self._on_pick_anchor_toggled)
        self.btn_const_clear_anchor = QPushButton("Clear")
        self.btn_const_clear_anchor.setToolTip("Clear viewport-picked anchor provenance")
        self.btn_const_clear_anchor.setVisible(False)
        self.btn_const_clear_anchor.clicked.connect(self._on_clear_anchor_clicked)
        self.lbl_const_anchor_status = QLabel("")
        self.lbl_const_anchor_status.setStyleSheet("color: #38BDF8; font-size: 11px;")
        self.lbl_const_anchor_status.setWordWrap(True)
        self.lbl_const_anchor_status.setVisible(False)
        pick_row.addWidget(self.btn_const_pick_anchor)
        pick_row.addWidget(self.btn_const_clear_anchor)
        pick_row.addWidget(self.lbl_const_anchor_status, stretch=1)
        num_vbox.addLayout(pick_row)

        self.const_param_stack = QStackedWidget()

        # Page 0: Point
        pt_page = QWidget()
        pt_form = QFormLayout(pt_page)
        pt_form.setContentsMargins(0, 0, 0, 0)
        pt_form.setSpacing(4)
        self.txt_pt_x = QLineEdit("0.0")
        self.txt_pt_y = QLineEdit("0.0")
        self.lbl_pt_x = QLabel("X (px):")
        self.lbl_pt_y = QLabel("Y (px):")
        pt_form.addRow(self.lbl_pt_x, self.txt_pt_x)
        pt_form.addRow(self.lbl_pt_y, self.txt_pt_y)
        self.const_param_stack.addWidget(pt_page)

        # Page 1: Line
        line_page = QWidget()
        line_vbox = QVBoxLayout(line_page)
        line_vbox.setContentsMargins(0, 0, 0, 0)
        line_vbox.setSpacing(6)

        line_start_form = QFormLayout()
        line_start_form.setContentsMargins(0, 0, 0, 0)
        line_start_form.setSpacing(4)
        self.txt_line_start_x = QLineEdit("0.0")
        self.txt_line_start_y = QLineEdit("0.0")
        line_start_form.addRow("Start X (px):", self.txt_line_start_x)
        line_start_form.addRow("Start Y (px):", self.txt_line_start_y)
        line_vbox.addLayout(line_start_form)

        # Reference Line selection row (Line-only contextual controls)
        ref_line_row = QHBoxLayout()
        ref_line_row.setContentsMargins(0, 0, 0, 0)
        ref_line_row.setSpacing(4)
        self.btn_const_pick_ref_line = QPushButton("Pick Reference Line")
        self.btn_const_pick_ref_line.setCheckable(True)
        self.btn_const_pick_ref_line.setChecked(False)
        self.btn_const_pick_ref_line.setToolTip(
            "Click an existing visible Line on the viewport to use as an angular reference"
        )
        self.btn_const_pick_ref_line.toggled.connect(self._on_pick_ref_line_toggled)
        self.btn_const_clear_ref_line = QPushButton("Clear Reference")
        self.btn_const_clear_ref_line.setEnabled(False)
        self.btn_const_clear_ref_line.setToolTip("Clear angular reference line and return to direct angle entry")
        self.btn_const_clear_ref_line.clicked.connect(self._on_clear_ref_line_clicked)
        ref_line_row.addWidget(self.btn_const_pick_ref_line)
        ref_line_row.addWidget(self.btn_const_clear_ref_line)
        line_vbox.addLayout(ref_line_row)

        self.lbl_const_ref_line_status = QLabel("Reference: None (direct angle)")
        self.lbl_const_ref_line_status.setStyleSheet("color: #8B949E; font-size: 11px;")
        self.lbl_const_ref_line_status.setWordWrap(True)
        line_vbox.addWidget(self.lbl_const_ref_line_status)

        # Reference Relationship controls (visible only when a reference line is selected)
        self.const_ref_rel_container = QWidget()
        ref_rel_form = QFormLayout(self.const_ref_rel_container)
        ref_rel_form.setContentsMargins(0, 0, 0, 0)
        ref_rel_form.setSpacing(4)
        self.cmb_line_ref_relationship = QComboBox()
        self.cmb_line_ref_relationship.addItem("Parallel", LineAngleRelationship.PARALLEL)
        self.cmb_line_ref_relationship.addItem("Perpendicular", LineAngleRelationship.PERPENDICULAR)
        self.cmb_line_ref_relationship.addItem("Relative Angle", LineAngleRelationship.RELATIVE_ANGLE)
        self.cmb_line_ref_relationship.currentIndexChanged.connect(
            self._on_line_ref_relationship_changed
        )
        self.lbl_line_ref_direction = QLabel("Direction:")
        self.cmb_line_ref_direction = QComboBox()
        self.cmb_line_ref_direction.currentIndexChanged.connect(self._on_const_input_modified)
        self.lbl_line_ref_offset = QLabel("Angle Offset (deg):")
        self.txt_line_ref_offset = QLineEdit("0.0")
        self.txt_line_ref_offset.setToolTip(
            "Signed angle offset (-360° to +360°; positive = clockwise in image coordinates)"
        )
        self.txt_line_ref_offset.textChanged.connect(self._on_const_input_modified)
        ref_rel_form.addRow("Relationship:", self.cmb_line_ref_relationship)
        ref_rel_form.addRow(self.lbl_line_ref_direction, self.cmb_line_ref_direction)
        ref_rel_form.addRow(self.lbl_line_ref_offset, self.txt_line_ref_offset)
        self.const_ref_rel_container.setVisible(False)
        line_vbox.addWidget(self.const_ref_rel_container)

        line_dim_form = QFormLayout()
        line_dim_form.setContentsMargins(0, 0, 0, 0)
        line_dim_form.setSpacing(4)
        self.txt_line_length = QLineEdit("100.0")
        self.lbl_line_angle = QLabel("Angle (deg):")
        self.txt_line_angle = QLineEdit("0.0")
        self.cmb_line_angle_space = QComboBox()
        self.cmb_line_angle_space.addItem("Image Space", False)
        self.cmb_line_angle_space.addItem("Physical Space", True)
        line_dim_form.addRow("Length:", self.txt_line_length)
        line_dim_form.addRow(self.lbl_line_angle, self.txt_line_angle)
        line_dim_form.addRow("Angle Space:", self.cmb_line_angle_space)
        line_vbox.addLayout(line_dim_form)
        self._sync_line_reference_controls()
        self.const_param_stack.addWidget(line_page)

        # Page 2: Circle
        circle_page = QWidget()
        circle_form = QFormLayout(circle_page)
        circle_form.setContentsMargins(0, 0, 0, 0)
        circle_form.setSpacing(4)
        self.txt_circle_cx = QLineEdit("0.0")
        self.txt_circle_cy = QLineEdit("0.0")
        self.cmb_circle_size_mode = QComboBox()
        self.cmb_circle_size_mode.addItem("Radius", "radius")
        self.cmb_circle_size_mode.addItem("Diameter", "diameter")
        self.txt_circle_value = QLineEdit("50.0")
        circle_form.addRow("Center X (px):", self.txt_circle_cx)
        circle_form.addRow("Center Y (px):", self.txt_circle_cy)
        circle_form.addRow("Size Mode:", self.cmb_circle_size_mode)
        circle_form.addRow("Value:", self.txt_circle_value)
        self.const_param_stack.addWidget(circle_page)

        # Page 3: Rectangle
        rect_page = QWidget()
        rect_form = QFormLayout(rect_page)
        rect_form.setContentsMargins(0, 0, 0, 0)
        rect_form.setSpacing(4)
        self.txt_rect_ox = QLineEdit("0.0")
        self.txt_rect_oy = QLineEdit("0.0")
        self.txt_rect_width = QLineEdit("100.0")
        self.txt_rect_height = QLineEdit("60.0")
        self.lbl_rect_rotation = QLabel("0° — Axis-aligned rectangles only")
        rect_form.addRow("Origin X (px):", self.txt_rect_ox)
        rect_form.addRow("Origin Y (px):", self.txt_rect_oy)
        rect_form.addRow("Width:", self.txt_rect_width)
        rect_form.addRow("Height:", self.txt_rect_height)
        rect_form.addRow("Rotation:", self.lbl_rect_rotation)
        self.const_param_stack.addWidget(rect_page)

        num_vbox.addWidget(self.const_param_stack)

        self.lbl_const_preview_summary = QLabel("")
        self.lbl_const_preview_summary.setStyleSheet(
            "color: #38BDF8; font-size: 11px; padding: 4px; "
            "border: 1px solid #334155; border-radius: 3px;"
        )
        self.lbl_const_preview_summary.setWordWrap(True)
        self.lbl_const_preview_summary.setVisible(False)
        num_vbox.addWidget(self.lbl_const_preview_summary)

        self.lbl_const_error = QLabel("")
        self.lbl_const_error.setWordWrap(True)
        self.lbl_const_error.setVisible(False)
        num_vbox.addWidget(self.lbl_const_error)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        self.btn_const_preview = QPushButton("Preview")
        self.btn_const_apply = QPushButton("Apply")
        self.btn_const_apply.setEnabled(False)
        self.btn_const_cancel = QPushButton("Cancel")
        self.btn_const_reset = QPushButton("Reset")
        self.btn_const_preview.clicked.connect(self._on_const_preview_clicked)
        self.btn_const_apply.clicked.connect(self._on_const_apply_clicked)
        self.btn_const_cancel.clicked.connect(self._on_const_cancel_clicked)
        self.btn_const_reset.clicked.connect(self._on_const_reset_clicked)

        for txt in (
            self.txt_pt_x,
            self.txt_pt_y,
            self.txt_line_start_x,
            self.txt_line_start_y,
            self.txt_line_length,
            self.txt_line_angle,
            self.txt_circle_cx,
            self.txt_circle_cy,
            self.txt_circle_value,
            self.txt_rect_ox,
            self.txt_rect_oy,
            self.txt_rect_width,
            self.txt_rect_height,
        ):
            txt.textChanged.connect(self._on_const_input_modified)
        self.cmb_line_angle_space.currentIndexChanged.connect(self._on_const_input_modified)
        self.cmb_circle_size_mode.currentIndexChanged.connect(self._on_const_input_modified)
        btn_row.addWidget(self.btn_const_preview)
        btn_row.addWidget(self.btn_const_apply)
        btn_row.addWidget(self.btn_const_cancel)
        btn_row.addWidget(self.btn_const_reset)
        num_vbox.addLayout(btn_row)

        vbox.addWidget(self.const_numeric_container)

        self.lbl_const_interactive_hint = QLabel(
            "Interactive mode active: drag directly on the viewport to draw."
        )
        self.lbl_const_interactive_hint.setStyleSheet("color: #8B949E;")
        self.lbl_const_interactive_hint.setWordWrap(True)
        self.lbl_const_interactive_hint.setVisible(False)
        vbox.addWidget(self.lbl_const_interactive_hint)

        self._sync_const_param_page()
        self.set_calibration_state(False, False)
        return group

    def _build_properties_section(self) -> QGroupBox:
        group = QGroupBox("Object Properties")
        vbox = QVBoxLayout(group)
        vbox.setContentsMargins(8, 12, 8, 8)
        vbox.setSpacing(6)

        self.prop_stack = QStackedWidget()

        # Page 0: No selection
        self.lbl_no_selection = QLabel("Select a geometry object")
        self.lbl_no_selection.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_no_selection.setStyleSheet("color: #8B949E; padding: 12px;")
        self.prop_stack.addWidget(self.lbl_no_selection)

        # Page 1: Single selection
        single_page = QWidget()
        form = QFormLayout(single_page)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)

        self.txt_obj_name = QLineEdit()
        self.txt_obj_name.setPlaceholderText("Geometry name...")
        self.txt_obj_name.editingFinished.connect(self._on_name_editing_finished)

        self.lbl_obj_type = QLabel("—")
        self.lbl_obj_coords = QLabel("—")
        self.lbl_obj_coords.setWordWrap(True)
        self.lbl_obj_size = QLabel("—")

        self.btn_obj_color = QPushButton("Pick Color...")
        self.btn_obj_color.clicked.connect(self._on_pick_color_clicked)

        self.spn_obj_line_width = QDoubleSpinBox()
        self.spn_obj_line_width.setRange(0.5, 5.0)
        self.spn_obj_line_width.setDecimals(1)
        self.spn_obj_line_width.setSingleStep(0.2)
        self.spn_obj_line_width.setSuffix(" px")
        self.spn_obj_line_width.setKeyboardTracking(False)
        self.spn_obj_line_width.valueChanged.connect(self._on_line_width_preview)
        self.spn_obj_line_width.editingFinished.connect(self._on_line_width_committed)
        self.spn_obj_line_width.installEventFilter(self)

        self.cmb_obj_line_pattern = QComboBox()
        self.cmb_obj_line_pattern.addItem("Continuous", GeometryLinePattern.CONTINUOUS)
        self.cmb_obj_line_pattern.addItem("Dashed", GeometryLinePattern.DASHED)
        self.cmb_obj_line_pattern.addItem("Dotted", GeometryLinePattern.DOTTED)
        self.cmb_obj_line_pattern.highlighted.connect(self._on_line_pattern_highlighted)
        self.cmb_obj_line_pattern.activated.connect(self._on_line_pattern_activated)

        opacity_row = QHBoxLayout()
        opacity_row.setSpacing(6)
        self.sld_obj_opacity = QSlider(Qt.Orientation.Horizontal)
        self.sld_obj_opacity.setRange(0, 100)
        self.sld_obj_opacity.setSingleStep(5)
        self.sld_obj_opacity.setPageStep(10)
        self.sld_obj_opacity.setValue(100)
        self.sld_obj_opacity.valueChanged.connect(self._on_opacity_value_changed)
        self.sld_obj_opacity.sliderReleased.connect(self._on_opacity_slider_released)
        self.sld_obj_opacity.installEventFilter(self)
        self.lbl_obj_opacity_val = QLabel("100%")
        self.lbl_obj_opacity_val.setMinimumWidth(36)
        opacity_row.addWidget(self.sld_obj_opacity, stretch=1)
        opacity_row.addWidget(self.lbl_obj_opacity_val)

        toggles_row = QHBoxLayout()
        self.chk_obj_visible = QCheckBox("Visible")
        self.chk_obj_visible.toggled.connect(self._on_visible_toggled)
        self.chk_obj_locked = QCheckBox("Locked")
        self.chk_obj_locked.toggled.connect(self._on_locked_toggled)
        toggles_row.addWidget(self.chk_obj_visible)
        toggles_row.addWidget(self.chk_obj_locked)
        toggles_row.addStretch(1)

        form.addRow("Name:", self.txt_obj_name)
        form.addRow("Type:", self.lbl_obj_type)
        form.addRow("Color:", self.btn_obj_color)
        form.addRow("Line Width:", self.spn_obj_line_width)
        form.addRow("Line Pattern:", self.cmb_obj_line_pattern)
        form.addRow("Opacity:", opacity_row)
        form.addRow("State:", toggles_row)
        form.addRow("Coordinates:", self.lbl_obj_coords)
        form.addRow("Pixel Size:", self.lbl_obj_size)
        self.prop_stack.addWidget(single_page)

        # Page 2: Multiple selection + Explicit Dimension Creation
        multi_page = QWidget()
        mvbox = QVBoxLayout(multi_page)
        mvbox.setContentsMargins(0, 0, 0, 0)
        mvbox.setSpacing(6)

        self.lbl_multi_count = QLabel("0 objects selected")
        self.lbl_multi_count.setStyleSheet("font-weight: 600;")
        mvbox.addWidget(self.lbl_multi_count)

        dim_form = QFormLayout()
        dim_form.setContentsMargins(0, 0, 0, 0)
        dim_form.setSpacing(6)

        self.cmb_dim_type = QComboBox()
        self.txt_dim_label = QLineEdit()
        self.txt_dim_label.setPlaceholderText("Optional dimension label...")
        dim_form.addRow("Dimension:", self.cmb_dim_type)
        dim_form.addRow("Label:", self.txt_dim_label)
        mvbox.addLayout(dim_form)

        self.btn_create_dim = QPushButton("Create Dimension")
        self.btn_create_dim.clicked.connect(self._on_create_dimension_clicked)
        mvbox.addWidget(self.btn_create_dim)

        self.lbl_multi_hint = QLabel("")
        self.lbl_multi_hint.setStyleSheet("color: #8B949E;")
        self.lbl_multi_hint.setWordWrap(True)
        mvbox.addWidget(self.lbl_multi_hint)
        self.prop_stack.addWidget(multi_page)

        vbox.addWidget(self.prop_stack)
        return group

    def _build_refinement_section(self) -> QGroupBox:
        group = QGroupBox("Numeric Refinement")
        vbox = QVBoxLayout(group)
        vbox.setContentsMargins(8, 12, 8, 8)
        vbox.setSpacing(6)

        self.ref_stack = QStackedWidget()

        # Page 0: Empty / Multi-selection hint
        self.lbl_ref_empty = QLabel("Select a single geometry object to refine")
        self.lbl_ref_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_ref_empty.setStyleSheet("color: #8B949E; padding: 8px;")
        self.lbl_ref_empty.setWordWrap(True)
        self.ref_stack.addWidget(self.lbl_ref_empty)

        # Page 1: Single-selection refinement form
        ref_page = QWidget()
        rvbox = QVBoxLayout(ref_page)
        rvbox.setContentsMargins(0, 0, 0, 0)
        rvbox.setSpacing(6)

        self.lbl_ref_target = QLabel("—")
        self.lbl_ref_target.setStyleSheet("font-weight: 600;")
        self.lbl_ref_target.setWordWrap(True)
        rvbox.addWidget(self.lbl_ref_target)

        unit_form = QFormLayout()
        unit_form.setContentsMargins(0, 0, 0, 0)
        unit_form.setSpacing(4)
        self.cmb_ref_unit = QComboBox()
        for unit in (
            MeasurementUnit.PIXEL,
            MeasurementUnit.MICROMETER,
            MeasurementUnit.MILLIMETER,
            MeasurementUnit.CENTIMETER,
        ):
            self.cmb_ref_unit.addItem(unit.value, unit)
        self.cmb_ref_unit.currentIndexChanged.connect(self._on_ref_unit_changed)
        unit_form.addRow("Unit:", self.cmb_ref_unit)
        rvbox.addLayout(unit_form)

        self.ref_param_stack = QStackedWidget()

        # Ref Page 0: Point
        rpt_page = QWidget()
        rpt_form = QFormLayout(rpt_page)
        rpt_form.setContentsMargins(0, 0, 0, 0)
        rpt_form.setSpacing(4)
        self.lbl_ref_pt_x = QLabel("X (px):")
        self.lbl_ref_pt_y = QLabel("Y (px):")
        self.txt_ref_pt_x = QLineEdit("0.0")
        self.txt_ref_pt_y = QLineEdit("0.0")
        rpt_form.addRow(self.lbl_ref_pt_x, self.txt_ref_pt_x)
        rpt_form.addRow(self.lbl_ref_pt_y, self.txt_ref_pt_y)
        self.ref_param_stack.addWidget(rpt_page)

        # Ref Page 1: Line
        rline_page = QWidget()
        rline_form = QFormLayout(rline_page)
        rline_form.setContentsMargins(0, 0, 0, 0)
        rline_form.setSpacing(4)
        self.txt_ref_line_start_x = QLineEdit("0.0")
        self.txt_ref_line_start_y = QLineEdit("0.0")
        self.txt_ref_line_length = QLineEdit("0.0")
        self.txt_ref_line_angle = QLineEdit("0.0")
        self.cmb_ref_line_angle_space = QComboBox()
        self.cmb_ref_line_angle_space.addItem("Image Space", False)
        self.cmb_ref_line_angle_space.addItem("Physical Space", True)
        rline_form.addRow("Start X (px):", self.txt_ref_line_start_x)
        rline_form.addRow("Start Y (px):", self.txt_ref_line_start_y)
        rline_form.addRow("Length:", self.txt_ref_line_length)
        rline_form.addRow("Angle (deg):", self.txt_ref_line_angle)
        rline_form.addRow("Angle Ref:", self.cmb_ref_line_angle_space)
        self.ref_param_stack.addWidget(rline_page)

        # Ref Page 2: Circle
        rcircle_page = QWidget()
        rcircle_form = QFormLayout(rcircle_page)
        rcircle_form.setContentsMargins(0, 0, 0, 0)
        rcircle_form.setSpacing(4)
        self.txt_ref_circle_cx = QLineEdit("0.0")
        self.txt_ref_circle_cy = QLineEdit("0.0")
        self.cmb_ref_circle_size_mode = QComboBox()
        self.cmb_ref_circle_size_mode.addItem("Radius", "radius")
        self.cmb_ref_circle_size_mode.addItem("Diameter", "diameter")
        self.txt_ref_circle_value = QLineEdit("0.0")
        rcircle_form.addRow("Center X (px):", self.txt_ref_circle_cx)
        rcircle_form.addRow("Center Y (px):", self.txt_ref_circle_cy)
        rcircle_form.addRow("Size Mode:", self.cmb_ref_circle_size_mode)
        rcircle_form.addRow("Value:", self.txt_ref_circle_value)
        self.ref_param_stack.addWidget(rcircle_page)

        # Ref Page 3: Rectangle
        rrect_page = QWidget()
        rrect_form = QFormLayout(rrect_page)
        rrect_form.setContentsMargins(0, 0, 0, 0)
        rrect_form.setSpacing(4)
        self.txt_ref_rect_ox = QLineEdit("0.0")
        self.txt_ref_rect_oy = QLineEdit("0.0")
        self.txt_ref_rect_width = QLineEdit("0.0")
        self.txt_ref_rect_height = QLineEdit("0.0")
        self.lbl_ref_rect_rotation = QLabel("0° — Axis-aligned rectangles only")
        rrect_form.addRow("Origin X (px):", self.txt_ref_rect_ox)
        rrect_form.addRow("Origin Y (px):", self.txt_ref_rect_oy)
        rrect_form.addRow("Width:", self.txt_ref_rect_width)
        rrect_form.addRow("Height:", self.txt_ref_rect_height)
        rrect_form.addRow("Rotation:", self.lbl_ref_rect_rotation)
        self.ref_param_stack.addWidget(rrect_page)

        rvbox.addWidget(self.ref_param_stack)

        self.lbl_ref_error = QLabel("")
        self.lbl_ref_error.setWordWrap(True)
        self.lbl_ref_error.setVisible(False)
        rvbox.addWidget(self.lbl_ref_error)

        rbtn_row = QHBoxLayout()
        rbtn_row.setSpacing(4)
        self.btn_ref_preview = QPushButton("Preview")
        self.btn_ref_apply = QPushButton("Apply")
        self.btn_ref_apply.setEnabled(False)
        self.btn_ref_cancel = QPushButton("Cancel")
        self.btn_ref_reset = QPushButton("Reset")
        self.btn_ref_preview.clicked.connect(self._on_ref_preview_clicked)
        self.btn_ref_apply.clicked.connect(self._on_ref_apply_clicked)
        self.btn_ref_cancel.clicked.connect(self._on_ref_cancel_clicked)
        self.btn_ref_reset.clicked.connect(self._on_ref_reset_clicked)
        rbtn_row.addWidget(self.btn_ref_preview)
        rbtn_row.addWidget(self.btn_ref_apply)
        rbtn_row.addWidget(self.btn_ref_cancel)
        rbtn_row.addWidget(self.btn_ref_reset)
        rvbox.addLayout(rbtn_row)

        for txt in (
            self.txt_ref_pt_x,
            self.txt_ref_pt_y,
            self.txt_ref_line_start_x,
            self.txt_ref_line_start_y,
            self.txt_ref_line_length,
            self.txt_ref_line_angle,
            self.txt_ref_circle_cx,
            self.txt_ref_circle_cy,
            self.txt_ref_circle_value,
            self.txt_ref_rect_ox,
            self.txt_ref_rect_oy,
            self.txt_ref_rect_width,
            self.txt_ref_rect_height,
        ):
            txt.textChanged.connect(self._on_ref_input_modified)
        self.cmb_ref_line_angle_space.currentIndexChanged.connect(self._on_ref_input_modified)
        self.cmb_ref_circle_size_mode.currentIndexChanged.connect(self._on_ref_input_modified)

        self.ref_stack.addWidget(ref_page)
        vbox.addWidget(self.ref_stack)
        return group

    def _build_reference_dimension_section(self) -> QGroupBox:
        group = QGroupBox("Reference Dimension Assignment")
        vbox = QVBoxLayout(group)
        vbox.setContentsMargins(8, 12, 8, 8)
        vbox.setSpacing(6)

        self.refdim_stack = QStackedWidget()

        # Page 0: Empty / Multi-selection / Unsupported Point
        self.lbl_refdim_empty = QLabel(
            "Select a single Line, Circle, or Rectangle to assign a reference dimension"
        )
        self.lbl_refdim_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_refdim_empty.setStyleSheet("color: #8B949E; padding: 8px;")
        self.lbl_refdim_empty.setWordWrap(True)
        self.refdim_stack.addWidget(self.lbl_refdim_empty)

        # Page 1: Supported single geometry
        page = QWidget()
        pvbox = QVBoxLayout(page)
        pvbox.setContentsMargins(0, 0, 0, 0)
        pvbox.setSpacing(6)

        self.lbl_refdim_status = QLabel("Status: No reference assigned")
        self.lbl_refdim_status.setStyleSheet("font-weight: 600;")
        self.lbl_refdim_status.setWordWrap(True)
        pvbox.addWidget(self.lbl_refdim_status)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(4)

        self.cmb_refdim_property = QComboBox()
        self.txt_refdim_value = QLineEdit()
        self.txt_refdim_value.setPlaceholderText("Certified value > 0")
        self.cmb_refdim_unit = QComboBox()
        for unit in (
            MeasurementUnit.MICROMETER,
            MeasurementUnit.MILLIMETER,
            MeasurementUnit.CENTIMETER,
        ):
            self.cmb_refdim_unit.addItem(unit.value, unit)
        self.txt_refdim_id = QLineEdit()
        self.txt_refdim_id.setPlaceholderText("Optional standard ID...")
        self.txt_refdim_desc = QLineEdit()
        self.txt_refdim_desc.setPlaceholderText("Reference description...")
        self.txt_refdim_source = QLineEdit()
        self.txt_refdim_source.setPlaceholderText("Standard / lab source...")
        self.txt_refdim_cert = QLineEdit()
        self.txt_refdim_cert.setPlaceholderText("Certificate / document ref...")
        self.txt_refdim_uncertainty = QLineEdit()
        self.txt_refdim_uncertainty.setPlaceholderText("Optional >= 0")
        self.txt_refdim_operator = QLineEdit()
        self.txt_refdim_operator.setPlaceholderText("Optional operator...")

        self.lbl_refdim_timestamp = QLabel("—")
        self.lbl_refdim_cal_id = QLabel("—")
        self.lbl_refdim_cal_ver = QLabel("—")

        form.addRow("Property:", self.cmb_refdim_property)
        form.addRow("Value:", self.txt_refdim_value)
        form.addRow("Unit:", self.cmb_refdim_unit)
        form.addRow("Reference ID:", self.txt_refdim_id)
        form.addRow("Description:", self.txt_refdim_desc)
        form.addRow("Source:", self.txt_refdim_source)
        form.addRow("Certificate Ref:", self.txt_refdim_cert)
        form.addRow("Uncertainty:", self.txt_refdim_uncertainty)
        form.addRow("Operator:", self.txt_refdim_operator)
        form.addRow("Assigned At:", self.lbl_refdim_timestamp)
        form.addRow("Calibration ID:", self.lbl_refdim_cal_id)
        form.addRow("Calibration Ver:", self.lbl_refdim_cal_ver)
        pvbox.addLayout(form)

        self.lbl_refdim_error = QLabel("")
        self.lbl_refdim_error.setWordWrap(True)
        self.lbl_refdim_error.setVisible(False)
        pvbox.addWidget(self.lbl_refdim_error)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        self.btn_refdim_assign = QPushButton("Assign Reference")
        self.btn_refdim_clear = QPushButton("Clear Assignment")
        self.btn_refdim_clear.setEnabled(False)
        self.btn_refdim_assign.clicked.connect(self._on_refdim_assign_clicked)
        self.btn_refdim_clear.clicked.connect(self._on_refdim_clear_clicked)
        btn_row.addWidget(self.btn_refdim_assign)
        btn_row.addWidget(self.btn_refdim_clear)
        pvbox.addLayout(btn_row)

        self.refdim_stack.addWidget(page)
        vbox.addWidget(self.refdim_stack)
        return group

    def _build_dimensions_section(self) -> QGroupBox:
        group = QGroupBox("Derived Dimensions")
        vbox = QVBoxLayout(group)
        vbox.setContentsMargins(8, 12, 8, 8)
        vbox.setSpacing(6)

        self.dim_table = QTableWidget(0, len(self.DIM_COLUMNS))
        self.dim_table.setHorizontalHeaderLabels(list(self.DIM_COLUMNS))
        self.dim_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.dim_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.dim_table.verticalHeader().setVisible(False)
        self.dim_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.dim_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.dim_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.dim_table.itemChanged.connect(self._on_dim_table_item_changed)

        vbox.addWidget(self.dim_table)
        return group

    def _build_annotation_section(self) -> QGroupBox:
        group = QGroupBox("Annotation Properties")
        form = QFormLayout(group)
        form.setContentsMargins(8, 12, 8, 8)
        form.setSpacing(6)

        self.lbl_ann_id = QLabel("—")
        self.lbl_ann_dim_type = QLabel("—")
        self.txt_ann_dim_label = QLineEdit()
        self.txt_ann_dim_label.setReadOnly(True)

        self.chk_ann_visible = QCheckBox("Visible")
        self.chk_ann_locked = QCheckBox("Locked")
        chk_row = QHBoxLayout()
        chk_row.addWidget(self.chk_ann_visible)
        chk_row.addWidget(self.chk_ann_locked)
        chk_row.addStretch(1)

        def _make_spinbox(low: float, high: float, decimals: int, step: float) -> QDoubleSpinBox:
            spn = QDoubleSpinBox()
            spn.setRange(low, high)
            spn.setDecimals(decimals)
            spn.setSingleStep(step)
            spn.setKeyboardTracking(False)
            return spn

        self.spn_ann_ox = _make_spinbox(-100000.0, 100000.0, 2, 1.0)
        self.spn_ann_oy = _make_spinbox(-100000.0, 100000.0, 2, 1.0)
        self.spn_ann_tox = _make_spinbox(-100000.0, 100000.0, 2, 1.0)
        self.spn_ann_toy = _make_spinbox(-100000.0, 100000.0, 2, 1.0)
        self.spn_ann_angle = _make_spinbox(-360.0, 360.0, 1, 5.0)
        self.spn_ann_angle.setSuffix(" deg")

        self.btn_ann_reset = QPushButton("Reset Placement")

        form.addRow("Annotation ID:", self.lbl_ann_id)
        form.addRow("Dimension Type:", self.lbl_ann_dim_type)
        form.addRow("Dimension Label:", self.txt_ann_dim_label)
        form.addRow("State:", chk_row)
        form.addRow("Offset X (px):", self.spn_ann_ox)
        form.addRow("Offset Y (px):", self.spn_ann_oy)
        form.addRow("Text Offset X (px):", self.spn_ann_tox)
        form.addRow("Text Offset Y (px):", self.spn_ann_toy)
        form.addRow("Leader Angle:", self.spn_ann_angle)
        form.addRow("", self.btn_ann_reset)

        self.chk_ann_visible.toggled.connect(self._on_ann_visible_toggled)
        self.chk_ann_locked.toggled.connect(self._on_ann_locked_toggled)
        self.spn_ann_ox.valueChanged.connect(self._on_ann_ox_changed)
        self.spn_ann_oy.valueChanged.connect(self._on_ann_oy_changed)
        self.spn_ann_tox.valueChanged.connect(self._on_ann_tox_changed)
        self.spn_ann_toy.valueChanged.connect(self._on_ann_toy_changed)
        self.spn_ann_angle.valueChanged.connect(self._on_ann_angle_changed)
        self.btn_ann_reset.clicked.connect(self._on_ann_reset_clicked)
        return group

    # ------------------------------------------------------------------
    # Targeted Refresh APIs
    # ------------------------------------------------------------------

    def set_decimal_places(self, decimals: int) -> None:
        self._decimal_places = max(0, int(decimals))

    def set_undo_redo_state(self, can_undo: bool, can_redo: bool) -> None:
        """Synchronize Geometry Undo/Redo button enabled states with GeometryController history."""
        self.btn_geom_undo.setEnabled(bool(can_undo))
        self.btn_geom_redo.setEnabled(bool(can_redo))

    def sync_toolbar_geometry_tool(self, tool_mode: GeometryToolMode) -> None:
        """Synchronize Construction geometry type with main toolbar selection without altering mode or discarding previews."""
        tool_to_geom = {
            GeometryToolMode.POINT: GeometryType.POINT,
            GeometryToolMode.LINE: GeometryType.LINE,
            GeometryToolMode.CIRCLE: GeometryType.CIRCLE,
            GeometryToolMode.RECTANGLE: GeometryType.RECTANGLE,
        }
        target_geom = tool_to_geom.get(tool_mode)
        if target_geom is None:
            return
        # Do not silently discard an active numeric preview when changing viewport tools
        if self._previewed_fingerprint is not None:
            return
        self._updating_ui = True
        try:
            for idx in range(self.cmb_const_type.count()):
                if self.cmb_const_type.itemData(idx) == target_geom:
                    self.cmb_const_type.setCurrentIndex(idx)
                    break
            self._sync_const_param_page()
        finally:
            self._updating_ui = False

    def ensure_usable_tab_on_open(self) -> None:
        """Select the Construct tab when opening the Inspector with no active selection on the Object tab."""
        if self.tabs.currentWidget() is self.tab_object and not self._current_selected_ids:
            self.tabs.setCurrentWidget(self.tab_construct)

    def clear_for_image_switch(self) -> None:
        """Immediately clear stale selection, properties, construction state, and dimension rows."""
        self._updating_ui = True
        try:
            self._current_single_id = None
            self._current_selected_ids = ()
            self._current_annotation_id = None
            self._current_annotation = None
            self.txt_obj_name.clear()
            self.txt_dim_label.clear()
            self.cmb_dim_type.clear()
            self.prop_stack.setCurrentIndex(0)
            self.grp_annotation.setVisible(False)
            self.dim_table.setRowCount(0)
            self._reset_construction_fields()
            self.clear_picked_anchor()
            self.clear_reference_line(emit_signal=False)
            self.invalidate_preview(clear_feedback=True)
            self._ref_source_geometry = None
            self._ref_source_signature = None
            self.ref_stack.setCurrentIndex(0)
            self.lbl_ref_empty.setText("Select a single geometry object to refine")
            self.invalidate_refinement_preview(clear_feedback=True)
            self._refdim_target_geometry = None
            self.refdim_stack.setCurrentIndex(0)
            self.lbl_refdim_empty.setText(
                "Select a single Line, Circle, or Rectangle to assign a reference dimension"
            )
            self.set_reference_dimension_feedback("")
        finally:
            self._updating_ui = False

    def set_active_image_id(self, image_id: str | None) -> None:
        """Track active image identity and invalidate any preview from a prior image."""
        if image_id == self._active_image_id:
            return
        self._active_image_id = image_id
        self._on_const_input_modified()
        self._on_ref_input_modified()

    def set_calibration_state(
        self,
        is_valid: bool,
        is_anisotropic: bool = False,
        *,
        calibration_fingerprint: tuple[Any, ...] | None = None,
    ) -> None:
        """Update physical-unit availability, calibration fingerprint, and operator feedback."""
        self._calibration_valid = bool(is_valid)
        self._calibration_anisotropic = bool(is_anisotropic)
        self._calibration_fingerprint = (
            calibration_fingerprint
            if calibration_fingerprint is not None
            else (("valid", self._calibration_anisotropic) if self._calibration_valid else None)
        )

        unit_combos = [self.cmb_const_unit]
        if hasattr(self, "cmb_ref_unit"):
            unit_combos.append(self.cmb_ref_unit)
        for cmb in unit_combos:
            model = cmb.model()
            if isinstance(model, QStandardItemModel):
                for idx in range(cmb.count()):
                    unit_data = cmb.itemData(idx)
                    item = model.item(idx)
                    if item is not None:
                        enabled = unit_data == MeasurementUnit.PIXEL or self._calibration_valid
                        item.setEnabled(enabled)

            if not self._calibration_valid and cmb.currentData() != MeasurementUnit.PIXEL:
                self._updating_ui = True
                try:
                    cmb.setCurrentIndex(0)
                finally:
                    self._updating_ui = False

        angle_combos = [self.cmb_line_angle_space]
        if hasattr(self, "cmb_ref_line_angle_space"):
            angle_combos.append(self.cmb_ref_line_angle_space)
        for acmb in angle_combos:
            amodel = acmb.model()
            if isinstance(amodel, QStandardItemModel):
                for idx in range(acmb.count()):
                    is_phys = bool(acmb.itemData(idx))
                    item = amodel.item(idx)
                    if item is not None:
                        item.setEnabled((not is_phys) or self._calibration_valid)
            if not self._calibration_valid and bool(acmb.currentData()):
                self._updating_ui = True
                try:
                    acmb.setCurrentIndex(0)
                finally:
                    self._updating_ui = False

        if not self._calibration_valid:
            self.lbl_const_cal_status.setText(
                "Calibration: Unavailable (pixel mode & image angles only — valid calibration required for physical space)"
            )
        elif self._calibration_anisotropic:
            self.lbl_const_cal_status.setText(
                "Calibration: Valid (Anisotropic — physical circles unavailable)"
            )
        else:
            self.lbl_const_cal_status.setText("Calibration: Valid (Isotropic)")
        self._sync_point_unit_labels()
        if hasattr(self, "lbl_ref_pt_x"):
            self._sync_ref_point_unit_labels()
        self._on_const_input_modified()
        if hasattr(self, "btn_ref_apply"):
            self._on_ref_input_modified()

    def set_construction_feedback(self, message: str, *, is_error: bool = False) -> None:
        """Show or clear validation/calibration feedback in the Construction section."""
        text = message.strip()
        if not text:
            self.lbl_const_error.clear()
            self.lbl_const_error.setVisible(False)
            return
        color = "#F87171" if is_error else "#8B949E"
        self.lbl_const_error.setStyleSheet(f"color: {color}; font-size: 11px;")
        self.lbl_const_error.setText(text)
        self.lbl_const_error.setVisible(True)

    def _reset_construction_fields(self) -> None:
        self.txt_pt_x.setText("0.0")
        self.txt_pt_y.setText("0.0")
        self.txt_line_start_x.setText("0.0")
        self.txt_line_start_y.setText("0.0")
        self.txt_line_length.setText("100.0")
        self.txt_line_angle.setText("0.0")
        self.cmb_line_angle_space.setCurrentIndex(0)
        self.cmb_line_ref_relationship.setCurrentIndex(0)
        self.txt_line_ref_offset.setText("0.0")
        self._sync_line_reference_controls()
        self.txt_circle_cx.setText("0.0")
        self.txt_circle_cy.setText("0.0")
        self.cmb_circle_size_mode.setCurrentIndex(0)
        self.txt_circle_value.setText("50.0")
        self.txt_rect_ox.setText("0.0")
        self.txt_rect_oy.setText("0.0")
        self.txt_rect_width.setText("100.0")
        self.txt_rect_height.setText("60.0")

    def reset_construction_inputs(self) -> None:
        """Reset all numeric construction parameter inputs to defaults and clear errors."""
        self._updating_ui = True
        try:
            self._reset_construction_fields()
            self.clear_picked_anchor()
            self.clear_reference_line(emit_signal=True)
            self.invalidate_preview(clear_feedback=True)
        finally:
            self._updating_ui = False

    def current_construction_fingerprint(self) -> tuple[Any, ...]:
        """Return a canonical fingerprint of all active construction inputs, calibration, and image."""
        g_type = self.cmb_const_type.currentData()
        mode = str(self.cmb_const_mode.currentData() or "numeric")
        unit = self.cmb_const_unit.currentData()
        unit_val = unit.value if isinstance(unit, MeasurementUnit) else str(unit)
        angle_phys = (
            bool(self.cmb_line_angle_space.currentData()) if g_type == GeometryType.LINE else False
        )
        needs_cal = unit != MeasurementUnit.PIXEL or angle_phys
        cal_fp = self._calibration_fingerprint if needs_cal else None
        anchor_fp = (
            (
                self._picked_anchor.image_id,
                self._picked_anchor.position_px.x,
                self._picked_anchor.position_px.y,
                self._picked_anchor.resolution.winning_constraint.value,
            )
            if self._picked_anchor is not None
            else None
        )
        base: tuple[Any, ...] = (
            g_type.value if isinstance(g_type, GeometryType) else str(g_type),
            mode,
            unit_val,
            self._active_image_id,
            cal_fp,
            anchor_fp,
        )
        if g_type == GeometryType.POINT:
            return base + (self.txt_pt_x.text().strip(), self.txt_pt_y.text().strip())
        if g_type == GeometryType.LINE:
            ref = self._reference_line_snapshot
            ref_fp = (
                (
                    ref.geometry_id,
                    ref.image_id,
                    ref.start.x,
                    ref.start.y,
                    ref.end.x,
                    ref.end.y,
                )
                if ref is not None
                else None
            )
            if ref is not None:
                rel = self._current_ref_relationship()
                rel_val = rel.value
                dir_val = int(self.cmb_line_ref_direction.currentData() or 1)
                off_txt = (
                    self.txt_line_ref_offset.text().strip()
                    if rel == LineAngleRelationship.RELATIVE_ANGLE
                    else ""
                )
                return base + (
                    self.txt_line_start_x.text().strip(),
                    self.txt_line_start_y.text().strip(),
                    self.txt_line_length.text().strip(),
                    ref_fp,
                    rel_val,
                    dir_val,
                    off_txt,
                    angle_phys,
                )
            return base + (
                self.txt_line_start_x.text().strip(),
                self.txt_line_start_y.text().strip(),
                self.txt_line_length.text().strip(),
                self.txt_line_angle.text().strip(),
                angle_phys,
            )
        if g_type == GeometryType.CIRCLE:
            return base + (
                self.txt_circle_cx.text().strip(),
                self.txt_circle_cy.text().strip(),
                str(self.cmb_circle_size_mode.currentData()),
                self.txt_circle_value.text().strip(),
            )
        if g_type == GeometryType.RECTANGLE:
            return base + (
                self.txt_rect_ox.text().strip(),
                self.txt_rect_oy.text().strip(),
                self.txt_rect_width.text().strip(),
                self.txt_rect_height.text().strip(),
            )
        return base

    def is_preview_fresh(self) -> bool:
        """Return True only if a validated preview matches all current inputs, calibration, and image."""
        return (
            self._previewed_fingerprint is not None
            and self._previewed_fingerprint == self.current_construction_fingerprint()
        )

    def mark_preview_valid(
        self,
        fingerprint: tuple[Any, ...] | None = None,
        *,
        summary_text: str = "",
    ) -> None:
        """Mark the current preview as fresh and eligible for Apply."""
        self._previewed_fingerprint = (
            fingerprint if fingerprint is not None else self.current_construction_fingerprint()
        )
        self.btn_const_apply.setEnabled(self.is_preview_fresh())
        self.set_construction_feedback("")
        summary = summary_text.strip()
        if summary:
            self.lbl_const_preview_summary.setText(summary)
            self.lbl_const_preview_summary.setVisible(True)
        else:
            self.lbl_const_preview_summary.clear()
            self.lbl_const_preview_summary.setVisible(False)

    def invalidate_preview(self, *, clear_feedback: bool = False) -> None:
        """Invalidate commit eligibility (e.g., on Cancel, Reset, Apply, or image switch)."""
        self._previewed_fingerprint = None
        self.btn_const_apply.setEnabled(False)
        self.lbl_const_preview_summary.clear()
        self.lbl_const_preview_summary.setVisible(False)
        if clear_feedback:
            self.set_construction_feedback("")

    def _sync_point_unit_labels(self) -> None:
        unit = self.cmb_const_unit.currentData()
        u_str = unit.value if isinstance(unit, MeasurementUnit) else (str(unit) if unit else "px")
        self.lbl_pt_x.setText(f"X ({u_str}):")
        self.lbl_pt_y.setText(f"Y ({u_str}):")

    def _active_anchor_fields(self) -> tuple[QLineEdit, QLineEdit] | None:
        g_type = self.cmb_const_type.currentData()
        if g_type == GeometryType.POINT:
            return (self.txt_pt_x, self.txt_pt_y)
        if g_type == GeometryType.LINE:
            return (self.txt_line_start_x, self.txt_line_start_y)
        if g_type == GeometryType.CIRCLE:
            return (self.txt_circle_cx, self.txt_circle_cy)
        if g_type == GeometryType.RECTANGLE:
            return (self.txt_rect_ox, self.txt_rect_oy)
        return None

    def set_anchor_pick_active(self, active: bool) -> None:
        """Synchronize the Pick Anchor button checked state without signal loops."""
        self.btn_const_pick_anchor.blockSignals(True)
        self.btn_const_pick_anchor.setChecked(bool(active))
        self.btn_const_pick_anchor.blockSignals(False)

    def clear_picked_anchor(self) -> None:
        """Clear any viewport-acquired anchor context and provenance indicator without clearing reference line."""
        self._picked_anchor = None
        self._picked_anchor_texts = {}
        self.lbl_const_anchor_status.setText("")
        self.lbl_const_anchor_status.setVisible(False)
        self.btn_const_clear_anchor.setVisible(False)
        self.set_anchor_pick_active(False)

    def apply_picked_anchor(
        self,
        resolution: DraftingPointResolution,
        *,
        image_id: str | None,
        calibration: Any = None,
    ) -> None:
        """Populate numeric construction anchor fields while preserving exact float64 pixel coordinates."""
        self.set_anchor_pick_active(False)
        if image_id != self._active_image_id:
            self.clear_picked_anchor()
            return
        fields = self._active_anchor_fields()
        if fields is None:
            return
        pos_px = resolution.resolved_position
        self._picked_anchor = PickedAnchorContext(
            image_id=image_id,
            position_px=pos_px,
            resolution=resolution,
        )
        g_type = self.cmb_const_type.currentData()
        unit = self.cmb_const_unit.currentData()
        disp_x, disp_y = pos_px.x, pos_px.y
        if (
            g_type == GeometryType.POINT
            and unit != MeasurementUnit.PIXEL
            and calibration is not None
            and getattr(calibration, "is_valid", False)
        ):
            phys_pt = calibration.point_to_unit(pos_px, unit)
            disp_x, disp_y = phys_pt.x, phys_pt.y

        sx = self._fmt_ref_display(disp_x)
        sy = self._fmt_ref_display(disp_y)
        self._updating_ui = True
        try:
            fields[0].setText(sx)
            fields[1].setText(sy)
            self._picked_anchor_texts = {"x": sx, "y": sy}
        finally:
            self._updating_ui = False

        tag = format_constraint_label(resolution)
        if tag == "Raw" or tag is None:
            tag = "Viewport Pick"
        self.lbl_const_anchor_status.setText(f"Anchor: {tag}")
        self.lbl_const_anchor_status.setVisible(True)
        self.btn_const_clear_anchor.setVisible(True)
        self.invalidate_preview(clear_feedback=True)

    def _on_pick_anchor_toggled(self, checked: bool) -> None:
        if self._updating_ui:
            return
        self.anchor_pick_requested.emit(bool(checked))

    def _on_clear_anchor_clicked(self) -> None:
        if self._updating_ui:
            return
        if self.btn_const_pick_anchor.isChecked():
            self.anchor_pick_requested.emit(False)
        self.clear_picked_anchor()
        self._on_const_input_modified()

    @property
    def reference_line_snapshot(self) -> ReferenceLineSnapshot | None:
        """Return the currently selected angular ReferenceLineSnapshot, if any."""
        return self._reference_line_snapshot

    def set_reference_line_pick_active(self, active: bool) -> None:
        """Synchronize the Pick Reference Line button checked state without signal loops."""
        self.btn_const_pick_ref_line.blockSignals(True)
        self.btn_const_pick_ref_line.setChecked(bool(active))
        self.btn_const_pick_ref_line.blockSignals(False)

    def apply_reference_line_snapshot(
        self,
        snapshot: ReferenceLineSnapshot,
        *,
        label: str = "",
    ) -> None:
        """Store an immutable angular reference line snapshot without disturbing picked anchor."""
        self.set_reference_line_pick_active(False)
        if snapshot.image_id != self._active_image_id:
            self.clear_reference_line(emit_signal=True)
            return
        self._reference_line_snapshot = snapshot
        self._reference_line_label = label.strip()
        ident = (
            f"{self._reference_line_label} ({snapshot.geometry_id})"
            if self._reference_line_label
            else snapshot.geometry_id
        )
        self.lbl_const_ref_line_status.setText(
            f"Reference: {ident} — {snapshot.reference_orientation_deg:.2f}°"
        )
        self.lbl_const_ref_line_status.setStyleSheet("color: #22D3EE; font-size: 11px;")
        self.btn_const_clear_ref_line.setEnabled(True)
        self._sync_line_reference_controls()
        self.invalidate_preview(clear_feedback=True)

    def clear_reference_line(self, *, emit_signal: bool = True) -> None:
        """Clear angular reference line without disturbing picked anchor coordinates or provenance."""
        had_ref = self._reference_line_snapshot is not None
        self._reference_line_snapshot = None
        self._reference_line_label = ""
        self.lbl_const_ref_line_status.setText("Reference: None (direct angle)")
        self.lbl_const_ref_line_status.setStyleSheet("color: #8B949E; font-size: 11px;")
        self.btn_const_clear_ref_line.setEnabled(False)
        self.set_reference_line_pick_active(False)
        self._sync_line_reference_controls()
        if had_ref:
            self.invalidate_preview(clear_feedback=True)
        if emit_signal:
            self.reference_line_cleared.emit()

    def _current_ref_relationship(self) -> LineAngleRelationship:
        raw = self.cmb_line_ref_relationship.currentData()
        if isinstance(raw, LineAngleRelationship):
            return raw
        try:
            return LineAngleRelationship(str(raw))
        except ValueError:
            return LineAngleRelationship.PARALLEL

    def _sync_line_reference_controls(self) -> None:
        """Show/hide direct-angle vs reference-relationship controls contextually."""
        has_ref = self._reference_line_snapshot is not None
        self.lbl_line_angle.setVisible(not has_ref)
        self.txt_line_angle.setVisible(not has_ref)
        self.const_ref_rel_container.setVisible(has_ref)

        rel = self._current_ref_relationship()
        is_relative = rel == LineAngleRelationship.RELATIVE_ANGLE
        self.lbl_line_ref_direction.setVisible(not is_relative)
        self.cmb_line_ref_direction.setVisible(not is_relative)
        self.lbl_line_ref_offset.setVisible(is_relative)
        self.txt_line_ref_offset.setVisible(is_relative)

        if not is_relative:
            prev_dir = self.cmb_line_ref_direction.currentData()
            self.cmb_line_ref_direction.blockSignals(True)
            try:
                self.cmb_line_ref_direction.clear()
                if rel == LineAngleRelationship.PERPENDICULAR:
                    self.cmb_line_ref_direction.addItem("Clockwise (+90°)", 1)
                    self.cmb_line_ref_direction.addItem("Counterclockwise (-90°)", -1)
                else:
                    self.cmb_line_ref_direction.addItem("Forward", 1)
                    self.cmb_line_ref_direction.addItem("Reverse", -1)
                if prev_dir in (1, -1):
                    idx = 0 if prev_dir == 1 else 1
                    self.cmb_line_ref_direction.setCurrentIndex(idx)
            finally:
                self.cmb_line_ref_direction.blockSignals(False)

    def _on_pick_ref_line_toggled(self, checked: bool) -> None:
        if self._updating_ui:
            return
        self.reference_line_pick_requested.emit(bool(checked))

    def _on_clear_ref_line_clicked(self) -> None:
        if self._updating_ui:
            return
        if self.btn_const_pick_ref_line.isChecked():
            self.reference_line_pick_requested.emit(False)
        self.clear_reference_line(emit_signal=True)

    def _on_line_ref_relationship_changed(self, _index: int) -> None:
        self._sync_line_reference_controls()
        self._on_const_input_modified()

    def _on_const_input_modified(self, *_args: object) -> None:
        if not self._updating_ui and self._picked_anchor is not None:
            fields = self._active_anchor_fields()
            if fields is not None and (
                fields[0].text().strip() != self._picked_anchor_texts.get("x")
                or fields[1].text().strip() != self._picked_anchor_texts.get("y")
            ):
                self.clear_picked_anchor()
        if self._previewed_fingerprint is None:
            self.btn_const_apply.setEnabled(False)
            return
        if self.is_preview_fresh():
            self.btn_const_apply.setEnabled(True)
            self.set_construction_feedback("")
        else:
            self.btn_const_apply.setEnabled(False)
            self.set_construction_feedback(
                "Preview is outdated — click Preview before Apply.",
                is_error=False,
            )

    def _sync_const_param_page(self) -> None:
        g_type = self.cmb_const_type.currentData()
        idx_map = {
            GeometryType.POINT: 0,
            GeometryType.LINE: 1,
            GeometryType.CIRCLE: 2,
            GeometryType.RECTANGLE: 3,
        }
        self.const_param_stack.setCurrentIndex(idx_map.get(g_type, 1))

    @staticmethod
    def _tool_mode_for_geometry_type(g_type: GeometryType) -> GeometryToolMode:
        return {
            GeometryType.POINT: GeometryToolMode.POINT,
            GeometryType.LINE: GeometryToolMode.LINE,
            GeometryType.CIRCLE: GeometryToolMode.CIRCLE,
            GeometryType.RECTANGLE: GeometryToolMode.RECTANGLE,
        }.get(g_type, GeometryToolMode.NONE)

    @staticmethod
    def _parse_float_field(widget: QLineEdit, field_name: str) -> float:
        raw = widget.text().strip()
        if not raw:
            raise ValueError(f"{field_name} is required.")
        try:
            val = float(raw)
        except ValueError as exc:
            raise ValueError(f"{field_name} must be a valid number, got {raw!r}.") from exc
        if not math.isfinite(val):
            raise ValueError(f"{field_name} must be finite (cannot be NaN or Inf).")
        return val

    def _build_construction_payload(self) -> dict[str, Any]:
        g_type = self.cmb_const_type.currentData()
        unit = self.cmb_const_unit.currentData()
        if unit != MeasurementUnit.PIXEL and not self._calibration_valid:
            raise ValueError(
                f"Physical-unit construction in '{unit.value}' requires a valid calibration."
            )
        payload: dict[str, Any] = {
            "geometry_type": g_type,
            "unit": unit,
        }
        if g_type == GeometryType.POINT:
            payload["x"] = self._parse_float_field(self.txt_pt_x, "X")
            payload["y"] = self._parse_float_field(self.txt_pt_y, "Y")
        elif g_type == GeometryType.LINE:
            angle_phys = bool(self.cmb_line_angle_space.currentData())
            if angle_phys and not self._calibration_valid:
                raise ValueError("Physical-space angle requires a valid calibration.")
            payload["start_x"] = self._parse_float_field(self.txt_line_start_x, "Start X")
            payload["start_y"] = self._parse_float_field(self.txt_line_start_y, "Start Y")
            payload["length"] = self._parse_float_field(self.txt_line_length, "Length")
            payload["angle_in_physical_space"] = angle_phys
            if self._reference_line_snapshot is not None:
                rel = self._current_ref_relationship()
                direction = int(self.cmb_line_ref_direction.currentData() or 1)
                if rel == LineAngleRelationship.RELATIVE_ANGLE:
                    offset = self._parse_float_field(self.txt_line_ref_offset, "Angle Offset")
                    if offset < -360.0 or offset > 360.0:
                        raise ValueError("Angle Offset must be between -360° and +360°.")
                else:
                    offset = 0.0
                payload["reference_line"] = self._reference_line_snapshot
                payload["reference_line_label"] = self._reference_line_label
                payload["relationship"] = rel
                payload["direction"] = direction
                payload["angular_offset_deg"] = offset
            else:
                payload["angle_deg"] = self._parse_float_field(self.txt_line_angle, "Angle")
        elif g_type == GeometryType.CIRCLE:
            payload["center_x"] = self._parse_float_field(self.txt_circle_cx, "Center X")
            payload["center_y"] = self._parse_float_field(self.txt_circle_cy, "Center Y")
            payload["size_mode"] = str(self.cmb_circle_size_mode.currentData())
            payload["value"] = self._parse_float_field(self.txt_circle_value, "Circle size")
        elif g_type == GeometryType.RECTANGLE:
            payload["origin_x"] = self._parse_float_field(self.txt_rect_ox, "Origin X")
            payload["origin_y"] = self._parse_float_field(self.txt_rect_oy, "Origin Y")
            payload["width"] = self._parse_float_field(self.txt_rect_width, "Width")
            payload["height"] = self._parse_float_field(self.txt_rect_height, "Height")
        if (
            self._picked_anchor is not None
            and self._picked_anchor.image_id == self._active_image_id
        ):
            payload["picked_anchor"] = self._picked_anchor
        return payload

    def _on_const_type_changed(self, _index: int) -> None:
        if not self._updating_ui:
            if self.btn_const_pick_anchor.isChecked():
                self.anchor_pick_requested.emit(False)
            if self.btn_const_pick_ref_line.isChecked():
                self.reference_line_pick_requested.emit(False)
                self.set_reference_line_pick_active(False)
            self.clear_picked_anchor()
        self._sync_const_param_page()
        self._on_const_input_modified()
        if not self._updating_ui and self.cmb_const_mode.currentData() == "interactive":
            g_type = self.cmb_const_type.currentData()
            self.construction_mode_changed.emit(
                "interactive", self._tool_mode_for_geometry_type(g_type)
            )

    def _on_const_mode_changed(self, _index: int) -> None:
        mode = str(self.cmb_const_mode.currentData() or "numeric")
        is_numeric = mode == "numeric"
        if not self._updating_ui and not is_numeric:
            if self.btn_const_pick_anchor.isChecked():
                self.anchor_pick_requested.emit(False)
            if self.btn_const_pick_ref_line.isChecked():
                self.reference_line_pick_requested.emit(False)
                self.set_reference_line_pick_active(False)
            self.clear_picked_anchor()
        self.const_numeric_container.setVisible(is_numeric)
        self.lbl_const_interactive_hint.setVisible(not is_numeric)
        self._on_const_input_modified()
        if not self._updating_ui:
            g_type = self.cmb_const_type.currentData()
            tool_mode = (
                GeometryToolMode.NONE
                if is_numeric
                else self._tool_mode_for_geometry_type(g_type)
            )
            self.construction_mode_changed.emit(mode, tool_mode)

    def _on_const_unit_changed(self, _index: int) -> None:
        self._sync_point_unit_labels()
        self._on_const_input_modified()

    def _on_const_preview_clicked(self) -> None:
        if self._updating_ui or self.cmb_const_mode.currentData() != "numeric":
            return
        try:
            payload = self._build_construction_payload()
        except ValueError as exc:
            self.set_construction_feedback(str(exc), is_error=True)
            return
        payload["_fingerprint"] = self.current_construction_fingerprint()
        self.set_construction_feedback("")
        self.construction_preview_requested.emit(payload)

    def _on_const_apply_clicked(self) -> None:
        if self._updating_ui or self.cmb_const_mode.currentData() != "numeric":
            return
        if not self.is_preview_fresh():
            self.btn_const_apply.setEnabled(False)
            self.set_construction_feedback(
                "Preview is missing or outdated — click Preview before Apply.",
                is_error=True,
            )
            return
        try:
            payload = self._build_construction_payload()
        except ValueError as exc:
            self.set_construction_feedback(str(exc), is_error=True)
            return
        payload["_fingerprint"] = self.current_construction_fingerprint()
        self.construction_apply_requested.emit(payload)

    def _on_const_cancel_clicked(self) -> None:
        if self._updating_ui:
            return
        if self.btn_const_pick_anchor.isChecked():
            self.anchor_pick_requested.emit(False)
            self.set_anchor_pick_active(False)
        if self.btn_const_pick_ref_line.isChecked():
            self.reference_line_pick_requested.emit(False)
            self.set_reference_line_pick_active(False)
        self.invalidate_preview(clear_feedback=True)
        self.construction_cancel_requested.emit()

    def _on_const_reset_clicked(self) -> None:
        if self._updating_ui:
            return
        if self.btn_const_pick_anchor.isChecked():
            self.anchor_pick_requested.emit(False)
        if self.btn_const_pick_ref_line.isChecked():
            self.reference_line_pick_requested.emit(False)
        self.clear_picked_anchor()
        self.clear_reference_line(emit_signal=True)
        self.reset_construction_inputs()

    # ------------------------------------------------------------------
    # Numeric Refinement Helpers & Slots (Phase 6.10.5E)
    # ------------------------------------------------------------------

    @staticmethod
    def _geometry_signature(g: GeometryObject) -> tuple[Any, ...]:
        spec_sig = (
            (
                g.definition_spec.input_mode.value,
                g.definition_spec.unit.value,
                tuple(sorted(g.definition_spec.parameters.items())),
                g.definition_spec.calibration_id,
                g.definition_spec.calibration_version,
            )
            if g.definition_spec is not None
            else None
        )
        base: tuple[Any, ...] = (g.geometry_id, g.geometry_type.value, bool(g.locked), spec_sig)
        if isinstance(g, PointGeometry):
            return base + (float(g.position.x), float(g.position.y))
        if isinstance(g, LineGeometry):
            return base + (float(g.start.x), float(g.start.y), float(g.end.x), float(g.end.y))
        if isinstance(g, CircleGeometry):
            return base + (float(g.center.x), float(g.center.y), float(g.radius))
        if isinstance(g, RectangleGeometry):
            return base + (
                float(g.origin.x),
                float(g.origin.y),
                float(g.width),
                float(g.height),
            )
        return base

    def set_refinement_feedback(self, message: str, *, is_error: bool = False) -> None:
        text = message.strip()
        if not text:
            self.lbl_ref_error.clear()
            self.lbl_ref_error.setVisible(False)
            return
        color = "#F87171" if is_error else "#8B949E"
        self.lbl_ref_error.setStyleSheet(f"color: {color}; font-size: 11px;")
        self.lbl_ref_error.setText(text)
        self.lbl_ref_error.setVisible(True)

    def _sync_ref_point_unit_labels(self) -> None:
        unit = self.cmb_ref_unit.currentData()
        u_str = unit.value if isinstance(unit, MeasurementUnit) else (str(unit) if unit else "px")
        self.lbl_ref_pt_x.setText(f"X ({u_str}):")
        self.lbl_ref_pt_y.setText(f"Y ({u_str}):")

    @staticmethod
    def _fmt_ref_display(value: float) -> str:
        return f"{value:.4f}".rstrip("0").rstrip(".") or "0.0"

    def _populate_refinement_from_geometry(self, g: GeometryObject) -> None:
        self.cmb_ref_unit.setCurrentIndex(0)  # Reset to px to avoid silent unit reinterpretation
        self._sync_ref_point_unit_labels()
        self.lbl_ref_target.setText(f"{g.geometry_type.value.capitalize()} ({g.geometry_id})")
        self._ref_initial_texts = {}
        if isinstance(g, PointGeometry):
            self.ref_param_stack.setCurrentIndex(0)
            sx = self._fmt_ref_display(g.position.x)
            sy = self._fmt_ref_display(g.position.y)
            self.txt_ref_pt_x.setText(sx)
            self.txt_ref_pt_y.setText(sy)
            self._ref_initial_texts = {"pt_x": sx, "pt_y": sy}
        elif isinstance(g, LineGeometry):
            self.ref_param_stack.setCurrentIndex(1)
            sx = self._fmt_ref_display(g.start.x)
            sy = self._fmt_ref_display(g.start.y)
            length_px = g.start.distance_to(g.end)
            angle_deg = math.degrees(math.atan2(g.end.y - g.start.y, g.end.x - g.start.x)) % 360.0
            sl = self._fmt_ref_display(length_px)
            sa = self._fmt_ref_display(angle_deg)
            self.txt_ref_line_start_x.setText(sx)
            self.txt_ref_line_start_y.setText(sy)
            self.txt_ref_line_length.setText(sl)
            self.txt_ref_line_angle.setText(sa)
            self.cmb_ref_line_angle_space.setCurrentIndex(0)
            self._ref_initial_texts = {
                "line_sx": sx,
                "line_sy": sy,
                "line_len": sl,
                "line_ang": sa,
            }
        elif isinstance(g, CircleGeometry):
            self.ref_param_stack.setCurrentIndex(2)
            cx = self._fmt_ref_display(g.center.x)
            cy = self._fmt_ref_display(g.center.y)
            sr = self._fmt_ref_display(g.radius)
            self.txt_ref_circle_cx.setText(cx)
            self.txt_ref_circle_cy.setText(cy)
            self.cmb_ref_circle_size_mode.setCurrentIndex(0)
            self.txt_ref_circle_value.setText(sr)
            self._ref_initial_texts = {"circle_cx": cx, "circle_cy": cy, "circle_val": sr}
        elif isinstance(g, RectangleGeometry):
            self.ref_param_stack.setCurrentIndex(3)
            ox = self._fmt_ref_display(g.origin.x)
            oy = self._fmt_ref_display(g.origin.y)
            sw = self._fmt_ref_display(g.width)
            sh = self._fmt_ref_display(g.height)
            self.txt_ref_rect_ox.setText(ox)
            self.txt_ref_rect_oy.setText(oy)
            self.txt_ref_rect_width.setText(sw)
            self.txt_ref_rect_height.setText(sh)
            self._ref_initial_texts = {"rect_ox": ox, "rect_oy": oy, "rect_w": sw, "rect_h": sh}

    def _set_refinement_controls_enabled(self, editable: bool) -> None:
        self.cmb_ref_unit.setEnabled(editable)
        self.ref_param_stack.setEnabled(editable)
        self.btn_ref_preview.setEnabled(editable)
        self.btn_ref_reset.setEnabled(editable)
        if not editable:
            self.btn_ref_apply.setEnabled(False)

    def _refresh_refinement_for_selection(self, selected_geometries: Sequence[GeometryObject]) -> None:
        count = len(selected_geometries)
        if count != 1:
            self._ref_source_geometry = None
            self._ref_source_signature = None
            self.ref_stack.setCurrentIndex(0)
            self.lbl_ref_empty.setText(
                "Select a single geometry object to refine"
                if count == 0
                else "Multi-selection: select a single object to refine"
            )
            self.invalidate_refinement_preview(clear_feedback=True)
            return

        g = selected_geometries[0]
        if not isinstance(g, (PointGeometry, LineGeometry, CircleGeometry, RectangleGeometry)):
            self._ref_source_geometry = None
            self._ref_source_signature = None
            self.ref_stack.setCurrentIndex(0)
            self.lbl_ref_empty.setText("Selected geometry type does not support numeric refinement")
            self.invalidate_refinement_preview(clear_feedback=True)
            return

        self.ref_stack.setCurrentIndex(1)
        new_sig = self._geometry_signature(g)
        if new_sig != self._ref_source_signature:
            self._ref_source_geometry = copy.deepcopy(g)
            self._ref_source_signature = new_sig
            self._populate_refinement_from_geometry(g)
            self.invalidate_refinement_preview(clear_feedback=True)

        editable = not g.locked
        self._set_refinement_controls_enabled(editable)
        if g.locked:
            self.set_refinement_feedback("Geometry is locked — unlock to refine.", is_error=False)

    def current_refinement_fingerprint(self) -> tuple[Any, ...] | None:
        g = self._ref_source_geometry
        if g is None or self._ref_source_signature is None:
            return None
        unit = self.cmb_ref_unit.currentData()
        unit_val = unit.value if isinstance(unit, MeasurementUnit) else str(unit)
        cal_fp = self._calibration_fingerprint if unit != MeasurementUnit.PIXEL else None
        base: tuple[Any, ...] = (
            self._ref_source_signature,
            self._active_image_id,
            unit_val,
            cal_fp,
        )
        if isinstance(g, PointGeometry):
            return base + (self.txt_ref_pt_x.text().strip(), self.txt_ref_pt_y.text().strip())
        if isinstance(g, LineGeometry):
            return base + (
                self.txt_ref_line_start_x.text().strip(),
                self.txt_ref_line_start_y.text().strip(),
                self.txt_ref_line_length.text().strip(),
                self.txt_ref_line_angle.text().strip(),
                bool(self.cmb_ref_line_angle_space.currentData()),
            )
        if isinstance(g, CircleGeometry):
            return base + (
                self.txt_ref_circle_cx.text().strip(),
                self.txt_ref_circle_cy.text().strip(),
                str(self.cmb_ref_circle_size_mode.currentData()),
                self.txt_ref_circle_value.text().strip(),
            )
        if isinstance(g, RectangleGeometry):
            return base + (
                self.txt_ref_rect_ox.text().strip(),
                self.txt_ref_rect_oy.text().strip(),
                self.txt_ref_rect_width.text().strip(),
                self.txt_ref_rect_height.text().strip(),
            )
        return base

    def is_refinement_preview_fresh(self) -> bool:
        cur_fp = self.current_refinement_fingerprint()
        return (
            self._ref_previewed_fingerprint is not None
            and cur_fp is not None
            and self._ref_previewed_fingerprint == cur_fp
        )

    def mark_refinement_preview_valid(self, fingerprint: tuple[Any, ...] | None = None) -> None:
        self._ref_previewed_fingerprint = (
            fingerprint if fingerprint is not None else self.current_refinement_fingerprint()
        )
        self.btn_ref_apply.setEnabled(self.is_refinement_preview_fresh())
        self.set_refinement_feedback("")

    def invalidate_refinement_preview(self, *, clear_feedback: bool = False) -> None:
        self._ref_previewed_fingerprint = None
        self.btn_ref_apply.setEnabled(False)
        if clear_feedback:
            self.set_refinement_feedback("")

    def _on_ref_input_modified(self, *_args: object) -> None:
        if self._ref_previewed_fingerprint is None:
            self.btn_ref_apply.setEnabled(False)
            return
        if self.is_refinement_preview_fresh():
            self.btn_ref_apply.setEnabled(True)
            self.set_refinement_feedback("")
        else:
            self.btn_ref_apply.setEnabled(False)
            self.set_refinement_feedback(
                "Refinement preview is outdated — click Preview before Apply.",
                is_error=False,
            )

    def _on_ref_unit_changed(self, _index: int) -> None:
        self._sync_ref_point_unit_labels()
        self._on_ref_input_modified()

    def _is_ref_field_modified(self, key: str, field: QLineEdit) -> bool:
        return field.text().strip() != self._ref_initial_texts.get(key, "")

    def _build_refinement_payload(self) -> dict[str, Any]:
        g = self._ref_source_geometry
        if g is None:
            raise ValueError("No geometry object selected for refinement.")
        if g.locked:
            raise ValueError(f"Geometry '{g.geometry_id}' is locked and cannot be refined.")
        unit = self.cmb_ref_unit.currentData()
        unit_label = unit.value if isinstance(unit, MeasurementUnit) else str(unit)
        if unit != MeasurementUnit.PIXEL and not self._calibration_valid:
            raise ValueError(
                f"Physical-unit refinement in '{unit_label}' requires a valid calibration."
            )
        payload: dict[str, Any] = {
            "geometry_id": g.geometry_id,
            "geometry_type": g.geometry_type,
            "unit": unit,
        }
        if isinstance(g, PointGeometry):
            payload["x"] = (
                self._parse_float_field(self.txt_ref_pt_x, "X")
                if self._is_ref_field_modified("pt_x", self.txt_ref_pt_x)
                else None
            )
            payload["y"] = (
                self._parse_float_field(self.txt_ref_pt_y, "Y")
                if self._is_ref_field_modified("pt_y", self.txt_ref_pt_y)
                else None
            )
        elif isinstance(g, LineGeometry):
            payload["start_x"] = (
                self._parse_float_field(self.txt_ref_line_start_x, "Start X")
                if self._is_ref_field_modified("line_sx", self.txt_ref_line_start_x)
                else None
            )
            payload["start_y"] = (
                self._parse_float_field(self.txt_ref_line_start_y, "Start Y")
                if self._is_ref_field_modified("line_sy", self.txt_ref_line_start_y)
                else None
            )
            payload["length"] = (
                self._parse_float_field(self.txt_ref_line_length, "Length")
                if self._is_ref_field_modified("line_len", self.txt_ref_line_length)
                else None
            )
            payload["angle_deg"] = (
                self._parse_float_field(self.txt_ref_line_angle, "Angle")
                if self._is_ref_field_modified("line_ang", self.txt_ref_line_angle)
                else None
            )
            payload["angle_in_physical_space"] = bool(self.cmb_ref_line_angle_space.currentData())
        elif isinstance(g, CircleGeometry):
            size_mode = str(self.cmb_ref_circle_size_mode.currentData())
            size_modified = (
                self._is_ref_field_modified("circle_val", self.txt_ref_circle_value)
                or size_mode != "radius"
            )
            payload["center_x"] = (
                self._parse_float_field(self.txt_ref_circle_cx, "Center X")
                if self._is_ref_field_modified("circle_cx", self.txt_ref_circle_cx)
                else None
            )
            payload["center_y"] = (
                self._parse_float_field(self.txt_ref_circle_cy, "Center Y")
                if self._is_ref_field_modified("circle_cy", self.txt_ref_circle_cy)
                else None
            )
            payload["size_mode"] = size_mode
            payload["value"] = (
                self._parse_float_field(self.txt_ref_circle_value, "Circle size")
                if size_modified
                else None
            )
        elif isinstance(g, RectangleGeometry):
            payload["origin_x"] = (
                self._parse_float_field(self.txt_ref_rect_ox, "Origin X")
                if self._is_ref_field_modified("rect_ox", self.txt_ref_rect_ox)
                else None
            )
            payload["origin_y"] = (
                self._parse_float_field(self.txt_ref_rect_oy, "Origin Y")
                if self._is_ref_field_modified("rect_oy", self.txt_ref_rect_oy)
                else None
            )
            payload["width"] = (
                self._parse_float_field(self.txt_ref_rect_width, "Width")
                if self._is_ref_field_modified("rect_w", self.txt_ref_rect_width)
                else None
            )
            payload["height"] = (
                self._parse_float_field(self.txt_ref_rect_height, "Height")
                if self._is_ref_field_modified("rect_h", self.txt_ref_rect_height)
                else None
            )
        return payload

    def _on_ref_preview_clicked(self) -> None:
        if self._updating_ui or self._ref_source_geometry is None:
            return
        try:
            payload = self._build_refinement_payload()
        except ValueError as exc:
            self.set_refinement_feedback(str(exc), is_error=True)
            return
        payload["_fingerprint"] = self.current_refinement_fingerprint()
        self.set_refinement_feedback("")
        self.refinement_preview_requested.emit(payload)

    def _on_ref_apply_clicked(self) -> None:
        if self._updating_ui or self._ref_source_geometry is None:
            return
        if not self.is_refinement_preview_fresh():
            self.btn_ref_apply.setEnabled(False)
            self.set_refinement_feedback(
                "Refinement preview is missing or outdated — click Preview before Apply.",
                is_error=True,
            )
            return
        try:
            payload = self._build_refinement_payload()
        except ValueError as exc:
            self.set_refinement_feedback(str(exc), is_error=True)
            return
        payload["_fingerprint"] = self.current_refinement_fingerprint()
        self.refinement_apply_requested.emit(payload)

    def _on_ref_cancel_clicked(self) -> None:
        if self._updating_ui:
            return
        self.invalidate_refinement_preview(clear_feedback=True)
        self.refinement_cancel_requested.emit()

    def _on_ref_reset_clicked(self) -> None:
        if self._updating_ui or self._ref_source_geometry is None:
            return
        self._updating_ui = True
        try:
            self._populate_refinement_from_geometry(self._ref_source_geometry)
            self.invalidate_refinement_preview(clear_feedback=True)
        finally:
            self._updating_ui = False
        self.refinement_cancel_requested.emit()

    # ------------------------------------------------------------------
    # Reference Dimension Assignment Helpers & Slots (Phase 6.10.5F)
    # ------------------------------------------------------------------

    def set_reference_dimension_feedback(self, message: str, *, is_error: bool = False) -> None:
        text = message.strip()
        if not text:
            self.lbl_refdim_error.clear()
            self.lbl_refdim_error.setVisible(False)
            return
        color = "#F87171" if is_error else "#8B949E"
        self.lbl_refdim_error.setStyleSheet(f"color: {color}; font-size: 11px;")
        self.lbl_refdim_error.setText(text)
        self.lbl_refdim_error.setVisible(True)

    def _set_refdim_controls_enabled(self, editable: bool, *, has_assignment: bool) -> None:
        for w in (
            self.cmb_refdim_property,
            self.txt_refdim_value,
            self.cmb_refdim_unit,
            self.txt_refdim_id,
            self.txt_refdim_desc,
            self.txt_refdim_source,
            self.txt_refdim_cert,
            self.txt_refdim_uncertainty,
            self.txt_refdim_operator,
            self.btn_refdim_assign,
        ):
            w.setEnabled(editable)
        self.btn_refdim_clear.setEnabled(editable and has_assignment)

    def _refresh_reference_dimension_for_selection(
        self, selected_geometries: Sequence[GeometryObject]
    ) -> None:
        count = len(selected_geometries)
        if count == 0:
            self._refdim_target_geometry = None
            self.refdim_stack.setCurrentIndex(0)
            self.lbl_refdim_empty.setText(
                "Select a single Line, Circle, or Rectangle to assign a reference dimension"
            )
            self.set_reference_dimension_feedback("")
            return
        if count > 1:
            self._refdim_target_geometry = None
            self.refdim_stack.setCurrentIndex(0)
            self.lbl_refdim_empty.setText(
                "Multi-selection: select a single object to manage reference dimension assignment"
            )
            self.set_reference_dimension_feedback("")
            return

        g = selected_geometries[0]
        allowed = ALLOWED_REFERENCE_PROPERTIES_BY_TYPE.get(g.geometry_type, ())
        if not allowed:
            self._refdim_target_geometry = None
            self.refdim_stack.setCurrentIndex(0)
            self.lbl_refdim_empty.setText(
                f"{g.geometry_type.value.capitalize()} geometry does not support reference dimension assignment"
            )
            self.set_reference_dimension_feedback("")
            return

        self._refdim_target_geometry = copy.deepcopy(g)
        self.refdim_stack.setCurrentIndex(1)
        self.set_reference_dimension_feedback("")

        self.cmb_refdim_property.clear()
        for prop in allowed:
            self.cmb_refdim_property.addItem(prop.value.capitalize(), prop)

        ref = g.reference_dimension
        if ref is not None:
            if ref.calibration_id is None:
                self.lbl_refdim_status.setText(
                    "Status: Reference assigned (no active calibration)"
                )
            else:
                self.lbl_refdim_status.setText("Status: Reference assigned")
            if ref.dimension_property is not None:
                for idx in range(self.cmb_refdim_property.count()):
                    if self.cmb_refdim_property.itemData(idx) == ref.dimension_property:
                        self.cmb_refdim_property.setCurrentIndex(idx)
                        break
            self.txt_refdim_value.setText(f"{ref.assigned_value:g}")
            for idx in range(self.cmb_refdim_unit.count()):
                if self.cmb_refdim_unit.itemData(idx) == ref.unit:
                    self.cmb_refdim_unit.setCurrentIndex(idx)
                    break
            self.txt_refdim_id.setText(ref.reference_id or "")
            self.txt_refdim_desc.setText(ref.reference_description)
            self.txt_refdim_source.setText(ref.reference_source)
            self.txt_refdim_cert.setText(ref.certificate_reference)
            self.txt_refdim_uncertainty.setText(
                "" if ref.reference_uncertainty is None else f"{ref.reference_uncertainty:g}"
            )
            self.txt_refdim_operator.setText(ref.operator_identity or "")
            self.lbl_refdim_timestamp.setText(ref.assigned_at.strftime("%Y-%m-%d %H:%M:%S UTC"))
            self.lbl_refdim_cal_id.setText(ref.calibration_id or "None (uncalibrated)")
            self.lbl_refdim_cal_ver.setText(
                str(ref.calibration_version) if ref.calibration_version is not None else "—"
            )
            self.btn_refdim_assign.setText("Edit Assignment")
        else:
            self.lbl_refdim_status.setText("Status: No reference assigned")
            self.txt_refdim_value.clear()
            self.cmb_refdim_unit.setCurrentIndex(0)
            self.txt_refdim_id.clear()
            self.txt_refdim_desc.clear()
            self.txt_refdim_source.clear()
            self.txt_refdim_cert.clear()
            self.txt_refdim_uncertainty.clear()
            self.txt_refdim_operator.clear()
            self.lbl_refdim_timestamp.setText("—")
            self.lbl_refdim_cal_id.setText("—")
            self.lbl_refdim_cal_ver.setText("—")
            self.btn_refdim_assign.setText("Assign Reference")

        editable = not g.locked
        self._set_refdim_controls_enabled(editable, has_assignment=(ref is not None))
        if g.locked:
            self.set_reference_dimension_feedback(
                "Geometry is locked — unlock to edit reference assignment.", is_error=False
            )

    def _on_refdim_assign_clicked(self) -> None:
        if self._updating_ui or self._refdim_target_geometry is None:
            return
        g = self._refdim_target_geometry
        if g.locked:
            self.set_reference_dimension_feedback(
                "Geometry is locked — unlock to edit reference assignment.", is_error=True
            )
            return
        try:
            val = self._parse_float_field(self.txt_refdim_value, "Reference value")
            if val <= 0.0:
                raise ValueError("Reference value must be > 0.")
            unc_raw = self.txt_refdim_uncertainty.text().strip()
            uncertainty: float | None = None
            if unc_raw:
                uncertainty = self._parse_float_field(self.txt_refdim_uncertainty, "Uncertainty")
                if uncertainty < 0.0:
                    raise ValueError("Uncertainty must be >= 0.")
        except ValueError as exc:
            self.set_reference_dimension_feedback(str(exc), is_error=True)
            return

        prop = self.cmb_refdim_property.currentData()
        unit = self.cmb_refdim_unit.currentData()
        ref_id = self.txt_refdim_id.text().strip() or None
        operator = self.txt_refdim_operator.text().strip() or None
        payload: dict[str, Any] = {
            "assigned_value": val,
            "unit": unit,
            "dimension_property": prop,
            "reference_id": ref_id,
            "reference_description": self.txt_refdim_desc.text().strip(),
            "reference_source": self.txt_refdim_source.text().strip(),
            "certificate_reference": self.txt_refdim_cert.text().strip(),
            "reference_uncertainty": uncertainty,
            "operator_identity": operator,
        }
        self.set_reference_dimension_feedback("")
        self.reference_dimension_assign_requested.emit(g.geometry_id, payload)

    def _on_refdim_clear_clicked(self) -> None:
        if self._updating_ui or self._refdim_target_geometry is None:
            return
        g = self._refdim_target_geometry
        if g.locked:
            self.set_reference_dimension_feedback(
                "Geometry is locked — unlock to clear reference assignment.", is_error=True
            )
            return
        self.set_reference_dimension_feedback("")
        self.reference_dimension_clear_requested.emit(g.geometry_id)

    def refresh_properties(self, selected_geometries: Sequence[GeometryObject]) -> None:
        """Refresh Object Properties, Numeric Refinement, and Reference Dimension Assignment."""
        self._updating_ui = True
        try:
            self._refresh_refinement_for_selection(selected_geometries)
            self._refresh_reference_dimension_for_selection(selected_geometries)
            count = len(selected_geometries)
            if count == 0:
                self._current_single_id = None
                self._current_selected_ids = ()
                self.prop_stack.setCurrentIndex(0)
                return

            if count == 1:
                g = selected_geometries[0]
                same_obj = self._current_single_id == g.geometry_id
                self._current_single_id = g.geometry_id
                self._current_single_label = g.label
                self._current_selected_ids = (g.geometry_id,)
                self._current_color_hex = g.color
                self._current_single_appearance = copy.deepcopy(g.appearance)
                self._opacity_commit_timer.stop()
                self._pending_opacity_pct = None
                self.prop_stack.setCurrentIndex(1)

                if not (same_obj and self.txt_obj_name.hasFocus()):
                    self.txt_obj_name.setText(g.label)
                editable = not g.locked
                self.txt_obj_name.setEnabled(editable)
                self.btn_obj_color.setEnabled(editable)
                self.btn_obj_color.setText(g.color)
                self.btn_obj_color.setStyleSheet(
                    f"border-left: 14px solid {g.color}; text-align: left; padding-left: 6px;"
                )

                self.spn_obj_line_width.setValue(float(g.appearance.line_width_px))
                self.spn_obj_line_width.setEnabled(editable)
                for idx in range(self.cmb_obj_line_pattern.count()):
                    if self.cmb_obj_line_pattern.itemData(idx) == g.appearance.line_pattern:
                        self.cmb_obj_line_pattern.setCurrentIndex(idx)
                        break
                self.cmb_obj_line_pattern.setEnabled(editable)
                op_pct = int(round(float(g.appearance.opacity) * 100.0))
                self.sld_obj_opacity.setValue(op_pct)
                self.lbl_obj_opacity_val.setText(f"{op_pct}%")
                self.sld_obj_opacity.setEnabled(editable)

                self.chk_obj_visible.setChecked(bool(g.visible))
                self.chk_obj_locked.setChecked(bool(g.locked))

                self.lbl_obj_type.setText(g.geometry_type.value.capitalize())
                coords_txt, size_txt = self._format_geometry_coords_and_size(g)
                self.lbl_obj_coords.setText(coords_txt)
                self.lbl_obj_size.setText(size_txt)
                return

            # Multiple selection
            self._current_single_id = None
            self._current_selected_ids = tuple(g.geometry_id for g in selected_geometries)
            self.prop_stack.setCurrentIndex(2)
            self.lbl_multi_count.setText(f"{count} objects selected")

            compat = compatible_dimension_types(list(selected_geometries))
            self.cmb_dim_type.clear()
            for dtype in compat:
                self.cmb_dim_type.addItem(_DIM_TYPE_LABELS.get(dtype, dtype.value), dtype)

            has_compat = len(compat) > 0
            self.cmb_dim_type.setEnabled(has_compat)
            self.txt_dim_label.setEnabled(has_compat)
            self.btn_create_dim.setEnabled(has_compat)
            self.lbl_multi_hint.setText(
                ""
                if has_compat
                else "No derived dimension applies to this selection combination."
            )
        finally:
            self._updating_ui = False

    def refresh_dimensions(
        self,
        dimension_results: Sequence[GeometryDimension],
        all_geometries: Sequence[GeometryObject],
    ) -> None:
        """Refresh Section B (Derived Dimensions) preserving selected definition_id."""
        selected_def_id = self._selected_definition_id()
        geom_labels = {
            g.geometry_id: (g.label if g.label else g.geometry_id) for g in all_geometries
        }
        dp = self._decimal_places

        self._updating_ui = True
        self.dim_table.setUpdatesEnabled(False)
        try:
            self.dim_table.setRowCount(len(dimension_results))
            row_to_select = -1
            for row, dim in enumerate(dimension_results):
                def_id = dim.definition_id or ""
                if selected_def_id and def_id == selected_def_id:
                    row_to_select = row

                # 0: Name (editable)
                name_item = QTableWidgetItem(dim.label)
                name_item.setData(Qt.ItemDataRole.UserRole, def_id)
                name_item.setFlags(name_item.flags() | Qt.ItemFlag.ItemIsEditable)
                self.dim_table.setItem(row, 0, name_item)

                # 1: Type
                type_str = _DIM_TYPE_LABELS.get(dim.dimension_type, dim.dimension_type.value)
                type_item = QTableWidgetItem(type_str)
                type_item.setFlags(type_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.dim_table.setItem(row, 1, type_item)

                # 2: References
                refs_str = ", ".join(geom_labels.get(gid, f"{gid} (missing)") for gid in dim.source_geometry_ids)
                refs_item = QTableWidgetItem(refs_str)
                refs_item.setFlags(refs_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.dim_table.setItem(row, 2, refs_item)

                # 3: Pixel Value
                px_str = f"{dim.pixel_value:.{dp}f}" if dim.pixel_value is not None else "—"
                px_item = QTableWidgetItem(px_str)
                px_item.setFlags(px_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.dim_table.setItem(row, 3, px_item)

                # 4 & 5 & 6: Physical Value, Unit, Status
                phys_str, unit_str, status_str = self._format_physical_unit_status(dim, dp)
                for col, text in ((4, phys_str), (5, unit_str), (6, status_str)):
                    it = QTableWidgetItem(text)
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    self.dim_table.setItem(row, col, it)

                # 7: Visible checkbox
                chk = QCheckBox()
                chk.setChecked(bool(dim.visible))
                chk.toggled.connect(
                    lambda checked, did=def_id: self._on_dim_visibility_toggled(did, checked)
                )
                chk_host = QWidget()
                chk_lay = QHBoxLayout(chk_host)
                chk_lay.setContentsMargins(0, 0, 0, 0)
                chk_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
                chk_lay.addWidget(chk)
                self.dim_table.setCellWidget(row, 7, chk_host)

                # 8: Delete button
                btn_del = QPushButton("Delete")
                btn_del.clicked.connect(
                    lambda _checked=False, did=def_id: self._on_dim_delete_clicked(did)
                )
                self.dim_table.setCellWidget(row, 8, btn_del)

            if row_to_select >= 0:
                self.dim_table.selectRow(row_to_select)
        finally:
            self.dim_table.setUpdatesEnabled(True)
            self._updating_ui = False

    # ------------------------------------------------------------------
    # Formatting Helpers
    # ------------------------------------------------------------------

    def _format_geometry_coords_and_size(self, g: GeometryObject) -> tuple[str, str]:
        dp = self._decimal_places
        if isinstance(g, PointGeometry):
            return f"({g.position.x:.{dp}f}, {g.position.y:.{dp}f})", "Point"
        if isinstance(g, LineGeometry):
            import math

            length = math.hypot(g.end.x - g.start.x, g.end.y - g.start.y)
            return (
                f"({g.start.x:.{dp}f}, {g.start.y:.{dp}f}) → ({g.end.x:.{dp}f}, {g.end.y:.{dp}f})",
                f"L = {length:.{dp}f} px",
            )
        if isinstance(g, CircleGeometry):
            return (
                f"C({g.center.x:.{dp}f}, {g.center.y:.{dp}f})",
                f"R = {g.radius:.{dp}f} px | Ø = {2.0 * g.radius:.{dp}f} px",
            )
        if isinstance(g, RectangleGeometry):
            return (
                f"({g.origin.x:.{dp}f}, {g.origin.y:.{dp}f})",
                f"{g.width:.{dp}f} × {g.height:.{dp}f} px",
            )
        return "—", "—"

    @staticmethod
    def _format_physical_unit_status(dim: GeometryDimension, dp: int) -> tuple[str, str, str]:
        if dim.status == DimensionStatus.INVALID_REFERENCE:
            return "—", "—", "Invalid Reference"
        if dim.status == DimensionStatus.ANISOTROPIC_AMBIGUOUS:
            return "Ambiguous", "px", "Anisotropic"
        if dim.status == DimensionStatus.NON_PARALLEL:
            return "—", "—", "Non-Parallel"
        if dim.status == DimensionStatus.DEGENERATE:
            return "—", dim.unit, "Degenerate"
        if dim.physical_value is None:
            return "Uncalibrated", "px", "Uncalibrated"
        return f"{dim.physical_value:.{dp}f}", dim.unit, "Valid"

    def _selected_definition_id(self) -> str | None:
        row = self.dim_table.currentRow()
        if row < 0:
            return None
        item = self.dim_table.item(row, 0)
        if item is None:
            return None
        val = item.data(Qt.ItemDataRole.UserRole)
        return str(val) if val else None

    # ------------------------------------------------------------------
    # Internal UI Slots -> User-Intent Signals
    # ------------------------------------------------------------------

    def _on_name_editing_finished(self) -> None:
        if self._updating_ui or self._current_single_id is None:
            return
        new_label = self.txt_obj_name.text()
        if new_label == self._current_single_label:
            return
        self._current_single_label = new_label
        self.property_update_requested.emit(self._current_single_id, new_label, None)

    def _on_pick_color_clicked(self) -> None:
        if self._updating_ui or self._current_single_id is None:
            return
        chosen = QColorDialog.getColor(QColor(self._current_color_hex), self, "Select Geometry Color")
        if chosen.isValid():
            self.property_update_requested.emit(self._current_single_id, None, chosen.name())

    def _restore_appearance_controls(self) -> None:
        self._opacity_commit_timer.stop()
        self._pending_opacity_pct = None
        self._updating_ui = True
        try:
            app = self._current_single_appearance
            self.spn_obj_line_width.setValue(float(app.line_width_px))
            for idx in range(self.cmb_obj_line_pattern.count()):
                if self.cmb_obj_line_pattern.itemData(idx) == app.line_pattern:
                    self.cmb_obj_line_pattern.setCurrentIndex(idx)
                    break
            pct = int(round(float(app.opacity) * 100.0))
            self.sld_obj_opacity.setValue(pct)
            self.lbl_obj_opacity_val.setText(f"{pct}%")
        finally:
            self._updating_ui = False

    def _on_line_width_preview(self, value: float) -> None:
        if self._updating_ui or self._current_single_id is None:
            return
        self.appearance_preview_requested.emit(
            self._current_single_id, {"line_width_px": float(value)}
        )

    def _on_line_width_committed(self) -> None:
        if self._updating_ui or self._current_single_id is None:
            return
        val = round(float(self.spn_obj_line_width.value()), 3)
        if abs(val - float(self._current_single_appearance.line_width_px)) < 1e-6:
            self.appearance_preview_cancelled.emit()
            return
        self.appearance_update_requested.emit(
            self._current_single_id, {"line_width_px": val}
        )

    def _on_line_pattern_highlighted(self, index: int) -> None:
        if self._updating_ui or self._current_single_id is None or index < 0:
            return
        pat = self.cmb_obj_line_pattern.itemData(index)
        if pat is not None:
            self.appearance_preview_requested.emit(
                self._current_single_id, {"line_pattern": pat}
            )

    def _on_line_pattern_activated(self, index: int) -> None:
        if self._updating_ui or self._current_single_id is None or index < 0:
            return
        pat = self.cmb_obj_line_pattern.itemData(index)
        if pat is None:
            return
        if pat == self._current_single_appearance.line_pattern:
            self.appearance_preview_cancelled.emit()
            return
        self.appearance_update_requested.emit(
            self._current_single_id, {"line_pattern": pat}
        )

    def _on_opacity_value_changed(self, value: int) -> None:
        self.lbl_obj_opacity_val.setText(f"{int(value)}%")
        if self._updating_ui or self._current_single_id is None:
            return
        opacity = max(0.0, min(1.0, float(value) / 100.0))
        self.appearance_preview_requested.emit(
            self._current_single_id, {"opacity": opacity}
        )
        if not self.sld_obj_opacity.isSliderDown():
            self._pending_opacity_pct = int(value)
            self._opacity_commit_timer.start()

    def _on_opacity_slider_released(self) -> None:
        if self._updating_ui or self._current_single_id is None:
            return
        self._opacity_commit_timer.stop()
        self._pending_opacity_pct = None
        opacity = max(0.0, min(1.0, float(self.sld_obj_opacity.value()) / 100.0))
        if abs(opacity - float(self._current_single_appearance.opacity)) < 1e-6:
            self.appearance_preview_cancelled.emit()
            return
        self.appearance_update_requested.emit(
            self._current_single_id, {"opacity": opacity}
        )

    def _commit_pending_opacity(self) -> None:
        if self._updating_ui or self._current_single_id is None or self._pending_opacity_pct is None:
            return
        pct = self._pending_opacity_pct
        self._pending_opacity_pct = None
        opacity = max(0.0, min(1.0, float(pct) / 100.0))
        if abs(opacity - float(self._current_single_appearance.opacity)) < 1e-6:
            self.appearance_preview_cancelled.emit()
            return
        self.appearance_update_requested.emit(
            self._current_single_id, {"opacity": opacity}
        )

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched in (self.sld_obj_opacity, self.spn_obj_line_width):
            if event.type() == QEvent.Type.KeyPress and getattr(event, "key", lambda: None)() == Qt.Key.Key_Escape:
                self._restore_appearance_controls()
                self.appearance_preview_cancelled.emit()
                return True
            if event.type() == QEvent.Type.FocusOut:
                if watched is self.sld_obj_opacity and self._opacity_commit_timer.isActive():
                    self._opacity_commit_timer.stop()
                    self._commit_pending_opacity()
                else:
                    self.appearance_preview_cancelled.emit()
        return super().eventFilter(watched, event)

    def _on_visible_toggled(self, checked: bool) -> None:
        if self._updating_ui or self._current_single_id is None:
            return
        self.visibility_toggled.emit(self._current_single_id, bool(checked))

    def _on_locked_toggled(self, checked: bool) -> None:
        if self._updating_ui or self._current_single_id is None:
            return
        self.lock_toggled.emit(self._current_single_id, bool(checked))

    def _on_create_dimension_clicked(self) -> None:
        if self._updating_ui or len(self._current_selected_ids) < 2:
            return
        dtype = self.cmb_dim_type.currentData()
        if dtype is None:
            return
        label = self.txt_dim_label.text().strip()
        self.create_dimension_requested.emit(dtype, self._current_selected_ids, label)
        self.txt_dim_label.clear()

    def _on_dim_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating_ui or item.column() != 0:
            return
        def_id = item.data(Qt.ItemDataRole.UserRole)
        if def_id:
            self.dimension_label_changed.emit(str(def_id), item.text())

    def _on_dim_visibility_toggled(self, def_id: str, checked: bool) -> None:
        if self._updating_ui or not def_id:
            return
        self.dimension_visibility_toggled.emit(def_id, bool(checked))

    def refresh_annotation(
        self,
        ann: GeometryDimensionAnnotation | None,
        defn: GeometryDimensionDefinition | None = None,
    ) -> None:
        """Refresh Annotation Properties for the selected annotation (or hide when None)."""
        self._updating_ui = True
        try:
            if ann is None:
                self._current_annotation_id = None
                self._current_annotation = None
                self.grp_annotation.setVisible(False)
                return

            self._current_annotation_id = ann.annotation_id
            self._current_annotation = ann
            self.grp_annotation.setVisible(True)
            if hasattr(self, "tabs") and hasattr(self, "tab_dimensions"):
                self.tabs.setCurrentWidget(self.tab_dimensions)
            self.lbl_ann_id.setText(ann.annotation_id)
            if defn is not None:
                self.lbl_ann_dim_type.setText(
                    _DIM_TYPE_LABELS.get(defn.dimension_type, defn.dimension_type.value)
                )
                self.txt_ann_dim_label.setText(defn.label)
            else:
                self.lbl_ann_dim_type.setText("—")
                self.txt_ann_dim_label.setText(ann.definition_id)

            self.chk_ann_visible.setChecked(bool(ann.visible))
            self.chk_ann_locked.setChecked(bool(ann.locked))
            self.spn_ann_ox.setValue(float(ann.offset_x))
            self.spn_ann_oy.setValue(float(ann.offset_y))
            self.spn_ann_tox.setValue(
                float(ann.text_offset_x) if ann.text_offset_x is not None else 0.0
            )
            self.spn_ann_toy.setValue(
                float(ann.text_offset_y) if ann.text_offset_y is not None else 0.0
            )
            self.spn_ann_angle.setValue(
                float(ann.leader_angle_deg) if ann.leader_angle_deg is not None else 0.0
            )

            editable = not ann.locked
            self.spn_ann_ox.setEnabled(editable)
            self.spn_ann_oy.setEnabled(editable)
            self.spn_ann_tox.setEnabled(editable)
            self.spn_ann_toy.setEnabled(editable)
            self.spn_ann_angle.setEnabled(editable)
            self.btn_ann_reset.setEnabled(editable)
            self.chk_ann_visible.setEnabled(True)
            self.chk_ann_locked.setEnabled(True)
        finally:
            self._updating_ui = False

    def _on_dim_delete_clicked(self, def_id: str) -> None:
        if self._updating_ui or not def_id:
            return
        self.dimension_delete_requested.emit(def_id)

    def _on_ann_visible_toggled(self, checked: bool) -> None:
        if self._updating_ui or self._current_annotation is None:
            return
        if bool(checked) == bool(self._current_annotation.visible):
            return
        self.annotation_update_requested.emit(
            self._current_annotation.annotation_id, {"visible": bool(checked)}
        )

    def _on_ann_locked_toggled(self, checked: bool) -> None:
        if self._updating_ui or self._current_annotation is None:
            return
        if bool(checked) == bool(self._current_annotation.locked):
            return
        self.annotation_update_requested.emit(
            self._current_annotation.annotation_id, {"locked": bool(checked)}
        )

    def _on_ann_ox_changed(self, value: float) -> None:
        if self._updating_ui or self._current_annotation is None:
            return
        if abs(float(value) - float(self._current_annotation.offset_x)) < 1e-9:
            return
        self.annotation_update_requested.emit(
            self._current_annotation.annotation_id, {"offset_x": float(value)}
        )

    def _on_ann_oy_changed(self, value: float) -> None:
        if self._updating_ui or self._current_annotation is None:
            return
        if abs(float(value) - float(self._current_annotation.offset_y)) < 1e-9:
            return
        self.annotation_update_requested.emit(
            self._current_annotation.annotation_id, {"offset_y": float(value)}
        )

    def _on_ann_tox_changed(self, value: float) -> None:
        if self._updating_ui or self._current_annotation is None:
            return
        cur = (
            float(self._current_annotation.text_offset_x)
            if self._current_annotation.text_offset_x is not None
            else 0.0
        )
        if abs(float(value) - cur) < 1e-9:
            return
        self.annotation_update_requested.emit(
            self._current_annotation.annotation_id, {"text_offset_x": float(value)}
        )

    def _on_ann_toy_changed(self, value: float) -> None:
        if self._updating_ui or self._current_annotation is None:
            return
        cur = (
            float(self._current_annotation.text_offset_y)
            if self._current_annotation.text_offset_y is not None
            else 0.0
        )
        if abs(float(value) - cur) < 1e-9:
            return
        self.annotation_update_requested.emit(
            self._current_annotation.annotation_id, {"text_offset_y": float(value)}
        )

    def _on_ann_angle_changed(self, value: float) -> None:
        if self._updating_ui or self._current_annotation is None:
            return
        cur = (
            float(self._current_annotation.leader_angle_deg)
            if self._current_annotation.leader_angle_deg is not None
            else 0.0
        )
        if abs(float(value) - cur) < 1e-9:
            return
        self.annotation_update_requested.emit(
            self._current_annotation.annotation_id, {"leader_angle_deg": float(value)}
        )

    def _on_ann_reset_clicked(self) -> None:
        if self._updating_ui or self._current_annotation is None:
            return
        self.annotation_reset_requested.emit(self._current_annotation.annotation_id)
