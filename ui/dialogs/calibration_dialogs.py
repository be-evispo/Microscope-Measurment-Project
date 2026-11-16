"""Dialogs for Manual Calibration, Profile Management, and Calibration Verification (Phase 5)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.constants import MeasurementUnit
from core.calibration.calibration_engine import CalibrationEngine
from core.calibration.calibration_profile import CalibrationProfile
from core.calibration.calibration_validator import CalibrationValidator


class ManualCalibrationDialog(QDialog):
    """Dialog for creating and saving a CalibrationProfile from a measured pixel distance."""

    def __init__(
        self,
        calibration_engine: CalibrationEngine,
        *,
        initial_pixel_distance: float = 100.0,
        initial_reference_length: float = 1.0,
        initial_unit: MeasurementUnit = MeasurementUnit.MILLIMETER,
        initial_profile_name: str = "",
        initial_magnification: str = "",
        camera_identifier: str = "Synthetic / Static Image",
        resolution: tuple[int, int] = (1280, 800),
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.calibration_engine = calibration_engine
        self.camera_identifier = camera_identifier
        self.resolution = resolution
        self.created_profile: CalibrationProfile | None = None

        self.setWindowTitle("Create Manual Calibration Profile")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        grp_ctx = QGroupBox("Optical & Sensor Context")
        form_ctx = QFormLayout(grp_ctx)
        form_ctx.addRow("Camera / Source:", QLabel(f"<b>{camera_identifier}</b>"))
        form_ctx.addRow("Image Resolution:", QLabel(f"<b>{resolution[0]} × {resolution[1]} px</b>"))
        layout.addWidget(grp_ctx)

        grp_form = QGroupBox("Calibration Parameters")
        form = QFormLayout(grp_form)

        default_name = initial_profile_name.strip() or f"Calibrated {resolution[0]}x{resolution[1]}"
        self.txt_name = QLineEdit(default_name)
        self.txt_name.setPlaceholderText("e.g., 4x Objective @ 1280x800")
        form.addRow("Profile Name:", self.txt_name)

        self.txt_mag = QLineEdit(initial_magnification)
        self.txt_mag.setPlaceholderText("Optional (e.g., 4x, 10x, 50x)")
        form.addRow("Magnification:", self.txt_mag)

        self.spn_pixels = QDoubleSpinBox()
        self.spn_pixels.setRange(0.0001, 1000000.0)
        self.spn_pixels.setDecimals(4)
        self.spn_pixels.setValue(initial_pixel_distance if initial_pixel_distance > 0 else 100.0)
        self.spn_pixels.setSuffix(" px")
        self.spn_pixels.valueChanged.connect(self._update_preview)
        form.addRow("Measured Reference Line:", self.spn_pixels)

        self.spn_ref_len = QDoubleSpinBox()
        self.spn_ref_len.setRange(0.0001, 1000000.0)
        self.spn_ref_len.setDecimals(4)
        self.spn_ref_len.setValue(max(0.0001, initial_reference_length))
        self.spn_ref_len.valueChanged.connect(self._update_preview)
        form.addRow("Known Physical Length:", self.spn_ref_len)

        self.cmb_unit = QComboBox()
        for u in (
            MeasurementUnit.MILLIMETER,
            MeasurementUnit.MICROMETER,
            MeasurementUnit.CENTIMETER,
            MeasurementUnit.INCH,
            MeasurementUnit.MIL,
        ):
            self.cmb_unit.addItem(f"{u.name.title()} ({u.value})", u.value)
        for i in range(self.cmb_unit.count()):
            if self.cmb_unit.itemData(i) == initial_unit.value:
                self.cmb_unit.setCurrentIndex(i)
                break
        self.cmb_unit.currentIndexChanged.connect(self._update_preview)
        form.addRow("Physical Unit:", self.cmb_unit)

        self.txt_notes = QLineEdit()
        self.txt_notes.setPlaceholderText("Optional calibration standard / notes")
        form.addRow("Notes:", self.txt_notes)

        self.lbl_scale_preview = QLabel()
        self.lbl_scale_preview.setStyleSheet("color: #15803D; font-weight: 700;")
        form.addRow("Calculated Scale:", self.lbl_scale_preview)
        layout.addWidget(grp_form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        save_btn = buttons.button(QDialogButtonBox.StandardButton.Save)
        if save_btn is not None:
            save_btn.setText("Save & Activate Profile")
            save_btn.setObjectName("primaryActionButton")
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._update_preview()

    def _selected_unit(self) -> MeasurementUnit:
        val = str(self.cmb_unit.currentData() or "mm")
        try:
            return MeasurementUnit(val)
        except ValueError:
            return MeasurementUnit.MILLIMETER

    def _update_preview(self) -> None:
        px = self.spn_pixels.value()
        ref = self.spn_ref_len.value()
        unit = self._selected_unit()
        if px <= 0 or ref <= 0:
            self.lbl_scale_preview.setText("—")
            return
        scale = ref / px
        self.lbl_scale_preview.setText(f"{scale:.6f} {unit.value}/px  ({1.0 / scale:.2f} px/{unit.value})")

    def _on_save(self) -> None:
        name = self.txt_name.text().strip() or f"Calibrated {self.resolution[0]}x{self.resolution[1]}"
        px = self.spn_pixels.value()
        ref = self.spn_ref_len.value()
        unit = self._selected_unit()
        mag = self.txt_mag.text().strip()
        notes = self.txt_notes.text().strip()

        try:
            self.created_profile = self.calibration_engine.create_profile(
                profile_name=name,
                reference_distance=ref,
                pixel_distance=px,
                unit=unit,
                camera_identifier=self.camera_identifier,
                resolution=self.resolution,
                magnification=mag,
                notes=notes,
                set_active=True,
            )
            self.accept()
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid Calibration Parameters", str(exc))


class CalibrationVerificationDialog(QDialog):
    """Compares a measured reference distance against a known physical standard (Section 10.4).

    Never modifies the active calibration profile automatically.
    """

    def __init__(
        self,
        profile: CalibrationProfile,
        initial_pixel_distance: float = 400.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.profile = profile
        self.setWindowTitle(f"Calibration Verification — {profile.profile_name}")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        grp_prof = QGroupBox("Active Calibration Profile Under Test")
        form_prof = QFormLayout(grp_prof)
        form_prof.addRow("Profile Name:", QLabel(f"<b>{profile.profile_name}</b> ({profile.profile_id})"))
        form_prof.addRow("Scale Factor:", QLabel(profile.formatted_scale(6)))
        form_prof.addRow(
            "Calibrated Context:",
            QLabel(f"{profile.camera_identifier} @ {profile.resolution[0]}×{profile.resolution[1]} px"),
        )
        layout.addWidget(grp_prof)

        grp_input = QGroupBox("Verification Reference Inputs")
        form_in = QFormLayout(grp_input)

        self.spn_pixels = QDoubleSpinBox()
        self.spn_pixels.setRange(0.01, 1000000.0)
        self.spn_pixels.setDecimals(3)
        self.spn_pixels.setValue(max(0.01, initial_pixel_distance))
        self.spn_pixels.setSuffix(" px")
        self.spn_pixels.valueChanged.connect(self._recalculate)
        form_in.addRow("Measured Reference Line (Pixels):", self.spn_pixels)

        default_expected = profile.pixels_to_physical(self.spn_pixels.value())
        self.spn_expected = QDoubleSpinBox()
        self.spn_expected.setRange(0.0001, 1000000.0)
        self.spn_expected.setDecimals(4)
        self.spn_expected.setValue(max(0.0001, default_expected))
        self.spn_expected.setSuffix(f" {profile.unit.value}")
        self.spn_expected.valueChanged.connect(self._recalculate)
        form_in.addRow(f"Known Actual Standard ({profile.unit.value}):", self.spn_expected)
        layout.addWidget(grp_input)

        grp_result = QGroupBox("Verification Error Analysis")
        form_res = QFormLayout(grp_result)
        self.lbl_measured_phys = QLabel()
        self.lbl_abs_error = QLabel()
        self.lbl_pct_error = QLabel()
        self.lbl_verdict = QLabel()
        self.lbl_status = self.lbl_verdict
        form_res.addRow("Calculated Physical Length:", self.lbl_measured_phys)
        form_res.addRow("Absolute Deviation (Measured - Actual):", self.lbl_abs_error)
        form_res.addRow("Percentage Error:", self.lbl_pct_error)
        form_res.addRow("Assessment:", self.lbl_verdict)
        layout.addWidget(grp_result)

        notice = QLabel(
            "<i>Note: Verification evaluates accuracy against an independent reference standard "
            "and does not automatically alter the stored calibration factor.</i>"
        )
        notice.setWordWrap(True)
        notice.setStyleSheet("color: #4F5865; font-size: 8.5pt;")
        layout.addWidget(notice)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

        self._recalculate()

    def _recalculate(self) -> None:
        px = self.spn_pixels.value()
        expected = self.spn_expected.value()
        measured = self.profile.pixels_to_physical(px)
        report = CalibrationValidator.verify_measurement(expected, measured)
        u = self.profile.unit.value

        self.lbl_measured_phys.setText(f"<b>{report.measured_value:.4f} {u}</b>")
        self.lbl_abs_error.setText(f"{report.absolute_error:+.4f} {u}")
        self.lbl_pct_error.setText(f"<b>{report.percentage_error:.3f}%</b>")

        if report.percentage_error <= 1.0:
            self.lbl_verdict.setText("PASS (Within ±1.0% Reference Tolerance)")
            self.lbl_verdict.setStyleSheet("color: #15803D; font-weight: 600;")
        elif report.percentage_error <= 3.0:
            self.lbl_verdict.setText("ACCEPTABLE WITH CAUTION (1.0% – 3.0% Deviation)")
            self.lbl_verdict.setStyleSheet("color: #B45309; font-weight: 600;")
        else:
            self.lbl_verdict.setText("RECALIBRATION RECOMMENDED (> 3.0% Error)")
            self.lbl_verdict.setStyleSheet("color: #DC2626; font-weight: 600;")


class CalibrationProfileManagerDialog(QDialog):
    """Displays all persisted CalibrationProfiles and allows creation, activation, or deletion."""

    COLUMNS: tuple[str, ...] = (
        "ID",
        "Profile Name",
        "Scale Factor",
        "Unit",
        "Ref Length",
        "Pixel Dist",
        "Camera",
        "Resolution",
        "Magnification",
        "Date",
    )

    def __init__(
        self,
        calibration_engine: CalibrationEngine,
        *,
        camera_identifier: str = "Synthetic / Static Image",
        resolution: tuple[int, int] = (1280, 800),
        initial_pixel_distance: float = 100.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.calibration_engine = calibration_engine
        self.camera_identifier = camera_identifier
        self.resolution = resolution
        self.initial_pixel_distance = initial_pixel_distance
        self.setWindowTitle("Calibration Profile Manager")
        self.setMinimumSize(820, 420)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(list(self.COLUMNS))
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)

        btn_row = QHBoxLayout()
        self.btn_create = QPushButton("+ New Profile...")
        self.btn_create.setObjectName("primaryActionButton")
        self.btn_create.clicked.connect(self._create_new_profile)

        self.btn_activate = QPushButton("Activate Selected")
        self.btn_activate.clicked.connect(self._activate_selected)

        self.btn_uncalibrate = QPushButton("Switch to Uncalibrated (Pixel Mode)")
        self.btn_uncalibrate.clicked.connect(self._clear_active)

        self.btn_delete = QPushButton("Delete Selected")
        self.btn_delete.clicked.connect(self._delete_selected)

        btn_row.addWidget(self.btn_create)
        btn_row.addWidget(self.btn_activate)
        btn_row.addWidget(self.btn_uncalibrate)
        btn_row.addWidget(self.btn_delete)
        btn_row.addStretch(1)

        close_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_box.rejected.connect(self.accept)
        btn_row.addWidget(close_box)
        layout.addLayout(btn_row)

        self._populate()

    def _populate(self) -> None:
        profiles = list(self.calibration_engine.profiles)
        active_id = self.calibration_engine.active_profile_id
        self.table.setRowCount(len(profiles))

        for r_idx, prof in enumerate(profiles):
            is_act = prof.profile_id == active_id
            name_str = f"★ {prof.profile_name} (Active)" if is_act else prof.profile_name
            res_str = f"{prof.resolution[0]}×{prof.resolution[1]}"
            date_str = prof.calibration_date.strftime("%Y-%m-%d %H:%M")

            vals = [
                prof.profile_id,
                name_str,
                f"{prof.calibration_factor:.6f}",
                prof.unit.value,
                f"{prof.reference_distance:.4f}",
                f"{prof.pixel_distance:.2f} px",
                prof.camera_identifier,
                res_str,
                prof.magnification or "—",
                date_str,
            ]
            for c_idx, val in enumerate(vals):
                item = QTableWidgetItem(val)
                if c_idx in (2, 4, 5):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r_idx, c_idx, item)
            if is_act:
                self.table.selectRow(r_idx)

    def _selected_id(self) -> str | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.text() if item else None

    def _create_new_profile(self) -> None:
        dlg = ManualCalibrationDialog(
            self.calibration_engine,
            initial_pixel_distance=self.initial_pixel_distance if self.initial_pixel_distance > 0 else 100.0,
            camera_identifier=self.camera_identifier,
            resolution=self.resolution,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._populate()

    def _activate_selected(self) -> None:
        pid = self._selected_id()
        if pid is not None:
            self.calibration_engine.set_active_profile(pid)
            self._populate()

    def _clear_active(self) -> None:
        self.calibration_engine.set_active_profile(None)
        self._populate()

    def _delete_selected(self) -> None:
        pid = self._selected_id()
        if pid is None:
            return
        reply = QMessageBox.question(
            self,
            "Delete Calibration Profile",
            f"Are you sure you want to permanently delete calibration profile '{pid}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.calibration_engine.delete_profile(pid)
            self._populate()
