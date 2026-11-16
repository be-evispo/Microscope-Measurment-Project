"""Report Configuration Dialog for Excel and PDF Metrology Reports (Phase 9)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from exports.excel_exporter import ReportMetadata


class ReportConfigurationDialog(QDialog):
    """Allows the operator to enter report metadata and options before exporting to PDF or Excel."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        initial_metadata: ReportMetadata | None = None,
        is_pdf_report: bool = True,
    ) -> None:
        super().__init__(parent)
        meta = initial_metadata or ReportMetadata()
        self.setWindowTitle(
            "Generate PDF Inspection Report"
            if is_pdf_report
            else "Export Measurement Workbook to Excel (.xlsx)"
        )
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        grp_info = QGroupBox("Report Header & Specimen Details")
        form = QFormLayout(grp_info)

        self.txt_title = QLineEdit(meta.report_title)
        form.addRow("Report Title:", self.txt_title)

        self.txt_project = QLineEdit(meta.project_name)
        form.addRow("Project Name:", self.txt_project)

        self.txt_part = QLineEdit(meta.part_number)
        self.txt_part.setPlaceholderText("Optional (e.g., PN-4092-REV-B)")
        form.addRow("Part / Specimen ID:", self.txt_part)

        self.txt_operator = QLineEdit(meta.operator_name)
        self.txt_operator.setPlaceholderText("Optional (e.g., QA Metrology Engineer)")
        form.addRow("Operator Name:", self.txt_operator)

        self.spn_decimals = QSpinBox()
        self.spn_decimals.setRange(0, 5)
        self.spn_decimals.setValue(meta.decimals)
        form.addRow("Numeric Precision (Decimals):", self.spn_decimals)

        self.txt_notes = QPlainTextEdit(meta.notes)
        self.txt_notes.setPlaceholderText("Inspector notes, pass/fail remarks, or optical conditions...")
        self.txt_notes.setMaximumHeight(85)
        form.addRow("Inspector Notes:", self.txt_notes)

        self.chk_include_image = QCheckBox("Embed Annotated Inspection Image in PDF Report")
        self.chk_include_image.setChecked(meta.include_annotated_image)
        self.chk_include_image.setVisible(is_pdf_report)
        form.addRow(self.chk_include_image)

        self.chk_scale_bar = QCheckBox("Render Scale Bar on Annotated Image")
        self.chk_scale_bar.setChecked(meta.include_scale_bar)
        self.chk_scale_bar.setVisible(is_pdf_report)
        form.addRow(self.chk_scale_bar)

        layout.addWidget(grp_info)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def report_metadata(self) -> ReportMetadata:
        """Return a configured `ReportMetadata` instance."""
        return ReportMetadata(
            report_title=self.txt_title.text().strip() or "MicroMeasure Metrology Inspection Report",
            project_name=self.txt_project.text().strip() or "Standard Inspection Session",
            part_number=self.txt_part.text().strip(),
            operator_name=self.txt_operator.text().strip(),
            notes=self.txt_notes.toPlainText().strip(),
            decimals=int(self.spn_decimals.value()),
            include_scale_bar=bool(self.chk_scale_bar.isChecked()),
            include_annotated_image=bool(self.chk_include_image.isChecked()),
        )
