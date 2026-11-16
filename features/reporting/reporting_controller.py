"""Feature coordinator for Phase 9 — Excel, PDF, and Annotated Image Reporting."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import numpy.typing as npt
from PySide6.QtWidgets import QFileDialog, QMessageBox, QWidget

from core.calibration.calibration_engine import CalibrationEngine
from core.imaging.image_manager import ImageManager
from core.imaging.image_metadata import ImageMetadata
from core.measurement.measurement_engine import MeasurementEngine
from exports.annotated_image_exporter import AnnotatedImageExporter
from exports.excel_exporter import ExcelExporter, ReportMetadata
from exports.pdf_exporter import PdfExporter
from features.project_manager.project_controller import ProjectController
from ui.dialogs.report_dialog import ReportConfigurationDialog
from ui.menu_bar import MicroscopeMenuBar
from ui.results_panel import MeasurementResultsPanel
from ui.right_toolbar import RightToolbarPanel
from ui.status_bar import MicroscopeStatusBar
from ui.viewport import MicroscopeViewport

logger = logging.getLogger(__name__)


class ReportingController:
    """Coordinates exporting measurements and annotated images to Excel (.xlsx), PDF (.pdf), and image files."""

    def __init__(
        self,
        *,
        image_manager: ImageManager,
        measurement_engine: MeasurementEngine,
        calibration_engine: CalibrationEngine,
        project_controller: ProjectController,
        viewport: MicroscopeViewport,
        right_toolbar: RightToolbarPanel,
        menu_bar: MicroscopeMenuBar,
        results_panel: MeasurementResultsPanel,
        status_bar: MicroscopeStatusBar,
        parent_window: QWidget,
    ) -> None:
        self.image_manager = image_manager
        self.measurement_engine = measurement_engine
        self.calibration_engine = calibration_engine
        self.project_controller = project_controller
        self.viewport = viewport
        self.right_toolbar = right_toolbar
        self.menu_bar = menu_bar
        self.results_panel = results_panel
        self.status_bar = status_bar
        self.parent_window = parent_window

        self._connect_signals()

    def _connect_signals(self) -> None:
        self.menu_bar.export_excel_requested.connect(self.prompt_export_excel)
        self.menu_bar.export_pdf_requested.connect(self.prompt_export_pdf)
        self.menu_bar.export_annotated_image_requested.connect(
            self.prompt_export_annotated_image
        )
        self.results_panel.export_excel_requested.connect(self.prompt_export_excel)
        self.results_panel.export_pdf_requested.connect(self.prompt_export_pdf)

    def _current_image_bgr(self) -> npt.NDArray[np.uint8] | None:
        active = self.image_manager.active_image
        if active is not None and active.size > 0:
            return active.copy()
        return self.viewport.current_image_bgr

    def _current_image_metadata(self) -> ImageMetadata | None:
        if self.image_manager.metadata is not None:
            return self.image_manager.metadata
        w, h = self.viewport.image_dimensions
        if w > 0 and h > 0:
            return ImageMetadata(
                filename="Synthetic Stage Reticle",
                width=w,
                height=h,
                channels=3,
                camera_identifier="Synthetic Reticle",
            )
        return None

    def _build_default_report_metadata(self) -> ReportMetadata:
        proj = self.project_controller.active_project_summary
        decimals = int(self.right_toolbar.spn_decimals.value())
        if proj is not None:
            return ReportMetadata(
                report_title="MicroMeasure Metrology Inspection Report",
                project_name=proj.name,
                part_number=proj.part_number,
                operator_name=proj.operator_name,
                notes=proj.notes,
                decimals=decimals,
            )
        return ReportMetadata(decimals=decimals)

    # ------------------------------------------------------------------
    # Direct Programmatic Exporters
    # ------------------------------------------------------------------

    def export_excel(
        self,
        file_path: str | Path,
        report_metadata: ReportMetadata | None = None,
    ) -> Path:
        """Export current measurements and metadata to an `.xlsx` workbook."""
        meta = report_metadata or self._build_default_report_metadata()
        out = ExcelExporter.export_workbook(
            file_path,
            list(self.measurement_engine.records),
            calibration_profile=self.calibration_engine.active_profile,
            image_metadata=self._current_image_metadata(),
            report_metadata=meta,
        )
        self.status_bar.showMessage(f"Exported Excel measurement workbook to {out.name}.")
        return out

    def export_pdf(
        self,
        file_path: str | Path,
        report_metadata: ReportMetadata | None = None,
    ) -> Path:
        """Generate a printable PDF metrology inspection report."""
        meta = report_metadata or self._build_default_report_metadata()
        out = PdfExporter.export_report(
            file_path,
            list(self.measurement_engine.records),
            image_bgr=self._current_image_bgr(),
            calibration_profile=self.calibration_engine.active_profile,
            image_metadata=self._current_image_metadata(),
            report_metadata=meta,
        )
        self.status_bar.showMessage(f"Generated PDF inspection report: {out.name}.")
        return out

    def export_annotated_image(
        self,
        file_path: str | Path,
        *,
        decimals: int | None = None,
        include_scale_bar: bool = True,
    ) -> Path:
        """Export full-resolution image with rendered measurement overlays and scale bar."""
        img = self._current_image_bgr()
        if img is None:
            raise ValueError("No active image in the viewport to export.")
        prec = decimals if decimals is not None else int(self.right_toolbar.spn_decimals.value())
        out = AnnotatedImageExporter.export_to_file(
            file_path,
            img,
            list(self.measurement_engine.records),
            calibration_profile=self.calibration_engine.active_profile,
            decimals=prec,
            include_scale_bar=include_scale_bar,
        )
        self.status_bar.showMessage(f"Exported annotated inspection image to {out.name}.")
        return out

    # ------------------------------------------------------------------
    # Interactive Dialog Prompts
    # ------------------------------------------------------------------

    def prompt_export_excel(self) -> Path | None:
        """Prompt user for report metadata and destination `.xlsx` path."""
        dlg = ReportConfigurationDialog(
            self.parent_window,
            initial_metadata=self._build_default_report_metadata(),
            is_pdf_report=False,
        )
        if not dlg.exec():
            return None

        file_path, _ = QFileDialog.getSaveFileName(
            self.parent_window,
            "Export Measurements to Excel Workbook",
            "MicroMeasure_Results.xlsx",
            "Excel Workbook (*.xlsx)",
        )
        if not file_path:
            return None

        try:
            return self.export_excel(file_path, dlg.report_metadata())
        except Exception as exc:
            logger.exception("Failed to export Excel workbook")
            QMessageBox.critical(
                self.parent_window,
                "Excel Export Error",
                f"Failed to export Excel workbook:\n{exc}",
            )
            return None

    def prompt_export_pdf(self) -> Path | None:
        """Prompt user for report metadata and destination `.pdf` path."""
        dlg = ReportConfigurationDialog(
            self.parent_window,
            initial_metadata=self._build_default_report_metadata(),
            is_pdf_report=True,
        )
        if not dlg.exec():
            return None

        file_path, _ = QFileDialog.getSaveFileName(
            self.parent_window,
            "Generate PDF Metrology Inspection Report",
            "MicroMeasure_Inspection_Report.pdf",
            "PDF Document (*.pdf)",
        )
        if not file_path:
            return None

        try:
            return self.export_pdf(file_path, dlg.report_metadata())
        except Exception as exc:
            logger.exception("Failed to generate PDF inspection report")
            QMessageBox.critical(
                self.parent_window,
                "PDF Report Error",
                f"Failed to generate PDF inspection report:\n{exc}",
            )
            return None

    def prompt_export_annotated_image(self) -> Path | None:
        """Prompt user for destination path and save annotated image with overlays."""
        if self._current_image_bgr() is None:
            QMessageBox.information(
                self.parent_window,
                "No Image Loaded",
                "Load or capture an image before exporting an annotated image.",
            )
            return None

        file_path, _ = QFileDialog.getSaveFileName(
            self.parent_window,
            "Export Annotated Image with Overlays",
            "MicroMeasure_Annotated.png",
            "PNG Image (*.png);;JPEG Image (*.jpg *.jpeg);;Bitmap (*.bmp);;TIFF Image (*.tif *.tiff)",
        )
        if not file_path:
            return None

        try:
            return self.export_annotated_image(file_path)
        except Exception as exc:
            logger.exception("Failed to export annotated image")
            QMessageBox.critical(
                self.parent_window,
                "Annotated Image Export Error",
                f"Failed to export annotated image:\n{exc}",
            )
            return None
