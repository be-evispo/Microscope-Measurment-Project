"""Interactive Manual Image Alignment & Registration Dialog (Phase 7 — Section 12.4)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class ManualAlignmentDialog(QDialog):
    """Allows the operator to adjust ΔX, ΔY, Rotation (Δθ), and Scale with real-time preview."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        initial_dx: float = 0.0,
        initial_dy: float = 0.0,
        initial_rotation_deg: float = 0.0,
        initial_scale: float = 1.0,
        on_preview_changed: Callable[[float, float, float, float], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Manual Image Alignment & Registration")
        self.setMinimumWidth(420)
        self._on_preview_changed = on_preview_changed

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        lbl_info = QLabel(
            "Adjust translation (ΔX, ΔY), rotation (Δθ), and isotropic scale to register "
            "Comparison Image B onto Reference Image A."
        )
        lbl_info.setWordWrap(True)
        layout.addWidget(lbl_info)

        grp = QGroupBox("2D Similarity Transform Parameters")
        form = QFormLayout(grp)

        self.spn_dx = QDoubleSpinBox()
        self.spn_dx.setRange(-5000.0, 5000.0)
        self.spn_dx.setDecimals(2)
        self.spn_dx.setSingleStep(1.0)
        self.spn_dx.setSuffix(" px")
        self.spn_dx.setValue(float(initial_dx))
        self.spn_dx.valueChanged.connect(self._emit_preview)
        form.addRow("Horizontal Offset (ΔX):", self.spn_dx)

        self.spn_dy = QDoubleSpinBox()
        self.spn_dy.setRange(-5000.0, 5000.0)
        self.spn_dy.setDecimals(2)
        self.spn_dy.setSingleStep(1.0)
        self.spn_dy.setSuffix(" px")
        self.spn_dy.setValue(float(initial_dy))
        self.spn_dy.valueChanged.connect(self._emit_preview)
        form.addRow("Vertical Offset (ΔY):", self.spn_dy)

        self.spn_rot = QDoubleSpinBox()
        self.spn_rot.setRange(-180.0, 180.0)
        self.spn_rot.setDecimals(2)
        self.spn_rot.setSingleStep(0.5)
        self.spn_rot.setSuffix(" °")
        self.spn_rot.setValue(float(initial_rotation_deg))
        self.spn_rot.valueChanged.connect(self._emit_preview)
        form.addRow("Rotation Angle (Δθ):", self.spn_rot)

        self.spn_scale = QDoubleSpinBox()
        self.spn_scale.setRange(0.10, 10.0)
        self.spn_scale.setDecimals(4)
        self.spn_scale.setSingleStep(0.01)
        self.spn_scale.setSuffix(" ×")
        self.spn_scale.setValue(float(initial_scale))
        self.spn_scale.valueChanged.connect(self._emit_preview)
        form.addRow("Isotropic Scale:", self.spn_scale)

        layout.addWidget(grp)

        row_btns = QHBoxLayout()
        self.btn_reset = QPushButton("Reset to Identity (0, 0, 0°, 1.0×)")
        self.btn_reset.clicked.connect(self.reset_values)
        row_btns.addWidget(self.btn_reset)
        row_btns.addStretch(1)
        layout.addLayout(row_btns)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def reset_values(self) -> None:
        """Reset all alignment parameters to identity."""
        for spn in (self.spn_dx, self.spn_dy, self.spn_rot, self.spn_scale):
            spn.blockSignals(True)
        self.spn_dx.setValue(0.0)
        self.spn_dy.setValue(0.0)
        self.spn_rot.setValue(0.0)
        self.spn_scale.setValue(1.0)
        for spn in (self.spn_dx, self.spn_dy, self.spn_rot, self.spn_scale):
            spn.blockSignals(False)
        self._emit_preview()

    def values(self) -> tuple[float, float, float, float]:
        """Return `(dx, dy, rotation_deg, scale)`."""
        return (
            float(self.spn_dx.value()),
            float(self.spn_dy.value()),
            float(self.spn_rot.value()),
            float(self.spn_scale.value()),
        )

    def _emit_preview(self) -> None:
        if self._on_preview_changed is not None:
            dx, dy, rot, scale = self.values()
            self._on_preview_changed(dx, dy, rot, scale)
