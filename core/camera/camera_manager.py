"""Universal USB Camera Manager coordinating discovery, connection, streaming, and capture."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import cv2
import numpy as np
import numpy.typing as npt
from PySide6.QtCore import QObject, Signal

from app.constants import CameraState
from core.camera.camera_device import (
    COMMON_MICROSCOPE_RESOLUTIONS,
    CameraConnectionError,
    CameraDevice,
    CameraDeviceInfo,
    CaptureFactory,
    default_cv2_capture_factory,
)
from core.camera.camera_settings import (
    CameraBackend,
    CameraControlProperty,
    CameraSettings,
    ControlCapability,
)
from core.camera.camera_thread import CameraCaptureThread, CameraEnumerationThread
from core.imaging.image_metadata import ImageMetadata

logger = logging.getLogger(__name__)


class CameraManager(QObject):
    """Manages USB microscope camera enumeration, connection lifecycle, streaming, and capture."""

    state_changed = Signal(object, str)
    devices_updated = Signal(object)
    frame_ready = Signal(object)
    fps_updated = Signal(float)
    resolution_updated = Signal(int, int)
    error_occurred = Signal(str)

    def __init__(
        self,
        capture_factory: CaptureFactory = default_cv2_capture_factory,
        max_probe_indices: int = 5,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._capture_factory: CaptureFactory = capture_factory
        self._max_probe_indices: int = max_probe_indices
        self._state: CameraState = CameraState.DISCONNECTED
        self._discovered_devices: list[CameraDeviceInfo] = []
        self._active_device: CameraDevice | None = None
        self._capture_thread: CameraCaptureThread | None = None
        self._retired_threads: list[CameraCaptureThread] = []
        self._enum_thread: CameraEnumerationThread | None = None
        self._latest_frame: npt.NDArray[np.uint8] | None = None
        self._current_fps: float = 0.0

    @property
    def state(self) -> CameraState:
        """Current camera connection/streaming state."""
        return self._state

    @property
    def discovered_devices(self) -> list[CameraDeviceInfo]:
        """List of most recently detected USB camera descriptors."""
        return list(self._discovered_devices)

    @property
    def active_device(self) -> CameraDeviceInfo | None:
        """Descriptor of the currently connected camera, or None."""
        if self._active_device is None:
            return None
        return self._active_device.info

    @property
    def active_settings(self) -> CameraSettings | None:
        """Hardware settings of the currently connected camera, or None."""
        if self._active_device is None:
            return None
        return self._active_device.settings

    @property
    def is_connected(self) -> bool:
        """Return True if a camera device is currently connected (Connected or Streaming)."""
        return self._active_device is not None and self._active_device.is_open

    @property
    def is_streaming(self) -> bool:
        """Return True if live video streaming is active."""
        return (
            self._state == CameraState.STREAMING
            and self._capture_thread is not None
            and self._capture_thread.is_streaming
        )

    @property
    def current_fps(self) -> float:
        """Most recently measured streaming FPS."""
        return self._current_fps

    # ------------------------------------------------------------------
    # Camera Detection & Enumeration
    # ------------------------------------------------------------------

    def enumerate_devices(
        self,
        preferred_backend: CameraBackend = CameraBackend.DIRECTSHOW,
    ) -> list[CameraDeviceInfo]:
        """Synchronously probe USB camera indices and return discovered devices."""
        discovered: list[CameraDeviceInfo] = []
        consecutive_misses = 0

        # If a device is currently open, include it without disrupting its handle
        active_idx = self._active_device.info.device_index if self.is_connected and self._active_device else -1

        for idx in range(self._max_probe_indices):
            if idx == active_idx and self._active_device is not None:
                discovered.append(self._active_device.info)
                consecutive_misses = 0
                continue

            info = self._probe_single_index(idx, preferred_backend)
            if info is not None:
                discovered.append(info)
                consecutive_misses = 0
            else:
                consecutive_misses += 1
                if consecutive_misses >= 2 and idx >= 1:
                    break

        self._discovered_devices = discovered
        self.devices_updated.emit(list(discovered))
        logger.info("Camera enumeration complete: %d device(s) found.", len(discovered))
        return discovered

    def enumerate_devices_async(
        self,
        preferred_backend: CameraBackend = CameraBackend.DIRECTSHOW,
    ) -> None:
        """Run camera discovery on a background thread so the GUI never blocks."""
        if self._enum_thread is not None and self._enum_thread.isRunning():
            return

        self._enum_thread = CameraEnumerationThread(
            lambda: self.enumerate_devices(preferred_backend=preferred_backend),
            parent=self,
        )
        self._enum_thread.enumeration_failed.connect(self.error_occurred.emit)
        self._enum_thread.start()

    def _probe_single_index(
        self,
        index: int,
        preferred_backend: CameraBackend,
    ) -> CameraDeviceInfo | None:
        backends = [preferred_backend]
        for fallback in (CameraBackend.DIRECTSHOW, CameraBackend.MEDIA_FOUNDATION, CameraBackend.AUTO):
            if fallback not in backends:
                backends.append(fallback)

        for backend in backends:
            cap = None
            try:
                cap = self._capture_factory(index, backend.to_cv2_api())
                if cap is not None and cap.isOpened():
                    w = int(cap.get(int(cv2.CAP_PROP_FRAME_WIDTH)))
                    h = int(cap.get(int(cv2.CAP_PROP_FRAME_HEIGHT)))
                    default_res = (w, h) if (w > 0 and h > 0) else (1280, 720)
                    resolutions = list(COMMON_MICROSCOPE_RESOLUTIONS)
                    if default_res not in resolutions:
                        resolutions.insert(0, default_res)
                    cap.release()
                    return CameraDeviceInfo(
                        device_index=index,
                        name=f"USB Microscope Camera #{index}",
                        backend=backend,
                        default_resolution=default_res,
                        supported_resolutions=resolutions,
                    )
            except Exception as exc:
                logger.debug("Probe index %d (%s) error: %s", index, backend.value, exc)
            finally:
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass
        return None

    # ------------------------------------------------------------------
    # Connection, Streaming & Switching
    # ------------------------------------------------------------------

    def connect_device(
        self,
        device_index: int = 0,
        backend: CameraBackend = CameraBackend.DIRECTSHOW,
        resolution: tuple[int, int] | None = None,
        fps: float = 30.0,
    ) -> CameraSettings:
        """Connect to the specified camera index (disconnecting any previous camera first)."""
        if self.is_connected:
            self.disconnect_device()

        self._set_state(CameraState.CONNECTING, f"Connecting to Camera #{device_index}...")

        matching_info = next(
            (d for d in self._discovered_devices if d.device_index == device_index),
            None,
        )
        if matching_info is None:
            matching_info = CameraDeviceInfo(
                device_index=device_index,
                name=f"USB Microscope Camera #{device_index}",
                backend=backend,
                default_resolution=resolution or (1280, 720),
            )

        device = CameraDevice(matching_info, capture_factory=self._capture_factory)
        try:
            settings = device.connect(backend=backend, resolution=resolution, fps=fps)
        except CameraConnectionError as exc:
            self._set_state(CameraState.ERROR, str(exc))
            self.error_occurred.emit(str(exc))
            raise

        self._active_device = device
        self._latest_frame = None
        self._set_state(CameraState.CONNECTED, device.info.name)
        self.resolution_updated.emit(settings.width, settings.height)
        return settings

    def disconnect_device(self) -> None:
        """Stop streaming and disconnect the active camera."""
        self.stop_streaming()
        if self._active_device is not None:
            name = self._active_device.info.name
            self._active_device.disconnect()
            self._active_device = None
            self._latest_frame = None
            self._current_fps = 0.0
            self.fps_updated.emit(0.0)
            self._set_state(CameraState.DISCONNECTED, f"Disconnected from {name}")
        else:
            self._set_state(CameraState.DISCONNECTED, "")

    def reconnect_device(self) -> CameraSettings:
        """Reconnect to the currently selected camera device."""
        if self._active_device is None:
            raise CameraConnectionError("No camera device has been selected to reconnect.")
        info = self._active_device.info
        res = self._active_device.settings.resolution
        fps = self._active_device.settings.fps
        was_streaming = self.is_streaming
        self.disconnect_device()
        settings = self.connect_device(
            device_index=info.device_index,
            backend=info.backend,
            resolution=res,
            fps=fps,
        )
        if was_streaming:
            self.start_streaming()
        return settings

    def switch_camera(
        self,
        device_index: int,
        backend: CameraBackend = CameraBackend.DIRECTSHOW,
        resolution: tuple[int, int] | None = None,
    ) -> CameraSettings:
        """Switch seamlessly to a different USB camera index, preserving streaming state."""
        resume_stream = self.is_streaming
        self.disconnect_device()
        settings = self.connect_device(
            device_index=device_index,
            backend=backend,
            resolution=resolution,
        )
        if resume_stream:
            self.start_streaming()
        return settings

    def start_streaming(self) -> None:
        """Start real-time video streaming on the connected camera in a worker thread."""
        if self._active_device is None or not self._active_device.is_open:
            raise CameraConnectionError("Cannot start streaming: no camera is connected.")

        if self.is_streaming:
            return

        thread = CameraCaptureThread(self._active_device, parent=self)
        thread.frame_captured.connect(self._on_worker_frame)
        thread.fps_updated.connect(self._on_worker_fps)
        thread.resolution_changed.connect(self.resolution_updated.emit)
        thread.error_occurred.connect(self.error_occurred.emit)
        thread.device_disconnected.connect(self._on_worker_disconnected)

        self._capture_thread = thread
        self._set_state(CameraState.STREAMING, self._active_device.info.name)
        thread.start()

    def stop_streaming(self) -> None:
        """Stop the background video streaming worker thread cleanly."""
        if self._capture_thread is not None:
            thread = self._capture_thread
            self._capture_thread = None
            thread.stop()
            self._retired_threads.append(thread)

        self._current_fps = 0.0
        self.fps_updated.emit(0.0)
        if self._active_device is not None and self._active_device.is_open:
            self._set_state(CameraState.CONNECTED, self._active_device.info.name)

    # ------------------------------------------------------------------
    # Resolution, Controls, and Snapshot Capture
    # ------------------------------------------------------------------

    def set_resolution(self, width: int, height: int) -> tuple[int, int]:
        """Change active camera resolution safely using thread-synchronized device lock."""
        if self._active_device is None or not self._active_device.is_open:
            raise CameraConnectionError("No camera connected to configure resolution.")

        actual_w, actual_h = self._active_device.set_resolution(width, height)
        self.resolution_updated.emit(actual_w, actual_h)
        return (actual_w, actual_h)

    def set_fps(self, fps: float) -> float:
        """Configure target camera frame rate."""
        if self._active_device is None or not self._active_device.is_open:
            raise CameraConnectionError("No camera connected to configure frame rate.")
        return self._active_device.set_fps(fps)

    def get_capabilities(self) -> dict[CameraControlProperty, ControlCapability]:
        """Return hardware control capabilities of the active camera."""
        if self._active_device is None:
            return {}
        if not self._active_device.settings.controls:
            return self._active_device.probe_controls()
        return dict(self._active_device.settings.controls)

    def set_control(self, prop: CameraControlProperty, value: float) -> bool:
        """Adjust a hardware camera property if supported."""
        if self._active_device is None or not self._active_device.is_open:
            return False
        return self._active_device.set_control(prop, value)

    def get_control(self, prop: CameraControlProperty) -> float | None:
        """Query current value of a hardware camera property."""
        if self._active_device is None:
            return None
        return self._active_device.get_control(prop)

    def capture_snapshot(self) -> tuple[npt.NDArray[np.uint8], ImageMetadata]:
        """Capture an uncorrupted full-resolution snapshot frame and associated metadata."""
        if self._active_device is None or not self._active_device.is_open:
            raise CameraConnectionError("Cannot capture snapshot: no camera is connected.")

        if self._latest_frame is not None and self.is_streaming:
            frame = self._latest_frame.copy()
        else:
            frame = self._active_device.read_frame().copy()

        h, w = frame.shape[:2]
        ch = 1 if frame.ndim == 2 else int(frame.shape[2])
        now = datetime.now(timezone.utc)
        filename = f"snapshot_{now.strftime('%Y%m%d_%H%M%S')}.png"

        metadata = ImageMetadata(
            filename=filename,
            width=int(w),
            height=int(h),
            channels=ch,
            camera_identifier=self._active_device.info.identifier,
            capture_timestamp=now,
            extra_attributes={
                "backend": self._active_device.settings.backend.value,
                "fps": self._current_fps or self._active_device.settings.fps,
            },
        )
        logger.info("Captured snapshot %s (%dx%d)", filename, w, h)
        return frame, metadata

    # ------------------------------------------------------------------
    # Internal Callbacks
    # ------------------------------------------------------------------

    def _on_worker_frame(self, frame: npt.NDArray[np.uint8]) -> None:
        self._latest_frame = frame
        self.frame_ready.emit(frame)

    def _on_worker_fps(self, fps: float) -> None:
        self._current_fps = fps
        self.fps_updated.emit(fps)

    def _on_worker_disconnected(self, reason: str) -> None:
        if self._active_device is not None:
            self._active_device.disconnect()
            self._active_device = None
        self._latest_frame = None
        self._current_fps = 0.0
        self._set_state(CameraState.ERROR, reason)

    def _set_state(self, new_state: CameraState, detail: str = "") -> None:
        self._state = new_state
        self.state_changed.emit(new_state, detail)
