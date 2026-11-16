"""Collapsible bottom Measurement Results Panel for MicroMeasure."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.measurement.measurement_models import MeasurementRecord
from resources.icons.icon_factory import get_icon


class MeasurementResultsPanel(QWidget):
    """Collapsible bottom panel displaying measurement records, visibility toggles, and editing actions."""

    collapse_toggled = Signal(bool)
    measurement_selected_in_table = Signal(str)
    visibility_toggled = Signal(str, bool)
    edit_selected_requested = Signal()
    color_selected_requested = Signal()
    delete_selected_requested = Signal()
    clear_all_requested = Signal()
    manage_projects_requested = Signal()
    save_project_requested = Signal()
    export_excel_requested = Signal()
    export_pdf_requested = Signal()
    phase_feature_requested = Signal(str, str)

    COLUMNS: tuple[str, ...] = (
        "ID",
        "Visible",
        "Type",
        "Label",
        "Pixel Value",
        "Physical Value",
        "Unit",
        "Calibration Profile",
        "Origin",
        "Timestamp",
        "Notes",
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._collapsed: bool = False
        self._updating_table: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 4)
        layout.setSpacing(4)

        # Header / Action Toolbar
        header = QHBoxLayout()
        header.setContentsMargins(2, 2, 2, 2)
        header.setSpacing(6)

        self.btn_collapse = QPushButton("▼ Measurement Results (0)")
        self.btn_collapse.setToolTip("Collapse or expand the bottom measurement results panel")
        self.btn_collapse.clicked.connect(self.toggle_collapsed)
        header.addWidget(self.btn_collapse)

        lbl_notice = QLabel(
            "Note: Physical values require a validated calibration profile. "
            "Uncalibrated measurements are reported strictly in pixels (px)."
        )
        lbl_notice.setStyleSheet("color: #4F5865; font-size: 8pt;")
        header.addWidget(lbl_notice)
        header.addStretch(1)

        self.btn_edit_label = QPushButton("Edit Label...")
        self.btn_edit_label.setToolTip("Edit label and notes of selected measurement")
        self.btn_edit_label.clicked.connect(self.edit_selected_requested.emit)
        header.addWidget(self.btn_edit_label)

        self.btn_color = QPushButton("Color...")
        self.btn_color.setToolTip("Change overlay color of selected measurement")
        self.btn_color.clicked.connect(self.color_selected_requested.emit)
        header.addWidget(self.btn_color)

        self.btn_delete = QPushButton(get_icon("clear"), "Delete Selected")
        self.btn_delete.clicked.connect(self.delete_selected_requested.emit)
        header.addWidget(self.btn_delete)

        self.btn_clear = QPushButton("Clear All")
        self.btn_clear.clicked.connect(self.clear_all_requested.emit)
        header.addWidget(self.btn_clear)

        self.btn_save_db = QPushButton(get_icon("save"), "Save to DB")
        self.btn_save_db.setToolTip("Save current image and measurements to SQLite Project Database")
        self.btn_save_db.clicked.connect(self.save_project_requested.emit)
        header.addWidget(self.btn_save_db)

        self.btn_projects_db = QPushButton("Projects DB...")
        self.btn_projects_db.setToolTip("Open SQLite Inspection Project Manager")
        self.btn_projects_db.clicked.connect(self.manage_projects_requested.emit)
        header.addWidget(self.btn_projects_db)

        self.btn_excel = QPushButton(get_icon("export_excel"), "Excel Export")
        self.btn_excel.setToolTip("Export measurement table and metadata to .xlsx")
        self.btn_excel.clicked.connect(self.export_excel_requested.emit)
        header.addWidget(self.btn_excel)

        self.btn_pdf = QPushButton(get_icon("export_pdf"), "PDF Report")
        self.btn_pdf.setToolTip("Generate formatted PDF inspection report (.pdf)")
        self.btn_pdf.clicked.connect(self.export_pdf_requested.emit)
        header.addWidget(self.btn_pdf)

        layout.addLayout(header)

        # Results Table
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(list(self.COLUMNS))
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(24)

        h_header = self.table.horizontalHeader()
        h_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        h_header.setStretchLastSection(True)
        self.table.setColumnWidth(0, 88)
        self.table.setColumnWidth(1, 58)
        self.table.setColumnWidth(2, 125)
        self.table.setColumnWidth(3, 115)
        self.table.setColumnWidth(4, 125)
        self.table.setColumnWidth(5, 130)
        self.table.setColumnWidth(6, 60)
        self.table.setColumnWidth(7, 135)
        self.table.setColumnWidth(8, 90)
        self.table.setColumnWidth(9, 140)

        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.cellDoubleClicked.connect(lambda _r, _c: self.edit_selected_requested.emit())

        layout.addWidget(self.table)

    @property
    def is_collapsed(self) -> bool:
        """Return True if the results table is currently collapsed."""
        return self._collapsed

    def selected_measurement_id(self) -> str | None:
        """Return the measurement ID of the currently selected row, or None."""
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.text() if item is not None else None

    def toggle_collapsed(self) -> None:
        self.set_collapsed(not self._collapsed)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self.table.setVisible(not collapsed)
        arrow = "▲" if collapsed else "▼"
        count = self.table.rowCount()
        self.btn_collapse.setText(f"{arrow} Measurement Results ({count})")
        if collapsed:
            self.setMaximumHeight(36)
        else:
            self.setMaximumHeight(16777215)
        self.collapse_toggled.emit(collapsed)

    def populate_records(self, records: list[MeasurementRecord], decimals: int = 2) -> None:
        """Populate the table from MeasurementRecord instances and sync row selection."""
        self._updating_table = True
        try:
            self.table.setRowCount(len(records))
            selected_row = -1
            for row_idx, rec in enumerate(records):
                if rec.selected:
                    selected_row = row_idx

                if rec.is_calibrated and rec.physical_value is not None:
                    phys_str = f"{rec.physical_value:.{decimals}f}"
                else:
                    phys_str = "— (Uncalibrated)"

                origin_str = "Automated CV" if rec.is_automated else "Manual"
                cal_str = rec.calibration_profile_id or "None"
                ts_str = rec.timestamp.strftime("%Y-%m-%d %H:%M:%S")
                u_str = rec.unit_display_string()

                # Column 0: ID with color indicator
                id_item = QTableWidgetItem(rec.measurement_id)
                id_item.setForeground(QColor(rec.color))
                self.table.setItem(row_idx, 0, id_item)

                # Column 1: Visibility checkbox
                vis_item = QTableWidgetItem()
                vis_item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                vis_item.setCheckState(
                    Qt.CheckState.Checked if rec.visible else Qt.CheckState.Unchecked
                )
                self.table.setItem(row_idx, 1, vis_item)

                values = [
                    rec.measurement_type.value.replace("_", " ").title(),
                    rec.label or rec.measurement_id,
                    f"{rec.pixel_value:.{decimals}f}",
                    phys_str,
                    u_str,
                    cal_str,
                    origin_str,
                    ts_str,
                    rec.notes,
                ]
                for offset, val in enumerate(values):
                    col_idx = offset + 2
                    item = QTableWidgetItem(val)
                    if col_idx in (4, 5, 6):
                        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self.table.setItem(row_idx, col_idx, item)

            if selected_row >= 0:
                self.table.selectRow(selected_row)
            else:
                self.table.clearSelection()

            arrow = "▲" if self._collapsed else "▼"
            self.btn_collapse.setText(f"{arrow} Measurement Results ({len(records)})")
        finally:
            self._updating_table = False

    def _on_selection_changed(self) -> None:
        if self._updating_table:
            return
        mid = self.selected_measurement_id()
        if mid is not None:
            self.measurement_selected_in_table.emit(mid)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating_table or item.column() != 1:
            return
        id_item = self.table.item(item.row(), 0)
        if id_item is not None:
            visible = item.checkState() == Qt.CheckState.Checked
            self.visibility_toggled.emit(id_item.text(), visible)
