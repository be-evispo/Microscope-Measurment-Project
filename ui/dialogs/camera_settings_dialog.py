"""Hardware Camera Controls Dialog for Brightness, Contrast, Exposure, Gain, Focus, WB, Saturation, Sharpness."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from core.camera.camera_manager import CameraManager
from core.camera.camera_settings import CameraControlProperty, ControlCapability


class CameraSettingsDialog(QDialog):
    """Interactive dialog for configuring supported hardware camera properties."""

    def __init__(self, camera_manager: CameraManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.camera_manager = camera_manager
        self.setWindowTitle("USB Microscope Hardware Camera Controls")
        self.setMinimumWidth(520)

        self._sliders: dict[CameraControlProperty, QSlider] = {}
        self._spinboxes: dict[CameraControlProperty, QDoubleSpinBox] = {}

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        active_dev = self.camera_manager.active_device
        dev_title = (
            f"<b>Active Device:</b> {active_dev.name} (Index {active_dev.device_index}, {active_dev.backend.value})"
            if active_dev is not None
            else "<b>Active Device:</b> No Camera Connected"
        )
        lbl_device = QLabel(dev_title)
        layout.addWidget(lbl_device)

        notice = QLabel(
            "Controls not exposed by the USB microscope's UVC/DirectShow firmware are "
            "detected automatically and disabled safely."
        )
        notice.setWordWrap(True)
        notice.setStyleSheet("color: #4F5865; font-size: 8.5pt;")
        layout.addWidget(notice)

        self.grp_controls = QGroupBox("Hardware Sensor & Optics Parameters")
        self.grid = QGridLayout(self.grp_controls)
        self.grid.setSpacing(8)
        layout.addWidget(self.grp_controls)

        self._populate_controls()

        bottom_row = QHBoxLayout()
        btn_refresh = QPushButton("Re-Probe Hardware Capabilities")
        btn_refresh.clicked.connect(self._reprobe_and_refresh)
        bottom_row.addWidget(btn_refresh)
        bottom_row.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        bottom_row.addWidget(buttons)
        layout.addLayout(bottom_row)

    def _populate_controls(self) -> None:
        # Clear existing widgets if refreshed
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._sliders.clear()
        self._spinboxes.clear()

        capabilities = self.camera_manager.get_capabilities()

        labels: dict[CameraControlProperty, str] = {
            CameraControlProperty.BRIGHTNESS: "Brightness",
            CameraControlProperty.CONTRAST: "Contrast",
            CameraControlProperty.EXPOSURE: "Exposure (Log2)",
            CameraControlProperty.GAIN: "Sensor Gain",
            CameraControlProperty.FOCUS: "Optical Focus",
            CameraControlProperty.WHITE_BALANCE: "White Balance (K)",
            CameraControlProperty.SATURATION: "Saturation",
            CameraControlProperty.SHARPNESS: "Sharpness",
        }

        for row, prop in enumerate(CameraControlProperty):
            cap = capabilities.get(
                prop,
                ControlCapability(property_type=prop, supported=False),
            )
            lbl_name = QLabel(f"{labels[prop]}:")
            self.grid.addWidget(lbl_name, row, 0)

            if not cap.supported or not self.camera_manager.is_connected:
                status_text = (
                    "Camera not connected"
                    if not self.camera_manager.is_connected
                    else "Unsupported by camera firmware"
                )
                lbl_unsupported = QLabel(status_text)
                lbl_unsupported.setStyleSheet("color: #8D96A5; font-style: italic;")
                self.grid.addWidget(lbl_unsupported, row, 1, 1, 2)
                continue

            slider = QSlider(Qt.Orientation.Horizontal)
            min_int = int(cap.min_value)
            max_int = int(max(cap.min_value + 1.0, cap.max_value))
            cur_int = int(max(min_int, min(max_int, round(cap.current_value))))
            slider.setRange(min_int, max_int)
            slider.setValue(cur_int)

            spin = QDoubleSpinBox()
            spin.setRange(float(min_int), float(max_int))
            spin.setDecimals(1)
            spin.setSingleStep(cap.step)
            spin.setValue(cap.current_value)

            slider.valueChanged.connect(
                lambda val, p=prop, sp=spin: self._on_slider_changed(p, val, sp)
            )
            spin.valueChanged.connect(
                lambda val, p=prop, sl=slider: self._on_spin_changed(p, val, sl)
            )

            self._sliders[prop] = slider
            self._spinboxes[prop] = spin
            self.grid.addWidget(slider, row, 1)
            self.grid.addWidget(spin, row, 2)

    def _on_slider_changed(
        self,
        prop: CameraControlProperty,
        value: int,
        spin: QDoubleSpinBox,
    ) -> None:
        spin.blockSignals(True)
        spin.setValue(float(value))
        spin.blockSignals(False)
        self.camera_manager.set_control(prop, float(value))

    def _on_spin_changed(
        self,
        prop: CameraControlProperty,
        value: float,
        slider: QSlider,
    ) -> None:
        slider.blockSignals(True)
        slider.setValue(int(round(value)))
        slider.blockSignals(False)
        self.camera_manager.set_control(prop, float(value))

    def _reprobe_and_refresh(self) -> None:
        if self.camera_manager.active_device is not None:
            self.camera_manager.get_capabilities()
        self._populate_controls()
