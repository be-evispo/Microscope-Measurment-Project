"""Asynchronous Live Reference Detection Worker Thread (Section 13).

Processes the latest live microscope frame on a background QThread at a
configurable frequency (default ~5 Hz for a 30 FPS camera stream), dropping
stale frames and emitting MultiReferenceDetectionResult via Qt signals without
blocking the GUI or camera capture thread.
"""

from __future__ import annotations

import threading
import time

import numpy as np
import numpy.typing as npt
from PySide6.QtCore import QObject, QThread, Signal

from core.calibration.multi_reference_detector import (
    MultiReferenceDetectionResult,
    MultiReferenceDetector,
)


class LiveReferenceDetectionWorker(QThread):
    """Latest-frame asynchronous worker for live calibration reference detection."""

    detection_completed = Signal(object)

    def __init__(
        self,
        detector: MultiReferenceDetector | None = None,
        *,
        detection_hz: float = 5.0,
        known_pitch_um: float = 100.0,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.detector = detector or MultiReferenceDetector()
        self._lock = threading.Lock()
        self._latest_frame: npt.NDArray[np.uint8] | None = None
        self._frame_seq: int = 0
        self._processed_seq: int = 0
        self._running: bool = False
        self._detection_hz: float = max(0.5, min(30.0, float(detection_hz)))
        self._known_pitch_um: float = max(0.1, float(known_pitch_um))

    @property
    def detection_hz(self) -> float:
        return self._detection_hz

    def set_detection_hz(self, hz: float) -> None:
        with self._lock:
            self._detection_hz = max(0.5, min(30.0, float(hz)))

    @property
    def known_pitch_um(self) -> float:
        return self._known_pitch_um

    def set_known_pitch_um(self, pitch_um: float) -> None:
        with self._lock:
            self._known_pitch_um = max(0.1, float(pitch_um))

    def submit_frame(self, frame_bgr: npt.NDArray[np.uint8]) -> None:
        """Overwrite the single-slot buffer with the newest frame (drops stale frames)."""
        if frame_bgr is None or frame_bgr.size == 0:
            return
        with self._lock:
            self._latest_frame = frame_bgr
            self._frame_seq += 1

    def stop_worker(self) -> None:
        """Signal the worker loop to exit and wait for clean thread termination."""
        with self._lock:
            self._running = False
        if self.isRunning():
            self.wait(1500)

    def run(self) -> None:
        with self._lock:
            self._running = True

        while True:
            with self._lock:
                if not self._running:
                    break
                hz = self._detection_hz
                pitch_um = self._known_pitch_um
                if self._latest_frame is not None and self._frame_seq != self._processed_seq:
                    frame_copy = self._latest_frame.copy()
                    self._processed_seq = self._frame_seq
                else:
                    frame_copy = None

            t0 = time.perf_counter()
            if frame_copy is not None:
                try:
                    result: MultiReferenceDetectionResult = self.detector.detect_from_image(
                        frame_copy,
                        known_pitch_um=pitch_um,
                    )
                    self.detection_completed.emit(result)
                except Exception:
                    pass

            elapsed = time.perf_counter() - t0
            interval = 1.0 / max(0.5, hz)
            sleep_sec = max(0.01, interval - elapsed)
            time.sleep(sleep_sec)
