"""Background worker threads for non-blocking camera enumeration and video streaming."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Callable

from PySide6.QtCore import QThread, Signal

from core.camera.camera_device import CameraConnectionError, CameraDevice, CameraDeviceInfo

logger = logging.getLogger(__name__)


class CameraCaptureThread(QThread):
    """Worker thread for real-time video frame acquisition and FPS telemetry.

    Communicates exclusively via Qt signals so the main GUI thread is never blocked.
    """

    frame_captured = Signal(object)
    fps_updated = Signal(float)
    resolution_changed = Signal(int, int)
    error_occurred = Signal(str)
    device_disconnected = Signal(str)

    def __init__(
        self,
        device: CameraDevice,
        max_consecutive_failures: int = 8,
        parent: object | None = None,
    ) -> None:
        super().__init__(parent)  # type: ignore[arg-type]
        self._device: CameraDevice = device
        self._max_consecutive_failures: int = max(1, max_consecutive_failures)
        self._stop_event = threading.Event()
        self._active: bool = False
        self._last_emitted_resolution: tuple[int, int] = (0, 0)

    @property
    def is_streaming(self) -> bool:
        """Return True if the capture loop is currently active."""
        return self._active and not self._stop_event.is_set()

    def start(self, priority: QThread.Priority = QThread.Priority.InheritPriority) -> None:
        """Clear stop event, mark active, and launch the QThread."""
        self._stop_event.clear()
        self._active = True
        super().start(priority)

    def stop(self, timeout_ms: int = 2000) -> None:
        """Request thread termination and wait cleanly for completion."""
        self._stop_event.set()
        self._active = False
        if self.isRunning():
            self.wait(timeout_ms)

    def run(self) -> None:
        """Continuous frame acquisition loop with rolling FPS measurement."""
        frame_timestamps: deque[float] = deque(maxlen=30)
        last_fps_emit: float = time.perf_counter()
        consecutive_failures: int = 0

        logger.info("CameraCaptureThread started for %s", self._device.info.name)

        while not self._stop_event.is_set():
            if not self._device.is_open:
                msg = f"Camera '{self._device.info.name}' disconnected unexpectedly."
                logger.warning(msg)
                self.device_disconnected.emit(msg)
                break

            try:
                frame = self._device.read_frame()
                consecutive_failures = 0
            except CameraConnectionError as exc:
                consecutive_failures += 1
                if consecutive_failures >= self._max_consecutive_failures:
                    msg = (
                        f"Lost connection to camera '{self._device.info.name}' "
                        f"after {consecutive_failures} failed frame reads: {exc}"
                    )
                    logger.error(msg)
                    self.error_occurred.emit(msg)
                    self.device_disconnected.emit(msg)
                    break
                time.sleep(0.015)
                continue
            except Exception as exc:
                consecutive_failures += 1
                logger.exception("Unexpected error reading frame: %s", exc)
                if consecutive_failures >= self._max_consecutive_failures:
                    self.error_occurred.emit(str(exc))
                    self.device_disconnected.emit(str(exc))
                    break
                time.sleep(0.015)
                continue

            if self._stop_event.is_set():
                break

            now = time.perf_counter()
            frame_timestamps.append(now)

            h, w = frame.shape[:2]
            if (w, h) != self._last_emitted_resolution:
                self._last_emitted_resolution = (w, h)
                self.resolution_changed.emit(int(w), int(h))

            self.frame_captured.emit(frame)

            if now - last_fps_emit >= 0.25 and len(frame_timestamps) >= 2:
                elapsed = frame_timestamps[-1] - frame_timestamps[0]
                if elapsed > 0:
                    fps = (len(frame_timestamps) - 1) / elapsed
                    self.fps_updated.emit(fps)
                last_fps_emit = now

            time.sleep(0.005)

        self._active = False
        logger.info("CameraCaptureThread stopped for %s", self._device.info.name)


class CameraEnumerationThread(QThread):
    """Background worker that scans USB camera indices without blocking the GUI."""

    devices_discovered = Signal(object)
    enumeration_failed = Signal(str)

    def __init__(
        self,
        enumerator_fn: Callable[[], list[CameraDeviceInfo]],
        parent: object | None = None,
    ) -> None:
        super().__init__(parent)  # type: ignore[arg-type]
        self._enumerator_fn = enumerator_fn

    def run(self) -> None:
        """Execute device discovery function and emit discovered list."""
        try:
            devices = self._enumerator_fn()
            self.devices_discovered.emit(devices)
        except Exception as exc:
            logger.exception("Camera enumeration failed: %s", exc)
            self.enumeration_failed.emit(str(exc))
