"""Dedicated QC Inspection Workspace Panel (Section 10)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.inspection.inspection_models import (
    AttemptSelectionStatus,
    CharacteristicEvaluation,
    EvaluationResult,
    InspectionCharacteristic,
    MeasurementAttempt,
)
from core.inspection.inspection_summary import SampleInspectionSummary


class InspectionWorkspace(QWidget):
    """Dedicated Dimensional QC Inspection Workspace panel hosted in MainWindow."""

    manage_profiles_requested = Signal()
    new_batch_requested = Signal()
    sample_changed = Signal(str)
    characteristic_selected = Signal(str)
    start_measurement_requested = Signal(str)
    select_attempt_requested = Signal(str, str)
    complete_session_requested = Signal()
    approve_session_requested = Signal()
    export_excel_requested = Signal()
    export_pdf_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # Top Session & Batch Bar
        top_bar = QHBoxLayout()
        top_bar.setSpacing(6)

        self.lbl_batch_info = QLabel("No Active Inspection Batch")
        self.lbl_batch_info.setStyleSheet("font-weight: 700; color: #0F172A;")
        top_bar.addWidget(self.lbl_batch_info, 1)

        top_bar.addWidget(QLabel("Sample:"))
        self.cmb_sample = QComboBox()
        self.cmb_sample.setMinimumWidth(140)
        self.cmb_sample.currentIndexChanged.connect(self._on_sample_combo_changed)
        top_bar.addWidget(self.cmb_sample)

        self.btn_profiles = QPushButton("Profiles...")
        self.btn_profiles.clicked.connect(self.manage_profiles_requested.emit)
        top_bar.addWidget(self.btn_profiles)

        self.btn_new_batch = QPushButton("New Batch / Part...")
        self.btn_new_batch.setObjectName("primaryActionButton")
        self.btn_new_batch.clicked.connect(self.new_batch_requested.emit)
        top_bar.addWidget(self.btn_new_batch)

        self.btn_complete = QPushButton("Complete")
        self.btn_complete.clicked.connect(self.complete_session_requested.emit)
        top_bar.addWidget(self.btn_complete)

        self.btn_approve = QPushButton("Approve")
        self.btn_approve.clicked.connect(self.approve_session_requested.emit)
        top_bar.addWidget(self.btn_approve)

        self.btn_export_excel = QPushButton("Excel")
        self.btn_export_excel.clicked.connect(self.export_excel_requested.emit)
        top_bar.addWidget(self.btn_export_excel)

        self.btn_export_pdf = QPushButton("PDF")
        self.btn_export_pdf.clicked.connect(self.export_pdf_requested.emit)
        top_bar.addWidget(self.btn_export_pdf)

        root.addLayout(top_bar)

        # Center Split: Characteristics List (Left) | Characteristic Details & Attempts (Right)
        splitter = QSplitter(Qt.Orientation.Horizontal, self)

        left_box = QGroupBox("Characteristics")
        left_lay = QVBoxLayout(left_box)
        left_lay.setContentsMargins(6, 12, 6, 6)
        self.lst_characteristics = QListWidget()
        self.lst_characteristics.currentItemChanged.connect(self._on_char_item_changed)
        left_lay.addWidget(self.lst_characteristics)
        self.lbl_progress = QLabel("Progress: 0 / 0")
        self.lbl_progress.setStyleSheet("font-weight: 600; color: #475569;")
        left_lay.addWidget(self.lbl_progress)
        splitter.addWidget(left_box)

        right_box = QGroupBox("Characteristic Details & Attempts")
        right_lay = QVBoxLayout(right_box)
        right_lay.setContentsMargins(8, 12, 8, 8)
        right_lay.setSpacing(6)

        self.lbl_char_title = QLabel("Select a characteristic to inspect")
        self.lbl_char_title.setStyleSheet("font-size: 12px; font-weight: 700; color: #0F172A;")
        right_lay.addWidget(self.lbl_char_title)

        self.lbl_spec_details = QLabel("Nominal: — | Lower Tol: — | Upper Tol: —")
        right_lay.addWidget(self.lbl_spec_details)

        self.lbl_eval_details = QLabel("Actual: — | Deviation: — | Result: PENDING")
        self.lbl_eval_details.setStyleSheet("font-weight: 700; color: #475569;")
        right_lay.addWidget(self.lbl_eval_details)

        row_actions = QHBoxLayout()
        self.btn_start_measure = QPushButton("Start Measurement")
        self.btn_start_measure.setObjectName("primaryActionButton")
        self.btn_start_measure.clicked.connect(self._on_start_measure_clicked)
        row_actions.addWidget(self.btn_start_measure)

        self.btn_select_attempt = QPushButton("Use Selected Attempt")
        self.btn_select_attempt.clicked.connect(self._on_select_attempt_clicked)
        row_actions.addWidget(self.btn_select_attempt)
        right_lay.addLayout(row_actions)

        self.tbl_attempts = QTableWidget(0, 5)
        self.tbl_attempts.setHorizontalHeaderLabels(
            ["#", "Meas ID", "Actual", "Unit", "Status"]
        )
        self.tbl_attempts.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_attempts.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        right_lay.addWidget(self.tbl_attempts)

        splitter.addWidget(right_box)
        splitter.setSizes([260, 460])
        root.addWidget(splitter, 1)

        # Bottom Summary Bar
        self.lbl_summary_bar = QLabel("0 PASS | 0 FAIL | 0 PENDING")
        self.lbl_summary_bar.setStyleSheet(
            "background-color: #F1F5F9; padding: 5px 8px; border: 1px solid #CBD5E1; font-weight: 700;"
        )
        root.addWidget(self.lbl_summary_bar)

    def _on_sample_combo_changed(self, _idx: int) -> None:
        sid = self.cmb_sample.currentData()
        if sid:
            self.sample_changed.emit(str(sid))

    def _on_char_item_changed(
        self,
        current: QListWidgetItem | None,
        _prev: QListWidgetItem | None,
    ) -> None:
        if current is None:
            return
        cid = current.data(Qt.ItemDataRole.UserRole)
        if cid:
            self.characteristic_selected.emit(str(cid))

    def _on_start_measure_clicked(self) -> None:
        item = self.lst_characteristics.currentItem()
        if item is not None:
            cid = item.data(Qt.ItemDataRole.UserRole)
            if cid:
                self.start_measurement_requested.emit(str(cid))

    def _on_select_attempt_clicked(self) -> None:
        char_item = self.lst_characteristics.currentItem()
        row = self.tbl_attempts.currentRow()
        if char_item is None or row < 0:
            return
        cid = str(char_item.data(Qt.ItemDataRole.UserRole))
        id_item = self.tbl_attempts.item(row, 0)
        if id_item is None:
            return
        att_id = str(id_item.data(Qt.ItemDataRole.UserRole))
        if cid and att_id:
            self.select_attempt_requested.emit(cid, att_id)

    def set_batch_header(self, text: str) -> None:
        self.lbl_batch_info.setText(text)

    def populate_samples(self, samples: list[tuple[str, str]], active_sample_id: str | None) -> None:
        self.cmb_sample.blockSignals(True)
        self.cmb_sample.clear()
        sel_idx = 0
        for idx, (sid, label) in enumerate(samples):
            self.cmb_sample.addItem(label, sid)
            if sid == active_sample_id:
                sel_idx = idx
        if samples:
            self.cmb_sample.setCurrentIndex(sel_idx)
        self.cmb_sample.blockSignals(False)

    def populate_characteristics(
        self,
        characteristics: list[InspectionCharacteristic],
        evals_by_char: dict[str, CharacteristicEvaluation],
        summary: SampleInspectionSummary,
        selected_char_id: str | None = None,
    ) -> None:
        self.lst_characteristics.blockSignals(True)
        self.lst_characteristics.clear()
        sel_row = 0
        for idx, ch in enumerate(characteristics):
            ev = evals_by_char.get(ch.id)
            res = ev.result.value if ev is not None else EvaluationResult.PENDING.value
            tag = "----" if res == EvaluationResult.PENDING.value else res
            item = QListWidgetItem(f"[{ch.sequence}] {ch.characteristic_name}   {tag}")
            item.setData(Qt.ItemDataRole.UserRole, ch.id)
            self.lst_characteristics.addItem(item)
            if selected_char_id and ch.id == selected_char_id:
                sel_row = idx
        if characteristics:
            self.lst_characteristics.setCurrentRow(sel_row)
        self.lst_characteristics.blockSignals(False)

        self.lbl_progress.setText(
            f"Progress: {summary.completed_characteristics}/{summary.required_characteristics}"
        )
        self.lbl_summary_bar.setText(
            f"{summary.passed_characteristics} PASS | "
            f"{summary.failed_characteristics} FAIL | "
            f"{summary.pending_characteristics} PENDING | "
            f"Overall: {summary.overall_result.value}"
        )

    def show_characteristic_details(
        self,
        ch: InspectionCharacteristic | None,
        ev: CharacteristicEvaluation | None,
        attempts: list[MeasurementAttempt],
    ) -> None:
        if ch is None:
            self.lbl_char_title.setText("Select a characteristic to inspect")
            self.lbl_spec_details.setText("Nominal: — | Lower Tol: — | Upper Tol: —")
            self.lbl_eval_details.setText("Actual: — | Deviation: — | Result: PENDING")
            self.tbl_attempts.setRowCount(0)
            return

        self.lbl_char_title.setText(f"{ch.characteristic_code} — {ch.characteristic_name}")
        self.lbl_spec_details.setText(
            f"Nominal: {ch.nominal_value:.3f} {ch.unit.value} | "
            f"Lower Tol: {ch.lower_tolerance:+.3f} | Upper Tol: {ch.upper_tolerance:+.3f} | "
            f"Limits: [{ch.lower_limit:.3f}, {ch.upper_limit:.3f}]"
        )
        if ev is not None and ev.actual_value_snapshot is not None:
            dev_s = (
                f"{ev.deviation_snapshot:+.4f} {ev.unit_snapshot}"
                if ev.deviation_snapshot is not None
                else "—"
            )
            self.lbl_eval_details.setText(
                f"Actual: {ev.actual_value_snapshot:.4f} {ev.unit_snapshot} | "
                f"Deviation: {dev_s} | Result: {ev.result.value}"
            )
            color = (
                "#15803D"
                if ev.result == EvaluationResult.PASS
                else ("#B91C1C" if ev.result in (EvaluationResult.FAIL, EvaluationResult.INVALID) else "#B45309")
            )
            self.lbl_eval_details.setStyleSheet(f"font-weight: 700; color: {color};")
        else:
            res_txt = ev.result.value if ev is not None else "PENDING"
            self.lbl_eval_details.setText(f"Actual: — | Deviation: — | Result: {res_txt}")
            self.lbl_eval_details.setStyleSheet("font-weight: 700; color: #B45309;")

        self.tbl_attempts.setRowCount(len(attempts))
        for r, att in enumerate(attempts):
            it_num = QTableWidgetItem(str(att.attempt_number))
            it_num.setData(Qt.ItemDataRole.UserRole, att.id)
            self.tbl_attempts.setItem(r, 0, it_num)
            self.tbl_attempts.setItem(r, 1, QTableWidgetItem(att.measurement_record_id))
            act_txt = f"{att.actual_value:.4f}" if att.actual_value is not None else "Invalid"
            self.tbl_attempts.setItem(r, 2, QTableWidgetItem(act_txt))
            self.tbl_attempts.setItem(r, 3, QTableWidgetItem(att.unit))
            st_txt = (
                "★ SELECTED"
                if att.selection_status == AttemptSelectionStatus.SELECTED
                else att.selection_status.value
            )
            self.tbl_attempts.setItem(r, 4, QTableWidgetItem(st_txt))
