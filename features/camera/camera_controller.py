"""Camera Feature Controller coordinating CameraManager, ImageManager, and UI views."""

from __future__ import annotations

import logging

import numpy as np
import numpy.typing as npt
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QMessageBox, QWidget

from app.constants import CameraState
from core.camera.camera_device import CameraConnectionError, CameraDeviceInfo
from core.camera.camera_manager import CameraManager
from core.camera.camera_settings import CameraBackend
from core.imaging.image_manager import ImageManager
from ui.dialogs.camera_settings_dialog import CameraSettingsDialog
from ui.left_toolbar import LeftToolbarPanel
from ui.menu_bar import MicroscopeMenuBar
from ui.status_bar import MicroscopeStatusBar
from ui.viewport import MicroscopeViewport

logger = logging.getLogger(__name__)


class CameraController(QObject):
    """Bridges the UI camera controls with the UI-independent CameraManager and ImageManager."""

    def __init__(
        self,
        camera_manager: CameraManager,
        image_manager: ImageManager,
        viewport: MicroscopeViewport,
        left_toolbar: LeftToolbarPanel,
        menu_bar: MicroscopeMenuBar,
        status_bar: MicroscopeStatusBar,
        parent_window: QWidget | None = None,
    ) -> None:
        super().__init__(parent_window)
        self.camera_manager = camera_manager
        self.image_manager = image_manager
        self.viewport = viewport
        self.left_toolbar = left_toolbar
        self.menu_bar = menu_bar
        self.status_bar = status_bar
        self.parent_window = parent_window

        self._connect_signals()

    def _connect_signals(self) -> None:
        # CameraManager -> UI
        self.camera_manager.state_changed.connect(self._on_camera_state_changed)
        self.camera_manager.devices_updated.connect(self._on_devices_updated)
        self.camera_manager.frame_ready.connect(self._on_live_frame_ready)
        self.camera_manager.fps_updated.connect(self.status_bar.update_fps)
        self.camera_manager.resolution_updated.connect(self._on_resolution_updated)
        self.camera_manager.error_occurred.connect(self._on_camera_error)

        # Left Toolbar -> Controller
        self.left_toolbar.detect_cameras_requested.connect(self.detect_cameras)
        self.left_toolbar.connect_camera_requested.connect(self.connect_camera)
        self.left_toolbar.disconnect_camera_requested.connect(self.disconnect_camera)
        self.left_toolbar.start_stream_requested.connect(self.start_streaming)
        self.left_toolbar.stop_stream_requested.connect(self.stop_streaming)
        self.left_toolbar.capture_snapshot_requested.connect(self.capture_snapshot)
        self.left_toolbar.resolution_change_requested.connect(self.change_resolution)
        self.left_toolbar.fps_change_requested.connect(self.change_fps)
        self.left_toolbar.camera_settings_requested.connect(self.open_hardware_settings_dialog)

        # Menu Bar -> Controller
        self.menu_bar.detect_cameras_requested.connect(self.detect_cameras)
        self.menu_bar.connect_selected_camera_requested.connect(self._connect_from_toolbar_selection)
        self.menu_bar.disconnect_camera_requested.connect(self.disconnect_camera)
        self.menu_bar.reconnect_camera_requested.connect(self.reconnect_camera)
        self.menu_bar.start_stream_requested.connect(self.start_streaming)
        self.menu_bar.stop_stream_requested.connect(self.stop_streaming)
        self.menu_bar.capture_snapshot_requested.connect(self.capture_snapshot)
        self.menu_bar.camera_settings_requested.connect(self.open_hardware_settings_dialog)

    # ------------------------------------------------------------------
    # Public Actions
    # ------------------------------------------------------------------

    def detect_cameras(self) -> None:
        """Scan USB microscope cameras asynchronously without blocking the UI."""
        _, backend_str, _, _, _ = self.left_toolbar.selected_camera_parameters()
        backend = self._parse_backend(backend_str)
        self.status_bar.showMessage(f"Scanning for USB cameras ({backend.value})...")
        self.camera_manager.enumerate_devices_async(preferred_backend=backend)

    def connect_camera(
        self,
        device_index: int,
        backend_str: str,
        width: int,
        height: int,
        fps: float,
    ) -> None:
        """Connect to the selected camera and immediately start live preview."""
        backend = self._parse_backend(backend_str)
        try:
            settings = self.camera_manager.connect_device(
                device_index=device_index,
                backend=backend,
                resolution=(width, height),
                fps=fps,
            )
            self.left_toolbar.set_displayed_resolution(settings.width, settings.height)
            self.camera_manager.start_streaming()
            self.status_bar.showMessage(
                f"Connected and streaming from Camera #{device_index} "
                f"({settings.width}×{settings.height} @ {settings.backend.value})."
            )
        except CameraConnectionError:
            # Error signal already emitted and handled by _on_camera_error
            pass

    def _connect_from_toolbar_selection(self) -> None:
        dev_idx, backend_str, w, h, fps = self.left_toolbar.selected_camera_parameters()
        self.connect_camera(dev_idx, backend_str, w, h, fps)

    def disconnect_camera(self) -> None:
        """Stop live streaming and release the camera device."""
        self.camera_manager.disconnect_device()
        self.status_bar.showMessage("USB camera disconnected.")

    def reconnect_camera(self) -> None:
        """Attempt to reconnect to the active camera device."""
        try:
            self.camera_manager.reconnect_device()
            self.status_bar.showMessage("Camera reconnected successfully.")
        except CameraConnectionError as exc:
            self._show_error_dialog("Camera Reconnection Failed", str(exc))

    def start_streaming(self) -> None:
        """Start real-time video streaming."""
        if not self.camera_manager.is_connected:
            self._connect_from_toolbar_selection()
            return
        try:
            self.camera_manager.start_streaming()
            self.status_bar.showMessage("Live video stream started.")
        except CameraConnectionError as exc:
            self._show_error_dialog("Live Stream Error", str(exc))

    def stop_streaming(self) -> None:
        """Pause real-time video streaming while keeping the camera connected."""
        self.camera_manager.stop_streaming()
        self.status_bar.showMessage("Live video stream paused.")

    def change_resolution(self, width: int, height: int) -> None:
        """Change active camera resolution."""
        if not self.camera_manager.is_connected:
            return
        try:
            actual_w, actual_h = self.camera_manager.set_resolution(width, height)
            self.left_toolbar.set_displayed_resolution(actual_w, actual_h)
            self.status_bar.showMessage(f"Camera resolution set to {actual_w} × {actual_h}.")
        except CameraConnectionError as exc:
            self._show_error_dialog("Resolution Change Failed", str(exc))

    def change_fps(self, fps: float) -> None:
        """Update target camera frame rate."""
        if not self.camera_manager.is_connected:
            return
        try:
            actual_fps = self.camera_manager.set_fps(fps)
            self.status_bar.showMessage(f"Target camera frame rate set to {actual_fps:.1f} FPS.")
        except CameraConnectionError:
            pass

    def capture_snapshot(self) -> None:
        """Capture a full-resolution frame into ImageManager and display it in the viewport."""
        try:
            frame, metadata = self.camera_manager.capture_snapshot()
        except CameraConnectionError as exc:
            self._show_error_dialog("Snapshot Capture Failed", str(exc))
            return

        # Stop live streaming so the user can inspect and measure the captured snapshot
        if self.camera_manager.is_streaming:
            self.camera_manager.stop_streaming()

        self.image_manager.set_source_image(frame, metadata)
        self.left_toolbar.sync_processing_controls(self.image_manager.processing_params)
        self.viewport.set_image(frame, fit=False)
        self.status_bar.update_resolution(metadata.width, metadata.height)
        self.status_bar.showMessage(
            f"Captured snapshot '{metadata.filename}' ({metadata.width}×{metadata.height} px). "
            "Live stream paused for inspection."
        )

    def open_hardware_settings_dialog(self) -> None:
        """Open the Hardware Camera Controls dialog."""
        dlg = CameraSettingsDialog(self.camera_manager, self.parent_window)
        dlg.exec()

    def shutdown(self) -> None:
        """Ensure camera worker threads and handles are released cleanly on application exit."""
        self.camera_manager.disconnect_device()

    # ------------------------------------------------------------------
    # Internal Slot Handlers
    # ------------------------------------------------------------------

    def _on_camera_state_changed(self, state: CameraState, detail: str) -> None:
        dev_name = (
            self.camera_manager.active_device.name
            if self.camera_manager.active_device is not None
            else detail
        )
        self.status_bar.update_camera_state(state, dev_name)
        self.left_toolbar.sync_camera_state(state)

    def _on_devices_updated(self, devices: list[CameraDeviceInfo]) -> None:
        self.left_toolbar.populate_camera_devices(devices)
        if devices:
            self.status_bar.showMessage(f"Detected {len(devices)} USB camera(s).")
        else:
            self.status_bar.showMessage(
                "No USB cameras automatically enumerated; you can still attempt connection on #0."
            )

    def _on_live_frame_ready(self, frame: npt.NDArray[np.uint8]) -> None:
        self.viewport.update_live_frame(frame)

    def _on_resolution_updated(self, width: int, height: int) -> None:
        self.status_bar.update_resolution(width, height)
        self.left_toolbar.set_displayed_resolution(width, height)

    def _on_camera_error(self, message: str) -> None:
        self.status_bar.showMessage(f"Camera Error: {message}")
        self._show_error_dialog("USB Microscope Camera Error", message)

    def _show_error_dialog(self, title: str, message: str) -> None:
        if self.parent_window is not None and self.parent_window.isVisible():
            QMessageBox.warning(self.parent_window, title, message)

    @staticmethod
    def _parse_backend(backend_str: str) -> CameraBackend:
        for b in CameraBackend:
            if b.value == backend_str:
                return b
        return CameraBackend.DIRECTSHOW
