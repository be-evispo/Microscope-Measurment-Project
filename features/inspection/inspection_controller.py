"""Feature Controller mediating QC Inspection Engine, MeasurementController, DB, and UI."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox, QWidget

from core.inspection.inspection_engine import InspectionEngine
from core.measurement.measurement_models import MeasurementRecord
from database.database import DatabaseSessionManager
from database.inspection_repository import InspectionRepository
from exports.inspection_excel_exporter import InspectionExcelExporter
from exports.inspection_pdf_exporter import InspectionPdfExporter
from features.measurement.measurement_controller import MeasurementController
from ui.inspection.inspection_profile_dialog import InspectionProfileDialog
from ui.inspection.inspection_workspace import InspectionWorkspace
from ui.status_bar import MicroscopeStatusBar

logger = logging.getLogger(__name__)


class InspectionController(QObject):
    """Coordinates QC specification profiles, batches/samples, measurement association, and reports."""

    def __init__(
        self,
        measurement_controller: MeasurementController,
        workspace: InspectionWorkspace,
        status_bar: MicroscopeStatusBar,
        db_manager: DatabaseSessionManager | None = None,
        parent_window: QWidget | None = None,
    ) -> None:
        super().__init__(parent_window)
        self.engine = InspectionEngine()
        self.repository = InspectionRepository(db_manager) if db_manager is not None else None
        self.measurement_controller = measurement_controller
        self.workspace = workspace
        self.status_bar = status_bar
        self.parent_window = parent_window

        self._active_batch_id: str | None = None
        self._active_sample_id: str | None = None
        self._active_characteristic_id: str | None = None
        self._armed_characteristic_id: str | None = None

        if self.repository is not None:
            try:
                self.repository.load_into_engine(self.engine)
            except Exception as exc:
                logger.debug("Inspection DB hydration skipped: %s", exc)

        self._connect_signals()
        self.refresh_workspace()

    def _connect_signals(self) -> None:
        self.measurement_controller.measurement_created.connect(self._on_measurement_created)

        self.workspace.manage_profiles_requested.connect(self.open_profile_manager)
        self.workspace.new_batch_requested.connect(self.prompt_new_batch)
        self.workspace.sample_changed.connect(self.select_sample)
        self.workspace.characteristic_selected.connect(self.select_characteristic)
        self.workspace.start_measurement_requested.connect(self.arm_characteristic_measurement)
        self.workspace.select_attempt_requested.connect(self.select_attempt)
        self.workspace.complete_session_requested.connect(self.complete_active_session)
        self.workspace.approve_session_requested.connect(self.approve_active_session)
        self.workspace.export_excel_requested.connect(self.prompt_export_excel)
        self.workspace.export_pdf_requested.connect(self.prompt_export_pdf)

    # ------------------------------------------------------------------
    # Profile & Batch Management
    # ------------------------------------------------------------------

    def open_profile_manager(self) -> None:
        dlg = InspectionProfileDialog(
            self.engine,
            repository=self.repository,
            parent=self.parent_window,
        )
        dlg.exec()
        self.refresh_workspace()

    def prompt_new_batch(self) -> None:
        active_profs = self.engine.list_profiles(active_only=True)
        if not active_profs:
            QMessageBox.information(
                self.parent_window,
                "No Active QC Profile",
                "Please create an active Inspection Profile first.",
            )
            self.open_profile_manager()
            active_profs = self.engine.list_profiles(active_only=True)
            if not active_profs:
                return

        labels = [f"{p.profile_code} — {p.profile_name}" for p in active_profs]
        chosen, ok1 = QInputDialog.getItem(
            self.parent_window,
            "New QC Inspection",
            "Select Specification Profile:",
            labels,
            0,
            False,
        )
        if not ok1:
            return
        prof = active_profs[labels.index(chosen)]
        ver = self.engine.get_active_version(prof.id)
        if ver is None:
            return

        batch_num, ok2 = QInputDialog.getText(
            self.parent_window,
            "New QC Inspection",
            "Batch / Part Number:",
            text=f"BATCH-{len(self.engine.list_batches()) + 1:03d}",
        )
        if not ok2 or not batch_num.strip():
            return

        sample_cnt, ok3 = QInputDialog.getInt(
            self.parent_window,
            "Sample Count",
            "Number of Samples (1 = Single-Part Inspection):",
            1,
            1,
            500,
            1,
        )
        if not ok3:
            return

        self.start_batch(batch_num.strip(), ver.id, sample_count=sample_cnt)

    def start_batch(
        self,
        batch_number: str,
        profile_version_id: str,
        *,
        sample_count: int = 1,
        inspector: str = "Operator",
    ) -> str:
        batch, samples, sessions = self.engine.create_batch(
            batch_number=batch_number,
            profile_version_id=profile_version_id,
            sample_count=sample_count,
            inspector=inspector,
        )
        if self.repository is not None:
            evals_by_sess = {
                s.id: self.engine.list_evaluations(s.id) for s in sessions
            }
            self.repository.save_batch_bundle(batch, samples, sessions, evals_by_sess)

        self._active_batch_id = batch.id
        self._active_sample_id = samples[0].id if samples else None
        ver = self.engine.get_version(profile_version_id)
        self._active_characteristic_id = (
            ver.characteristics[0].id if (ver and ver.characteristics) else None
        )
        self.refresh_workspace()
        return batch.id

    def select_sample(self, sample_id: str) -> None:
        self._active_sample_id = sample_id
        self._armed_characteristic_id = None
        self.refresh_workspace()

    def select_characteristic(self, characteristic_id: str) -> None:
        self._active_characteristic_id = characteristic_id
        self.refresh_details_only()

    def arm_characteristic_measurement(self, characteristic_id: str) -> None:
        """Arm a characteristic and select its measurement tool on the viewport."""
        if self._active_batch_id is None or self._active_sample_id is None:
            return
        batch = self.engine.get_batch(self._active_batch_id)
        if batch is None:
            return
        ver = self.engine.get_version(batch.profile_version_id)
        if ver is None:
            return
        ch = next((c for c in ver.characteristics if c.id == characteristic_id), None)
        if ch is None:
            return

        self._active_characteristic_id = characteristic_id
        self._armed_characteristic_id = characteristic_id
        self.measurement_controller.select_tool(ch.measurement_type)
        self.status_bar.showMessage(
            f"QC Measurement Armed for '{ch.characteristic_name}' "
            f"({ch.nominal_value:.3f} {ch.lower_tolerance:+.3f}/{ch.upper_tolerance:+.3f} {ch.unit.value})."
        )

    def _on_measurement_created(self, record: object) -> None:
        if not isinstance(record, MeasurementRecord):
            return
        if self._armed_characteristic_id is None or self._active_sample_id is None:
            return

        sess = self.engine.get_session_for_sample(self._active_sample_id)
        if sess is None or sess.is_locked:
            return

        char_id = self._armed_characteristic_id
        self._armed_characteristic_id = None
        try:
            att, ev = self.engine.associate_measurement_attempt(
                sess.id,
                char_id,
                record,
                select_immediately=True,
            )
            if self.repository is not None:
                self.repository.save_attempt_and_evaluation(
                    att,
                    ev,
                    self.engine.list_attempts(sess.id, char_id),
                )
            self.refresh_workspace()
            self.status_bar.showMessage(
                f"QC Attempt #{att.attempt_number} recorded: {ev.result.value} "
                f"({ev.reason or 'Within specification limits'})."
            )
        except Exception as exc:
            self.status_bar.showMessage(f"QC evaluation skipped: {exc}")

    def select_attempt(self, characteristic_id: str, attempt_id: str) -> None:
        if self._active_sample_id is None:
            return
        sess = self.engine.get_session_for_sample(self._active_sample_id)
        if sess is None:
            return
        try:
            ev = self.engine.select_attempt(sess.id, characteristic_id, attempt_id)
            if self.repository is not None:
                self.repository.update_attempt_selection_and_evaluation(
                    self.engine.list_attempts(sess.id, characteristic_id),
                    ev,
                )
            self.refresh_workspace()
        except Exception as exc:
            QMessageBox.warning(self.parent_window, "Attempt Selection", str(exc))

    def complete_active_session(self) -> None:
        if self._active_sample_id is None:
            return
        sess = self.engine.get_session_for_sample(self._active_sample_id)
        if sess is None:
            return
        try:
            snap = self.engine.complete_session(sess.id)
            samp = self.engine.get_sample(self._active_sample_id)
            if self.repository is not None:
                self.repository.save_session_state(sess, samp)
            self.refresh_workspace()
            self.status_bar.showMessage(
                f"Inspection completed: {snap.overall_result} (Snapshot frozen)."
            )
        except Exception as exc:
            QMessageBox.warning(self.parent_window, "Complete Inspection", str(exc))

    def approve_active_session(self) -> None:
        if self._active_sample_id is None:
            return
        sess = self.engine.get_session_for_sample(self._active_sample_id)
        if sess is None:
            return
        reviewer, ok = QInputDialog.getText(
            self.parent_window,
            "Approve Inspection",
            "Reviewer Name:",
            text="QA Reviewer",
        )
        if not ok:
            return
        try:
            self.engine.approve_session(sess.id, reviewer.strip() or "QA Reviewer")
            if self.repository is not None:
                self.repository.save_session_state(sess)
            self.refresh_workspace()
            self.status_bar.showMessage("Inspection approved.")
        except Exception as exc:
            QMessageBox.warning(self.parent_window, "Approve Inspection", str(exc))

    # ------------------------------------------------------------------
    # Reporting
    # ------------------------------------------------------------------

    def prompt_export_excel(self) -> Path | None:
        if self._active_batch_id is None:
            return None
        path, _ = QFileDialog.getSaveFileName(
            self.parent_window,
            "Export QC Inspection Workbook",
            "MicroMeasure_QC_Inspection.xlsx",
            "Excel Workbook (*.xlsx)",
        )
        if not path:
            return None
        out = InspectionExcelExporter.export_batch_workbook(path, self.engine, self._active_batch_id)
        self.status_bar.showMessage(f"Exported QC Inspection workbook to {out.name}.")
        return out

    def prompt_export_pdf(self) -> Path | None:
        if self._active_batch_id is None:
            return None
        path, _ = QFileDialog.getSaveFileName(
            self.parent_window,
            "Export QC Inspection PDF Report",
            "MicroMeasure_QC_Report.pdf",
            "PDF Document (*.pdf)",
        )
        if not path:
            return None
        out = InspectionPdfExporter.export_batch_report(path, self.engine, self._active_batch_id)
        self.status_bar.showMessage(f"Exported QC Inspection PDF report to {out.name}.")
        return out

    # ------------------------------------------------------------------
    # Workspace Refresh
    # ------------------------------------------------------------------

    def refresh_workspace(self) -> None:
        if self._active_batch_id is None:
            batches = self.engine.list_batches()
            if batches:
                self._active_batch_id = batches[-1].id
        if self._active_batch_id is None:
            self.workspace.set_batch_header("No Active Inspection Batch — Click 'New Batch / Part...'")
            self.workspace.populate_samples([], None)
            self.workspace.show_characteristic_details(None, None, [])
            return

        batch = self.engine.get_batch(self._active_batch_id)
        if batch is None:
            return
        ver = self.engine.get_version(batch.profile_version_id)
        prof = self.engine.get_profile(ver.profile_id) if ver else None
        samples = self.engine.list_samples(batch.id)
        if self._active_sample_id is None and samples:
            self._active_sample_id = samples[0].id

        prof_txt = f"{prof.profile_code} v{ver.version_number}" if (prof and ver) else ""
        self.workspace.set_batch_header(f"Batch: {batch.batch_number} | Spec: {prof_txt}")
        self.workspace.populate_samples(
            [(s.id, f"Sample #{s.sample_number} ({s.serial_number})") for s in samples],
            self._active_sample_id,
        )

        if self._active_sample_id is None or ver is None:
            return
        sess = self.engine.get_session_for_sample(self._active_sample_id)
        if sess is None:
            return

        evals_by_char = {e.characteristic_id: e for e in self.engine.list_evaluations(sess.id)}
        summary = self.engine.summarize_sample(sess.id)
        self.workspace.populate_characteristics(
            ver.characteristics,
            evals_by_char,
            summary,
            selected_char_id=self._active_characteristic_id,
        )
        self.refresh_details_only()

    def refresh_details_only(self) -> None:
        if self._active_batch_id is None or self._active_sample_id is None:
            return
        batch = self.engine.get_batch(self._active_batch_id)
        sess = self.engine.get_session_for_sample(self._active_sample_id)
        if batch is None or sess is None:
            return
        ver = self.engine.get_version(batch.profile_version_id)
        if ver is None:
            return
        ch = next((c for c in ver.characteristics if c.id == self._active_characteristic_id), None)
        if ch is None and ver.characteristics:
            ch = ver.characteristics[0]
            self._active_characteristic_id = ch.id
        if ch is None:
            self.workspace.show_characteristic_details(None, None, [])
            return
        ev = {e.characteristic_id: e for e in self.engine.list_evaluations(sess.id)}.get(ch.id)
        atts = self.engine.list_attempts(sess.id, ch.id)
        self.workspace.show_characteristic_details(ch, ev, atts)
