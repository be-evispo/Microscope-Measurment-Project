"""Dockable Geometry Inspector Panel for MicroMeasure v1.3.0.

Displays object properties for 0/1/multi-selected geometries, compatible
derived dimension creation controls, and the Derived Dimensions table.
All state mutations and calculations remain delegated to GeometryController.
"""

from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.geometry_overlay.geometry_models import (
    CircleGeometry,
    DimensionStatus,
    GeometryDimension,
    GeometryDimensionAnnotation,
    GeometryDimensionDefinition,
    GeometryDimensionType,
    GeometryObject,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    compatible_dimension_types,
)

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
        self._current_annotation_id: str | None = None
        self._current_annotation: GeometryDimensionAnnotation | None = None

        self.setMinimumWidth(300)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        layout.addWidget(self._build_properties_section())
        self.grp_annotation = self._build_annotation_section()
        self.grp_annotation.setVisible(False)
        layout.addWidget(self.grp_annotation)
        layout.addWidget(self._build_dimensions_section(), stretch=1)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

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

    def clear_for_image_switch(self) -> None:
        """Immediately clear stale selection, properties, and dimension rows."""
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
        finally:
            self._updating_ui = False

    def refresh_properties(self, selected_geometries: Sequence[GeometryObject]) -> None:
        """Refresh Section A (Object Properties) for 0, 1, or multiple selected geometries."""
        self._updating_ui = True
        try:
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
                self.prop_stack.setCurrentIndex(1)

                if not (same_obj and self.txt_obj_name.hasFocus()):
                    self.txt_obj_name.setText(g.label)
                self.txt_obj_name.setEnabled(not g.locked)
                self.btn_obj_color.setEnabled(not g.locked)
                self.btn_obj_color.setText(g.color)
                self.btn_obj_color.setStyleSheet(
                    f"border-left: 14px solid {g.color}; text-align: left; padding-left: 6px;"
                )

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
