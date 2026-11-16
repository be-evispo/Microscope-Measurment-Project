"""Comprehensive unit and integration tests for Phase 2 — Camera Integration."""

from __future__ import annotations

import cv2
import numpy as np
import numpy.typing as npt
import pytest
from PySide6.QtWidgets import QApplication

from app.constants import CameraState
from core.camera.camera_device import (
    CameraConnectionError,
    CameraDevice,
    CameraDeviceInfo,
)
from core.camera.camera_manager import CameraManager
from core.camera.camera_settings import CameraBackend, CameraControlProperty
from core.imaging.image_manager import ImageManager
from core.imaging.image_metadata import ImageMetadata


class FakeHardwareVideoCapture:
    """Deterministic OpenCV VideoCapture test double simulating USB microscope hardware."""

    def __init__(
        self,
        index: int,
        api: int = int(cv2.CAP_DSHOW),
        width: int = 1280,
        height: int = 720,
        fps: float = 30.0,
        supported_props: dict[int, float] | None = None,
        fail_open: bool = False,
        fail_reads_after: int | None = None,
    ) -> None:
        self.index = index
        self.api = api
        self._opened = not fail_open
        self._width = float(width)
        self._height = float(height)
        self._fps = float(fps)
        self._read_count = 0
        self._fail_reads_after = fail_reads_after

        # Default: Brightness, Contrast, Exposure supported; Focus, WB, Sharpness unsupported (-1.0)
        self._props: dict[int, float] = {
            int(cv2.CAP_PROP_BRIGHTNESS): 120.0,
            int(cv2.CAP_PROP_CONTRAST): 64.0,
            int(cv2.CAP_PROP_EXPOSURE): -5.0,
            int(cv2.CAP_PROP_GAIN): 16.0,
            int(cv2.CAP_PROP_FOCUS): -1.0,
            int(cv2.CAP_PROP_WB_TEMPERATURE): -1.0,
            int(cv2.CAP_PROP_SATURATION): 100.0,
            int(cv2.CAP_PROP_SHARPNESS): -1.0,
        }
        if supported_props is not None:
            self._props.update(supported_props)

    def isOpened(self) -> bool:
        return self._opened

    def release(self) -> None:
        self._opened = False

    def read(self) -> tuple[bool, npt.NDArray[np.uint8] | None]:
        if not self._opened:
            return (False, None)
        self._read_count += 1
        if self._fail_reads_after is not None and self._read_count > self._fail_reads_after:
            return (False, None)
        h, w = int(self._height), int(self._width)
        frame = np.full((h, w, 3), (self.index * 40 + self._read_count) % 255, dtype=np.uint8)
        return (True, frame)

    def get(self, propId: int) -> float:
        if propId == int(cv2.CAP_PROP_FRAME_WIDTH):
            return self._width
        if propId == int(cv2.CAP_PROP_FRAME_HEIGHT):
            return self._height
        if propId == int(cv2.CAP_PROP_FPS):
            return self._fps
        return self._props.get(propId, -1.0)

    def set(self, propId: int, value: float) -> bool:
        if propId == int(cv2.CAP_PROP_FRAME_WIDTH):
            self._width = float(value)
            return True
        if propId == int(cv2.CAP_PROP_FRAME_HEIGHT):
            self._height = float(value)
            return True
        if propId == int(cv2.CAP_PROP_FPS):
            self._fps = float(value)
            return True
        if propId in self._props and self._props[propId] != -1.0:
            self._props[propId] = float(value)
            return True
        return False


def make_two_camera_factory():
    """Factory exposing Camera #0 (1280x720) and Camera #1 (1920x1080)."""

    def _factory(index: int, api: int) -> FakeHardwareVideoCapture:
        if index == 0:
            return FakeHardwareVideoCapture(index=0, api=api, width=1280, height=720)
        if index == 1:
            return FakeHardwareVideoCapture(index=1, api=api, width=1920, height=1080)
        return FakeHardwareVideoCapture(index=index, api=api, fail_open=True)

    return _factory


def test_camera_manager_initial_state() -> None:
    mgr = CameraManager(capture_factory=make_two_camera_factory())
    assert mgr.state == CameraState.DISCONNECTED
    assert mgr.active_device is None
    assert not mgr.is_connected
    assert not mgr.is_streaming


def test_camera_enumeration_discovers_multiple_cameras() -> None:
    mgr = CameraManager(capture_factory=make_two_camera_factory(), max_probe_indices=4)
    devices = mgr.enumerate_devices(preferred_backend=CameraBackend.DIRECTSHOW)
    assert len(devices) == 2
    assert devices[0].device_index == 0
    assert devices[0].default_resolution == (1280, 720)
    assert devices[1].device_index == 1
    assert devices[1].default_resolution == (1920, 1080)


def test_connect_disconnect_reconnect_and_switch_camera() -> None:
    mgr = CameraManager(capture_factory=make_two_camera_factory())
    mgr.enumerate_devices()

    settings0 = mgr.connect_device(device_index=0, resolution=(1280, 720), fps=30.0)
    assert mgr.is_connected
    assert mgr.state == CameraState.CONNECTED
    assert settings0.resolution == (1280, 720)

    # Reconnect preserves resolution and device
    reconnected = mgr.reconnect_device()
    assert mgr.is_connected
    assert reconnected.resolution == (1280, 720)

    # Switch to Camera #1
    settings1 = mgr.switch_camera(device_index=1, resolution=(1920, 1080))
    assert mgr.is_connected
    assert mgr.active_device is not None
    assert mgr.active_device.device_index == 1
    assert settings1.resolution == (1920, 1080)

    # Disconnect
    mgr.disconnect_device()
    assert not mgr.is_connected
    assert mgr.state == CameraState.DISCONNECTED


def test_connection_failure_raises_meaningful_error() -> None:
    mgr = CameraManager(capture_factory=make_two_camera_factory())
    with pytest.raises(CameraConnectionError, match="Unable to open camera"):
        mgr.connect_device(device_index=3)
    assert mgr.state == CameraState.ERROR


def test_supported_and_unsupported_camera_controls_handled_safely() -> None:
    mgr = CameraManager(capture_factory=make_two_camera_factory())
    mgr.connect_device(device_index=0)

    caps = mgr.get_capabilities()
    assert caps[CameraControlProperty.BRIGHTNESS].supported is True
    assert caps[CameraControlProperty.EXPOSURE].supported is True
    assert caps[CameraControlProperty.FOCUS].supported is False
    assert caps[CameraControlProperty.WHITE_BALANCE].supported is False
    assert caps[CameraControlProperty.SHARPNESS].supported is False

    # Supported control updates cleanly
    assert mgr.set_control(CameraControlProperty.BRIGHTNESS, 180.0) is True
    assert mgr.get_control(CameraControlProperty.BRIGHTNESS) == 180.0

    # Unsupported control returns False/None gracefully without raising
    assert mgr.set_control(CameraControlProperty.FOCUS, 50.0) is False
    assert mgr.get_control(CameraControlProperty.FOCUS) is None

    mgr.disconnect_device()


def test_threaded_live_streaming_and_snapshot_capture() -> None:
    _ = QApplication.instance() or QApplication([])
    mgr = CameraManager(capture_factory=make_two_camera_factory())
    mgr.connect_device(device_index=0, resolution=(800, 600))

    received_frames: list[npt.NDArray[np.uint8]] = []
    mgr.frame_ready.connect(received_frames.append)

    mgr.start_streaming()
    assert mgr.is_streaming
    assert mgr.state == CameraState.STREAMING

    # Wait briefly for worker thread to produce frames and process Qt events
    import time

    deadline = time.perf_counter() + 1.0
    while len(received_frames) < 3 and time.perf_counter() < deadline:
        QApplication.processEvents()
        time.sleep(0.02)

    assert len(received_frames) >= 1
    assert received_frames[0].shape == (600, 800, 3)

    # Capture snapshot while streaming
    snap_frame, snap_meta = mgr.capture_snapshot()
    assert snap_frame.shape == (600, 800, 3)
    assert snap_meta.width == 800
    assert snap_meta.height == 600
    assert "USB#0" in snap_meta.camera_identifier

    # Change resolution while streaming
    new_w, new_h = mgr.set_resolution(1600, 1200)
    assert (new_w, new_h) == (1600, 1200)
    assert mgr.is_streaming

    mgr.stop_streaming()
    assert not mgr.is_streaming
    assert mgr.state == CameraState.CONNECTED
    mgr.disconnect_device()


def test_unexpected_camera_disconnection_detected_in_worker_thread() -> None:
    _ = QApplication.instance() or QApplication([])

    def _flaky_factory(index: int, api: int) -> FakeHardwareVideoCapture:
        return FakeHardwareVideoCapture(index=index, api=api, fail_reads_after=2)

    info = CameraDeviceInfo(device_index=0, name="Flaky Microscope")
    dev = CameraDevice(info, capture_factory=_flaky_factory)
    dev.connect()

    from core.camera.camera_thread import CameraCaptureThread

    disconnected_reasons: list[str] = []
    thread = CameraCaptureThread(dev, max_consecutive_failures=3)
    thread.device_disconnected.connect(disconnected_reasons.append)
    thread.start()
    thread.wait(2000)
    thread.stop()
    QApplication.processEvents()

    assert len(disconnected_reasons) == 1
    assert "Lost connection" in disconnected_reasons[0]
    dev.disconnect()


def test_image_manager_preserves_original_image() -> None:
    img_mgr = ImageManager()
    source = np.full((100, 120, 3), 128, dtype=np.uint8)
    meta = ImageMetadata(filename="sample.png", width=120, height=100)
    img_mgr.set_source_image(source, meta)

    assert img_mgr.has_image
    assert img_mgr.metadata is not None
    assert img_mgr.metadata.resolution_str == "120 × 100"

    active = img_mgr.active_image
    assert active is not None
    active[:] = 255
    orig = img_mgr.original_image
    assert orig is not None
    assert int(orig[0, 0, 0]) == 128

    img_mgr.reset_to_original()
    assert int(img_mgr.active_image[0, 0, 0]) == 128  # type: ignore[index]


def test_camera_controller_and_settings_dialog_ui_integration() -> None:
    from app.application import MicroMeasureApplication
    from ui.dialogs.camera_settings_dialog import CameraSettingsDialog

    app = MicroMeasureApplication(["micromeasure"])
    win = app.main_window
    win.camera_manager._capture_factory = make_two_camera_factory()

    # Enumerate devices and populate LeftToolbar combo
    devices = win.camera_manager.enumerate_devices()
    assert len(devices) == 2

    # Connect via controller
    win.camera_controller.connect_camera(0, "DirectShow", 1280, 720, 30.0)
    assert win.camera_manager.is_connected

    # Verify Hardware Camera Settings Dialog builds sliders for supported controls and labels for unsupported
    dlg = CameraSettingsDialog(win.camera_manager, win)
    assert CameraControlProperty.BRIGHTNESS in dlg._sliders
    assert CameraControlProperty.FOCUS not in dlg._sliders

    # Capture snapshot via controller and verify ImageManager receives it
    win.camera_controller.capture_snapshot()
    assert win.image_manager.has_image
    assert win.image_manager.metadata is not None
    assert (win.image_manager.metadata.width, win.image_manager.metadata.height) == (1280, 720)

    win.camera_controller.disconnect_camera()
    assert not win.camera_manager.is_connected
