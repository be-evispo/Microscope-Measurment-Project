"""Inspection Project Creation & SQLite Project Manager Dialogs (Phase 8)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from database.repositories import ProjectSummary


class NewProjectDialog(QDialog):
    """Dialog for creating a new microscope inspection project."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        default_name: str = "Inspection Project #1",
        default_part_number: str = "",
        default_operator: str = "",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Inspection Project")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        grp = QGroupBox("Project & Specimen Metadata")
        form = QFormLayout(grp)

        self.txt_name = QLineEdit(default_name)
        self.txt_name.setPlaceholderText("e.g., PCB Solder Joint Inspection Lot A")
        form.addRow("Project Name:*", self.txt_name)

        self.txt_part = QLineEdit(default_part_number)
        self.txt_part.setPlaceholderText("Optional (e.g., PN-4092-REV-B)")
        form.addRow("Part / Specimen ID:", self.txt_part)

        self.txt_operator = QLineEdit(default_operator)
        self.txt_operator.setPlaceholderText("Optional (e.g., QA Lab Operator)")
        form.addRow("Operator Name:", self.txt_operator)

        self.txt_notes = QPlainTextEdit()
        self.txt_notes.setPlaceholderText("Inspection notes, tolerance criteria, or batch remarks...")
        self.txt_notes.setMaximumHeight(90)
        form.addRow("Project Notes:", self.txt_notes)

        self.chk_save_current = QCheckBox(
            "Save current workspace image & measurements into this project immediately"
        )
        self.chk_save_current.setChecked(True)
        form.addRow(self.chk_save_current)

        layout.addWidget(grp)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_accept(self) -> None:
        if not self.txt_name.text().strip():
            QMessageBox.warning(
                self,
                "Project Name Required",
                "Please enter a non-empty name for the inspection project.",
            )
            return
        self.accept()

    def values(self) -> tuple[str, str, str, str, bool]:
        """Return `(name, part_number, operator_name, notes, save_current_workspace)`."""
        return (
            self.txt_name.text().strip(),
            self.txt_part.text().strip(),
            self.txt_operator.text().strip(),
            self.txt_notes.toPlainText().strip(),
            bool(self.chk_save_current.isChecked()),
        )


class ProjectManagerDialog(QDialog):
    """Dialog for browsing, creating, loading, updating, and deleting SQLite inspection projects."""

    COLUMNS: tuple[str, ...] = (
        "Project ID",
        "Project Name",
        "Part / Specimen",
        "Operator",
        "Measurements",
        "Image Source",
        "Last Updated",
    )

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        list_projects_fn: Callable[[], list[ProjectSummary]],
        create_project_fn: Callable[[str, str, str, str, bool], ProjectSummary],
        load_project_fn: Callable[[str], bool],
        save_to_project_fn: Callable[[str], ProjectSummary],
        delete_project_fn: Callable[[str], bool],
        active_project_id: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Inspection Project Database Manager (SQLite)")
        self.resize(860, 460)

        self._list_projects_fn = list_projects_fn
        self._create_project_fn = create_project_fn
        self._load_project_fn = load_project_fn
        self._save_to_project_fn = save_to_project_fn
        self._delete_project_fn = delete_project_fn
        self._active_project_id = active_project_id

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        lbl_header = QLabel(
            "Manage persisted inspection projects in the local SQLite database. "
            "Each project stores specimen metadata, image provenance, calibration linkage, and exact measurement records."
        )
        lbl_header.setWordWrap(True)
        layout.addWidget(lbl_header)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(list(self.COLUMNS))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        h_header = self.table.horizontalHeader()
        h_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        h_header.setStretchLastSection(True)
        self.table.setColumnWidth(0, 105)
        self.table.setColumnWidth(1, 200)
        self.table.setColumnWidth(2, 120)
        self.table.setColumnWidth(3, 110)
        self.table.setColumnWidth(4, 100)
        self.table.setColumnWidth(5, 130)
        self.table.cellDoubleClicked.connect(lambda _r, _c: self._on_load_clicked())
        layout.addWidget(self.table)

        btn_row = QHBoxLayout()
        self.btn_new = QPushButton("+ New Project...")
        self.btn_new.setObjectName("primaryActionButton")
        self.btn_new.clicked.connect(self._on_new_clicked)

        self.btn_load = QPushButton("Load Selected into Workspace")
        self.btn_load.clicked.connect(self._on_load_clicked)

        self.btn_save_over = QPushButton("Save Workspace to Selected")
        self.btn_save_over.clicked.connect(self._on_save_selected_clicked)

        self.btn_delete = QPushButton("Delete Selected")
        self.btn_delete.clicked.connect(self._on_delete_clicked)

        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.accept)

        btn_row.addWidget(self.btn_new)
        btn_row.addWidget(self.btn_load)
        btn_row.addWidget(self.btn_save_over)
        btn_row.addWidget(self.btn_delete)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

        self.refresh_table()

    def selected_project_id(self) -> str | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.text() if item is not None else None

    def refresh_table(self) -> None:
        projects = self._list_projects_fn()
        self.table.setRowCount(len(projects))
        select_row = 0 if projects else -1

        for idx, p in enumerate(projects):
            if p.project_id == self._active_project_id:
                select_row = idx
            vals = [
                p.project_id,
                p.name,
                p.part_number or "—",
                p.operator_name or "—",
                str(p.measurement_count),
                p.primary_image_filename or "—",
                p.updated_at.strftime("%Y-%m-%d %H:%M:%S"),
            ]
            for col, text in enumerate(vals):
                item = QTableWidgetItem(text)
                if col == 4:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                self.table.setItem(idx, col, item)

        if select_row >= 0:
            self.table.selectRow(select_row)

    def _on_new_clicked(self) -> None:
        count = self.table.rowCount() + 1
        dlg = NewProjectDialog(self, default_name=f"Inspection Project #{count}")
        if dlg.exec():
            name, part, operator, notes, save_now = dlg.values()
            created = self._create_project_fn(name, part, operator, notes, save_now)
            self._active_project_id = created.project_id
            self.refresh_table()

    def _on_load_clicked(self) -> None:
        pid = self.selected_project_id()
        if not pid:
            QMessageBox.information(self, "Select Project", "Please select a project to load.")
            return
        if self._load_project_fn(pid):
            self._active_project_id = pid
            self.accept()

    def _on_save_selected_clicked(self) -> None:
        pid = self.selected_project_id()
        if not pid:
            QMessageBox.information(
                self, "Select Project", "Please select a project to overwrite with current workspace data."
            )
            return
        self._save_to_project_fn(pid)
        self._active_project_id = pid
        self.refresh_table()

    def _on_delete_clicked(self) -> None:
        pid = self.selected_project_id()
        if not pid:
            return
        ans = QMessageBox.question(
            self,
            "Delete Project",
            f"Delete project '{pid}' and all of its stored measurements from the database?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._delete_project_fn(pid)
            self.refresh_table()
