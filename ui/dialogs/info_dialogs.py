"""Informational, phase-status, and metrology limitation dialogs."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from app.constants import APP_NAME, APP_SUBTITLE, APP_VERSION


class AboutDialog(QDialog):
    """Displays application version, architecture overview, and metrology disclaimer."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"About {APP_NAME}")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        title = QLabel(f"<h2>{APP_NAME} v{APP_VERSION}</h2>")
        subtitle = QLabel(f"<b>{APP_SUBTITLE}</b>")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        info_box = QGroupBox("System & Architecture")
        form = QFormLayout(info_box)
        form.addRow("Architecture:", QLabel("Modular Multi-Layer Desktop Platform (v1.0.0 Release)"))
        form.addRow("UI Framework:", QLabel("PySide6 (Qt6 Industrial Instrument Layout)"))
        form.addRow("Vision & Math:", QLabel("OpenCV, NumPy, Exact Floating-Point Image Space Engine"))
        form.addRow("Persistence & Export:", QLabel("SQLite + SQLAlchemy 2.x, OpenPyXL (.xlsx), ReportLab (.pdf)"))
        layout.addWidget(info_box)

        disclaimer_box = QGroupBox("Measurement Accuracy & Metrology Notice")
        disclaimer_layout = QVBoxLayout(disclaimer_box)
        disclaimer_text = QLabel(
            "MicroMeasure distinguishes strictly between uncalibrated pixel measurements, "
            "calibrated physical measurements, and automated image-derived detections.\n\n"
            "Physical measurements are estimates derived from user-supplied reference "
            "calibration and are subject to optical distortion, camera resolution, lens "
            "aberration, perspective error, and edge quantization. Results are not "
            "automatically equivalent to accredited traceable metrology without independent "
            "validation."
        )
        disclaimer_text.setWordWrap(True)
        disclaimer_layout.addWidget(disclaimer_text)
        layout.addWidget(disclaimer_box)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)


def show_phase_notice(parent: QWidget | None, feature_name: str, target_phase: str) -> None:
    """Display a transparent, non-deceptive notice when a user triggers a future-phase action."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(f"{APP_NAME} — Scheduled Module ({target_phase})")
    dialog.setMinimumWidth(440)

    layout = QVBoxLayout(dialog)
    header = QLabel(f"<b>{feature_name}</b>")
    header.setAlignment(Qt.AlignmentFlag.AlignLeft)
    body = QLabel(
        f"This interface control is wired to the MicroMeasure architecture and is "
        f"scheduled for full implementation in <b>{target_phase}</b>.\n\n"
        f"Current active build: <b>Phase 1 — Foundation and GUI</b>."
    )
    body.setWordWrap(True)
    layout.addWidget(header)
    layout.addWidget(body)

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
    buttons.accepted.connect(dialog.accept)
    layout.addWidget(buttons)
    dialog.exec()
