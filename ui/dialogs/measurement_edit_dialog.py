"""Dialog for editing a measurement's label and inspection notes."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)


class MeasurementEditDialog(QDialog):
    """Allows editing the label and notes of a MeasurementRecord."""

    def __init__(
        self,
        measurement_id: str,
        current_label: str,
        current_notes: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Edit Measurement ({measurement_id})")
        self.setMinimumWidth(400)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.txt_label = QLineEdit(current_label)
        form.addRow("Label:", self.txt_label)

        self.txt_notes = QPlainTextEdit(current_notes)
        self.txt_notes.setMaximumHeight(90)
        form.addRow("Notes:", self.txt_notes)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> tuple[str, str]:
        """Return (label, notes) entered by the user."""
        return (self.txt_label.text().strip(), self.txt_notes.toPlainText().strip())
