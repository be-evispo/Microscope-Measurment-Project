"""Modal Dialog for Managing Versioned QC Inspection Profiles & Characteristics (Section 11)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.constants import MeasurementToolType, MeasurementUnit
from core.inspection.inspection_engine import InspectionEngine
from core.inspection.inspection_models import (
    InspectionProfileStatus,
    SUPPORTED_INSPECTION_UNITS,
)
from database.inspection_repository import InspectionRepository


class InspectionProfileDialog(QDialog):
    """Create, revise, duplicate, and inspect versioned dimensional QC profiles."""

    def __init__(
        self,
        engine: InspectionEngine,
        repository: InspectionRepository | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.engine = engine
        self.repository = repository
        self.setWindowTitle("QC Inspection Profile & Revision Manager")
        self.resize(920, 600)

        self._draft_chars: list[dict[str, Any]] = []
        self._init_ui()
        self._refresh_profile_list()

    def _init_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(10)

        # Left column: Profiles & Revisions
        left_col = QVBoxLayout()
        left_col.setSpacing(6)
        left_col.addWidget(QLabel("<b>Inspection Profiles</b>"))
        self.lst_profiles = QListWidget()
        self.lst_profiles.currentItemChanged.connect(self._on_profile_selected)
        left_col.addWidget(self.lst_profiles, 2)

        row_prof_btns = QHBoxLayout()
        btn_new = QPushButton("New Profile")
        btn_new.clicked.connect(self._create_new_profile)
        btn_dup = QPushButton("Duplicate")
        btn_dup.clicked.connect(self._duplicate_selected_profile)
        btn_toggle = QPushButton("Toggle Active")
        btn_toggle.clicked.connect(self._toggle_profile_active)
        row_prof_btns.addWidget(btn_new)
        row_prof_btns.addWidget(btn_dup)
        row_prof_btns.addWidget(btn_toggle)
        left_col.addLayout(row_prof_btns)

        left_col.addWidget(QLabel("<b>Revision History (Immutable)</b>"))
        self.lst_versions = QListWidget()
        self.lst_versions.currentItemChanged.connect(self._on_version_selected)
        left_col.addWidget(self.lst_versions, 1)

        root.addLayout(left_col, 1)

        # Right column: Characteristics & Revision Saving
        right_col = QVBoxLayout()
        right_col.setSpacing(8)

        self.lbl_version_banner = QLabel("Select or create an inspection profile.")
        self.lbl_version_banner.setStyleSheet("font-weight: 600; color: #0284C7;")
        right_col.addWidget(self.lbl_version_banner)

        self.tbl_chars = QTableWidget(0, 7)
        self.tbl_chars.setHorizontalHeaderLabels(
            ["Code", "Name", "Tool", "Nominal", "Lower Tol", "Upper Tol", "Unit"]
        )
        self.tbl_chars.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_chars.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        right_col.addWidget(self.tbl_chars, 2)

        # Add / Edit Characteristic Form
        grp_add = QGroupBox("Add / Edit Characteristic (Applied in New Revision)")
        form = QFormLayout(grp_add)
        self.txt_char_code = QLineEdit()
        self.txt_char_code.setPlaceholderText("e.g., C-01")
        self.txt_char_name = QLineEdit()
        self.txt_char_name.setPlaceholderText("e.g., Overall Length")

        self.cmb_char_tool = QComboBox()
        for t in (
            MeasurementToolType.DISTANCE,
            MeasurementToolType.HORIZONTAL_DISTANCE,
            MeasurementToolType.VERTICAL_DISTANCE,
            MeasurementToolType.DIAMETER,
            MeasurementToolType.RADIUS,
            MeasurementToolType.RECTANGLE,
            MeasurementToolType.POLYGON,
        ):
            self.cmb_char_tool.addItem(t.value.replace("_", " ").title(), t.value)

        self.spn_nominal = QDoubleSpinBox()
        self.spn_nominal.setRange(0.0001, 100000.0)
        self.spn_nominal.setDecimals(4)
        self.spn_nominal.setValue(50.0)

        self.spn_ltol = QDoubleSpinBox()
        self.spn_ltol.setRange(-10000.0, 10000.0)
        self.spn_ltol.setDecimals(4)
        self.spn_ltol.setValue(-0.10)

        self.spn_utol = QDoubleSpinBox()
        self.spn_utol.setRange(-10000.0, 10000.0)
        self.spn_utol.setDecimals(4)
        self.spn_utol.setValue(0.10)

        self.cmb_char_unit = QComboBox()
        for u in SUPPORTED_INSPECTION_UNITS:
            self.cmb_char_unit.addItem(u.value, u.value)

        self.chk_char_req = QCheckBox("Required Characteristic")
        self.chk_char_req.setChecked(True)

        form.addRow("Code:", self.txt_char_code)
        form.addRow("Name:", self.txt_char_name)
        form.addRow("Tool:", self.cmb_char_tool)
        form.addRow("Nominal:", self.spn_nominal)
        form.addRow("Lower Tol:", self.spn_ltol)
        form.addRow("Upper Tol:", self.spn_utol)
        form.addRow("Unit:", self.cmb_char_unit)
        form.addRow("", self.chk_char_req)

        row_char_btns = QHBoxLayout()
        btn_add_char = QPushButton("Add Characteristic to Draft")
        btn_add_char.clicked.connect(self._add_char_to_draft)
        btn_rem_char = QPushButton("Remove Selected")
        btn_rem_char.clicked.connect(self._remove_selected_char)
        btn_save_rev = QPushButton("Save as New Revision")
        btn_save_rev.setObjectName("primaryActionButton")
        btn_save_rev.clicked.connect(self._save_new_revision)
        row_char_btns.addWidget(btn_add_char)
        row_char_btns.addWidget(btn_rem_char)
        row_char_btns.addWidget(btn_save_rev)
        form.addRow(row_char_btns)

        right_col.addWidget(grp_add)

        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        right_col.addWidget(btn_close, alignment=Qt.AlignmentFlag.AlignRight)

        root.addLayout(right_col, 2)

    def _refresh_profile_list(self, select_profile_id: str | None = None) -> None:
        self.lst_profiles.clear()
        for p in self.engine.list_profiles():
            item = QListWidgetItem(f"{p.profile_code} — {p.profile_name} [{p.status.value}]")
            item.setData(Qt.ItemDataRole.UserRole, p.id)
            self.lst_profiles.addItem(item)
            if select_profile_id and p.id == select_profile_id:
                self.lst_profiles.setCurrentItem(item)
        if self.lst_profiles.currentRow() < 0 and self.lst_profiles.count() > 0:
            self.lst_profiles.setCurrentRow(0)

    def _on_profile_selected(self, current: QListWidgetItem | None, _prev: QListWidgetItem | None) -> None:
        self.lst_versions.clear()
        if current is None:
            return
        pid = str(current.data(Qt.ItemDataRole.UserRole))
        prof = self.engine.get_profile(pid)
        if prof is None:
            return
        for v in self.engine.list_versions(pid):
            tag = " (Active)" if v.id == prof.active_version_id else ""
            item = QListWidgetItem(f"v{v.version_number} — {v.revision_description}{tag}")
            item.setData(Qt.ItemDataRole.UserRole, v.id)
            self.lst_versions.addItem(item)
            if v.id == prof.active_version_id:
                self.lst_versions.setCurrentItem(item)

    def _on_version_selected(self, current: QListWidgetItem | None, _prev: QListWidgetItem | None) -> None:
        if current is None:
            self._draft_chars.clear()
            self._refresh_char_table()
            return
        vid = str(current.data(Qt.ItemDataRole.UserRole))
        ver = self.engine.get_version(vid)
        if ver is None:
            return
        self.lbl_version_banner.setText(
            f"Viewing Immutable Revision v{ver.version_number} ({ver.id}) — "
            f"{len(ver.characteristics)} characteristics"
        )
        self._draft_chars = [c.to_dict() for c in ver.characteristics]
        self._refresh_char_table()

    def _refresh_char_table(self) -> None:
        self.tbl_chars.setRowCount(len(self._draft_chars))
        for r, ch in enumerate(self._draft_chars):
            vals = [
                str(ch.get("characteristic_code", "")),
                str(ch.get("characteristic_name", "")),
                str(ch.get("measurement_type", "")),
                f"{float(ch.get('nominal_value', 0.0)):.4f}",
                f"{float(ch.get('lower_tolerance', 0.0)):+.4f}",
                f"{float(ch.get('upper_tolerance', 0.0)):+.4f}",
                str(ch.get("unit", "mm")),
            ]
            for c_idx, txt in enumerate(vals):
                self.tbl_chars.setItem(r, c_idx, QTableWidgetItem(txt))

    def _create_new_profile(self) -> None:
        code, ok1 = QInputDialog.getText(self, "New QC Profile", "Profile Code (e.g., BRACKET-A):")
        if not ok1 or not code.strip():
            return
        name, ok2 = QInputDialog.getText(self, "New QC Profile", "Profile Name:")
        if not ok2 or not name.strip():
            return
        try:
            prof, ver = self.engine.create_profile(code.strip(), name.strip())
            if self.repository is not None:
                self.repository.save_profile_and_version(prof, ver)
            self._refresh_profile_list(select_profile_id=prof.id)
        except Exception as exc:
            QMessageBox.warning(self, "Profile Error", str(exc))

    def _duplicate_selected_profile(self) -> None:
        item = self.lst_profiles.currentItem()
        if item is None:
            return
        pid = str(item.data(Qt.ItemDataRole.UserRole))
        code, ok = QInputDialog.getText(self, "Duplicate Profile", "New Profile Code:")
        if not ok or not code.strip():
            return
        try:
            prof, ver = self.engine.duplicate_profile(
                pid,
                new_code=code.strip(),
                new_name=f"{code.strip()} Copy",
            )
            if self.repository is not None:
                self.repository.save_profile_and_version(prof, ver)
            self._refresh_profile_list(select_profile_id=prof.id)
        except Exception as exc:
            QMessageBox.warning(self, "Duplicate Error", str(exc))

    def _toggle_profile_active(self) -> None:
        item = self.lst_profiles.currentItem()
        if item is None:
            return
        pid = str(item.data(Qt.ItemDataRole.UserRole))
        prof = self.engine.get_profile(pid)
        if prof is None:
            return
        new_st = (
            InspectionProfileStatus.INACTIVE
            if prof.status == InspectionProfileStatus.ACTIVE
            else InspectionProfileStatus.ACTIVE
        )
        self.engine.set_profile_status(pid, new_st)
        ver = self.engine.get_active_version(pid)
        if self.repository is not None and ver is not None:
            self.repository.save_profile_and_version(prof, ver)
        self._refresh_profile_list(select_profile_id=pid)

    def _add_char_to_draft(self) -> None:
        name = self.txt_char_name.text().strip()
        if not name:
            QMessageBox.warning(self, "Validation", "Characteristic Name is required.")
            return
        nom = float(self.spn_nominal.value())
        ltol = float(self.spn_ltol.value())
        utol = float(self.spn_utol.value())
        if nom + ltol > nom + utol:
            QMessageBox.warning(self, "Validation", "Lower limit cannot exceed upper limit.")
            return
        seq = len(self._draft_chars) + 1
        code = self.txt_char_code.text().strip() or f"C-{seq:02d}"
        self._draft_chars.append(
            {
                "characteristic_code": code,
                "characteristic_name": name,
                "measurement_type": str(self.cmb_char_tool.currentData()),
                "nominal_value": nom,
                "lower_tolerance": ltol,
                "upper_tolerance": utol,
                "unit": str(self.cmb_char_unit.currentData()),
                "required": self.chk_char_req.isChecked(),
                "sequence": seq,
                "active": True,
            }
        )
        self.txt_char_code.clear()
        self.txt_char_name.clear()
        self._refresh_char_table()

    def _remove_selected_char(self) -> None:
        row = self.tbl_chars.currentRow()
        if 0 <= row < len(self._draft_chars):
            del self._draft_chars[row]
            self._refresh_char_table()

    def _save_new_revision(self) -> None:
        item = self.lst_profiles.currentItem()
        if item is None:
            return
        pid = str(item.data(Qt.ItemDataRole.UserRole))
        desc, ok = QInputDialog.getText(
            self,
            "New Specification Revision",
            "Revision Description:",
            text="Updated dimensional specifications",
        )
        if not ok:
            return
        try:
            ver = self.engine.create_profile_revision(
                pid,
                revision_description=desc.strip() or "Specification revision",
                characteristics=self._draft_chars,
            )
            prof = self.engine.get_profile(pid)
            if self.repository is not None and prof is not None:
                self.repository.save_profile_and_version(prof, ver)
            self._refresh_profile_list(select_profile_id=pid)
        except Exception as exc:
            QMessageBox.warning(self, "Revision Error", str(exc))
