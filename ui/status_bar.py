"""Industrial status bar displaying Camera, Resolution, FPS, Cursor, Zoom, Calibration, and Unit."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QStatusBar, QWidget

from app.constants import CameraState, MeasurementToolType, MeasurementUnit
from core.drafting_assistance.ortho_settings import OrthoSettings
from core.drafting_assistance.snap_settings import SnapSettings
from core.drafting_assistance.tracking_settings import TrackingSettings


class MicroscopeStatusBar(QStatusBar):
    """Multi-segment status bar modeled after professional microscope workstations."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizeGripEnabled(True)

        self.lbl_camera = self._create_segment("Camera: Disconnected")
        self.lbl_resolution = self._create_segment("Resolution: —")
        self.lbl_fps = self._create_segment("FPS: 0.0")
        self.lbl_cursor = self._create_segment("X: — , Y: — px")
        self.lbl_zoom = self._create_segment("Zoom: 100.0%")
        self.lbl_calibration = self._create_segment("Calibration: Uncalibrated (Pixel Mode)")
        self.lbl_unit = self._create_segment(f"Unit: {MeasurementUnit.PIXEL.value}")
        self.lbl_tool = self._create_segment("Tool: Select")
        self.lbl_osnap = self._create_segment("OSNAP: ON (8.0 px)")
        self.lbl_ortho = self._create_segment("ORTHO: OFF")
        self.lbl_ost = self._create_segment("OST: OFF")

        self.addPermanentWidget(self.lbl_camera)
        self.addPermanentWidget(self.lbl_resolution)
        self.addPermanentWidget(self.lbl_fps)
        self.addPermanentWidget(self.lbl_cursor)
        self.addPermanentWidget(self.lbl_zoom)
        self.addPermanentWidget(self.lbl_calibration)
        self.addPermanentWidget(self.lbl_unit)
        self.addPermanentWidget(self.lbl_tool)
        self.addPermanentWidget(self.lbl_osnap)
        self.addPermanentWidget(self.lbl_ortho)
        self.addPermanentWidget(self.lbl_ost)

        self.showMessage("Ready — Phase 1 Foundation & UI initialized.")

    def _create_segment(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("statusSegment")
        return label

    def update_camera_state(self, state: CameraState, device_name: str = "") -> None:
        """Update camera status segment."""
        suffix = f" ({device_name})" if device_name else ""
        self.lbl_camera.setText(f"Camera: {state.value}{suffix}")

    def update_resolution(self, width: int, height: int) -> None:
        """Update image/stream resolution display."""
        if width <= 0 or height <= 0:
            self.lbl_resolution.setText("Resolution: —")
        else:
            self.lbl_resolution.setText(f"Resolution: {width} × {height}")

    def update_fps(self, fps: float) -> None:
        """Update live stream frame rate display."""
        self.lbl_fps.setText(f"FPS: {fps:.1f}")

    def update_cursor_position(
        self,
        image_x: float | None,
        image_y: float | None,
        pixel_info: str = "",
    ) -> None:
        """Update cursor image-space coordinates."""
        if image_x is None or image_y is None:
            self.lbl_cursor.setText("X: — , Y: — px")
        else:
            extra = f" | {pixel_info}" if pixel_info else ""
            self.lbl_cursor.setText(f"X: {image_x:7.2f}, Y: {image_y:7.2f} px{extra}")

    def update_zoom(self, zoom_factor: float) -> None:
        """Update viewport zoom percentage."""
        self.lbl_zoom.setText(f"Zoom: {zoom_factor * 100.0:.1f}%")

    def update_calibration(
        self,
        profile_name: str | None,
        scale_text: str = "",
        is_valid: bool = True,
        warning_tooltip: str = "",
    ) -> None:
        """Update active calibration status and context validity indicator."""
        if not profile_name:
            self.lbl_calibration.setText("Calibration: Uncalibrated (Pixel Mode)")
            self.lbl_calibration.setToolTip("No physical calibration profile is active.")
            self.lbl_calibration.setStyleSheet("color: #B45309; font-weight: 600;")
        elif not is_valid:
            detail = f" ({scale_text})" if scale_text else ""
            self.lbl_calibration.setText(f"Calibration: ⚠ {profile_name}{detail}")
            self.lbl_calibration.setToolTip(warning_tooltip)
            self.lbl_calibration.setStyleSheet("color: #D97706; font-weight: 700;")
        else:
            detail = f" ({scale_text})" if scale_text else ""
            self.lbl_calibration.setText(f"Calibration: {profile_name}{detail}")
            self.lbl_calibration.setToolTip("Active calibration matches current camera and resolution.")
            self.lbl_calibration.setStyleSheet("color: #15803D; font-weight: 600;")

    def update_unit(self, unit: MeasurementUnit | str) -> None:
        """Update active measurement unit indicator."""
        unit_str = unit.value if isinstance(unit, MeasurementUnit) else str(unit)
        self.lbl_unit.setText(f"Unit: {unit_str}")

    def update_active_tool(self, tool: MeasurementToolType) -> None:
        """Update currently selected viewport tool."""
        readable = tool.value.replace("_", " ").title()
        self.lbl_tool.setText(f"Tool: {readable}")

    def update_osnap_state(self, settings: SnapSettings) -> None:
        """Update OSNAP status indicator."""
        if settings.enabled:
            self.lbl_osnap.setText(f"OSNAP: ON ({settings.tolerance_px:.1f} px)")
            self.lbl_osnap.setStyleSheet("color: #EAB308; font-weight: 600;")
        else:
            self.lbl_osnap.setText("OSNAP: OFF")
            self.lbl_osnap.setStyleSheet("color: #6B7280;")

    def update_ortho_state(self, settings: OrthoSettings) -> None:
        """Update Ortho Tracking status indicator."""
        if settings.enabled:
            self.lbl_ortho.setText("ORTHO: ON")
            self.lbl_ortho.setStyleSheet("color: #34D399; font-weight: 600;")
        else:
            self.lbl_ortho.setText("ORTHO: OFF")
            self.lbl_ortho.setStyleSheet("color: #6B7280;")

    def update_tracking_state(self, settings: TrackingSettings) -> None:
        """Update Object Snap Tracking status indicator."""
        if settings.enabled:
            self.lbl_ost.setText("OST: ON")
            self.lbl_ost.setStyleSheet("color: #22D3EE; font-weight: 600;")
        else:
            self.lbl_ost.setText("OST: OFF")
            self.lbl_ost.setStyleSheet("color: #6B7280;")
