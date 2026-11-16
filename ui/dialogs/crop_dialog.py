"""Dialog for precise rectangular image cropping in pixel coordinates."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


class CropDialog(QDialog):
    """Allows specifying or refining exact image-space crop coordinates (X, Y, Width, Height)."""

    def __init__(
        self,
        image_width: int,
        image_height: int,
        initial_rect: tuple[int, int, int, int] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.image_width = max(1, image_width)
        self.image_height = max(1, image_height)
        self.setWindowTitle("Crop Microscope Image (Image Coordinates)")
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        lbl_info = QLabel(
            f"<b>Active Image Dimensions:</b> {self.image_width} × {self.image_height} px\n"
            "<br><span style='color:#4F5865; font-size:8.5pt;'>"
            "Original source image is preserved non-destructively; use 'Reset Image' at any time."
            "</span>"
        )
        lbl_info.setWordWrap(True)
        layout.addWidget(lbl_info)

        grp = QGroupBox("Crop Region (Image Space Pixels)")
        form = QFormLayout(grp)

        default_x = self.image_width // 8
        default_y = self.image_height // 8
        default_w = max(1, (self.image_width * 3) // 4)
        default_h = max(1, (self.image_height * 3) // 4)
        if initial_rect is not None:
            default_x, default_y, default_w, default_h = initial_rect

        self.spn_x = QSpinBox()
        self.spn_x.setRange(0, self.image_width - 1)
        self.spn_x.setValue(max(0, min(self.image_width - 1, default_x)))
        self.spn_x.setSuffix(" px")

        self.spn_y = QSpinBox()
        self.spn_y.setRange(0, self.image_height - 1)
        self.spn_y.setValue(max(0, min(self.image_height - 1, default_y)))
        self.spn_y.setSuffix(" px")

        self.spn_w = QSpinBox()
        self.spn_w.setRange(1, self.image_width)
        self.spn_w.setValue(max(1, min(self.image_width - self.spn_x.value(), default_w)))
        self.spn_w.setSuffix(" px")

        self.spn_h = QSpinBox()
        self.spn_h.setRange(1, self.image_height)
        self.spn_h.setValue(max(1, min(self.image_height - self.spn_y.value(), default_h)))
        self.spn_h.setSuffix(" px")

        self.spn_x.valueChanged.connect(self._clamp_dimensions)
        self.spn_y.valueChanged.connect(self._clamp_dimensions)

        form.addRow("Left (X):", self.spn_x)
        form.addRow("Top (Y):", self.spn_y)
        form.addRow("Width (W):", self.spn_w)
        form.addRow("Height (H):", self.spn_h)
        layout.addWidget(grp)

        presets_row = QHBoxLayout()
        btn_80 = QPushButton("Center 80%")
        btn_80.clicked.connect(lambda: self._apply_center_ratio(0.8))
        btn_50 = QPushButton("Center 50%")
        btn_50.clicked.connect(lambda: self._apply_center_ratio(0.5))
        presets_row.addWidget(btn_80)
        presets_row.addWidget(btn_50)
        layout.addLayout(presets_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _clamp_dimensions(self) -> None:
        max_w = max(1, self.image_width - self.spn_x.value())
        max_h = max(1, self.image_height - self.spn_y.value())
        self.spn_w.setMaximum(max_w)
        self.spn_h.setMaximum(max_h)

    def _apply_center_ratio(self, ratio: float) -> None:
        w = max(1, int(round(self.image_width * ratio)))
        h = max(1, int(round(self.image_height * ratio)))
        x = (self.image_width - w) // 2
        y = (self.image_height - h) // 2
        self.spn_x.setValue(x)
        self.spn_y.setValue(y)
        self.spn_w.setValue(w)
        self.spn_h.setValue(h)

    def crop_parameters(self) -> tuple[int, int, int, int]:
        """Return (x, y, width, height) in image pixels."""
        return (
            int(self.spn_x.value()),
            int(self.spn_y.value()),
            int(self.spn_w.value()),
            int(self.spn_h.value()),
        )
