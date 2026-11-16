"""Camera device abstraction over OpenCV VideoCapture with thread-safe access."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Callable, Protocol

import cv2
import numpy as np
import numpy.typing as npt

from core.camera.camera_settings import (
    COMMON_MICROSCOPE_RESOLUTIONS,
    CameraBackend,
    CameraControlProperty,
    CameraSettings,
    ControlCapability,
)

logger = logging.getLogger(__name__)


class VideoCaptureProtocol(Protocol):
    """Protocol matching cv2.VideoCapture for hardware and test-verify compatibility."""

    def isOpened(self) -> bool: ...
    def read(self) -> tuple[bool, npt.NDArray[np.uint8] | None]: ...
    def release(self) -> None: ...
    def get(self, propId: int) -> float: ...
    def set(self, propId: int, value: float) -> bool: ...


CaptureFactory = Callable[[int, int], VideoCaptureProtocol]


def default_cv2_capture_factory(device_index: int, api_preference: int) -> VideoCaptureProtocol:
    """Create a standard OpenCV VideoCapture instance."""
    if api_preference == int(cv2.CAP_ANY):
        return cv2.VideoCapture(device_index)  # type: ignore[return-value]
    return cv2.VideoCapture(device_index, api_preference)  # type: ignore[return-value]


@dataclass
class CameraDeviceInfo:
    """Descriptor for a detected USB microscope camera."""

    device_index: int
    name: str
    backend: CameraBackend = CameraBackend.DIRECTSHOW
    default_resolution: tuple[int, int] = (1280, 720)
    supported_resolutions: list[tuple[int, int]] = field(
        default_factory=lambda: [(640, 480), (1280, 720), (1920, 1080)]
    )

    @property
    def identifier(self) -> str:
        """Stable identifier combining index, name, and backend."""
        return f"USB#{self.device_index}:{self.name} ({self.backend.value})"


class CameraConnectionError(RuntimeError):
    """Raised when a USB microscope camera cannot be opened or stops responding."""


class CameraDevice:
    """Thread-safe wrapper around a physical USB microscope camera."""

    def __init__(
        self,
        info: CameraDeviceInfo,
        capture_factory: CaptureFactory = default_cv2_capture_factory,
    ) -> None:
        self.info: CameraDeviceInfo = info
        self._capture_factory: CaptureFactory = capture_factory
        self._capture: VideoCaptureProtocol | None = None
        self._lock = threading.RLock()
        self.settings: CameraSettings = CameraSettings(
            width=info.default_resolution[0],
            height=info.default_resolution[1],
            fps=30.0,
            backend=info.backend,
        )

    @property
    def is_open(self) -> bool:
        """Return True if the underlying capture handle is open."""
        with self._lock:
            return self._capture is not None and bool(self._capture.isOpened())

    def connect(
        self,
        backend: CameraBackend | None = None,
        resolution: tuple[int, int] | None = None,
        fps: float | None = None,
    ) -> CameraSettings:
        """Open the camera device, apply requested resolution/FPS, and probe capabilities."""
        with self._lock:
            if self.is_open:
                self.disconnect()

            target_backend = backend or self.info.backend
            backends_to_try = [target_backend]
            if target_backend != CameraBackend.DIRECTSHOW:
                backends_to_try.append(CameraBackend.DIRECTSHOW)
            if target_backend != CameraBackend.MEDIA_FOUNDATION:
                backends_to_try.append(CameraBackend.MEDIA_FOUNDATION)
            if target_backend != CameraBackend.AUTO:
                backends_to_try.append(CameraBackend.AUTO)

            opened_cap: VideoCaptureProtocol | None = None
            used_backend: CameraBackend = target_backend

            for candidate_backend in backends_to_try:
                try:
                    cap = self._capture_factory(self.info.device_index, candidate_backend.to_cv2_api())
                    if cap is not None and cap.isOpened():
                        opened_cap = cap
                        used_backend = candidate_backend
                        break
                    if cap is not None:
                        cap.release()
                except Exception as exc:
                    logger.debug(
                        "Backend %s failed for camera index %d: %s",
                        candidate_backend.value,
                        self.info.device_index,
                        exc,
                    )

            if opened_cap is None:
                raise CameraConnectionError(
                    f"Unable to open camera '{self.info.name}' (index {self.info.device_index}). "
                    "Verify the USB microscope is connected, has valid drivers installed, "
                    "and is not locked by another application."
                )

            self._capture = opened_cap
            self.settings.backend = used_backend
            self.info.backend = used_backend

            req_w, req_h = resolution or (self.settings.width, self.settings.height)
            self.set_resolution(req_w, req_h)
            if fps is not None and fps > 0:
                self.set_fps(fps)
            else:
                actual_fps = float(self._capture.get(int(cv2.CAP_PROP_FPS)))
                self.settings.fps = actual_fps if actual_fps > 0 else 30.0

            self.probe_controls()
            logger.info(
                "Connected to %s at %dx%d @ %.1f FPS via %s",
                self.info.name,
                self.settings.width,
                self.settings.height,
                self.settings.fps,
                used_backend.value,
            )
            return self.settings

    def disconnect(self) -> None:
        """Release the hardware camera handle safely."""
        with self._lock:
            if self._capture is not None:
                try:
                    self._capture.release()
                except Exception as exc:
                    logger.warning("Exception while releasing camera %d: %s", self.info.device_index, exc)
                finally:
                    self._capture = None
            logger.info("Disconnected camera %s", self.info.name)

    def read_frame(self) -> npt.NDArray[np.uint8]:
        """Read a single BGR frame from the open camera.

        Raises:
            CameraConnectionError: If the camera is closed or returns an empty/corrupt frame.
        """
        with self._lock:
            if self._capture is None or not self._capture.isOpened():
                raise CameraConnectionError("Camera is not connected.")

            ok, frame = self._capture.read()
            if not ok or frame is None or frame.size == 0:
                raise CameraConnectionError(
                    f"Camera '{self.info.name}' failed to deliver a valid video frame."
                )

            h, w = frame.shape[:2]
            self.settings.width = int(w)
            self.settings.height = int(h)
            return frame

    def set_resolution(self, width: int, height: int) -> tuple[int, int]:
        """Request a specific frame resolution and update settings with actual negotiated size."""
        if width <= 0 or height <= 0:
            raise ValueError("Camera resolution width and height must be positive.")

        with self._lock:
            if self._capture is None or not self._capture.isOpened():
                self.settings.width = width
                self.settings.height = height
                return (width, height)

            self._capture.set(int(cv2.CAP_PROP_FRAME_WIDTH), float(width))
            self._capture.set(int(cv2.CAP_PROP_FRAME_HEIGHT), float(height))

            actual_w = int(self._capture.get(int(cv2.CAP_PROP_FRAME_WIDTH)))
            actual_h = int(self._capture.get(int(cv2.CAP_PROP_FRAME_HEIGHT)))
            if actual_w > 0 and actual_h > 0:
                self.settings.width = actual_w
                self.settings.height = actual_h
            else:
                self.settings.width = width
                self.settings.height = height
            return (self.settings.width, self.settings.height)

    def set_fps(self, fps: float) -> float:
        """Request target frame rate in frames per second."""
        if fps <= 0:
            raise ValueError("Frame rate must be positive.")
        with self._lock:
            if self._capture is not None and self._capture.isOpened():
                self._capture.set(int(cv2.CAP_PROP_FPS), float(fps))
                actual = float(self._capture.get(int(cv2.CAP_PROP_FPS)))
                self.settings.fps = actual if actual > 0 else float(fps)
            else:
                self.settings.fps = float(fps)
            return self.settings.fps

    def probe_controls(self) -> dict[CameraControlProperty, ControlCapability]:
        """Query the camera driver to discover which hardware controls are supported."""
        default_ranges: dict[CameraControlProperty, tuple[float, float, float]] = {
            CameraControlProperty.BRIGHTNESS: (-64.0, 255.0, 1.0),
            CameraControlProperty.CONTRAST: (0.0, 255.0, 1.0),
            CameraControlProperty.EXPOSURE: (-13.0, 0.0, 1.0),
            CameraControlProperty.GAIN: (0.0, 255.0, 1.0),
            CameraControlProperty.FOCUS: (0.0, 255.0, 1.0),
            CameraControlProperty.WHITE_BALANCE: (2800.0, 6500.0, 100.0),
            CameraControlProperty.SATURATION: (0.0, 255.0, 1.0),
            CameraControlProperty.SHARPNESS: (0.0, 255.0, 1.0),
        }

        with self._lock:
            capabilities: dict[CameraControlProperty, ControlCapability] = {}
            for prop in CameraControlProperty:
                min_v, max_v, step_v = default_ranges[prop]
                if self._capture is None or not self._capture.isOpened():
                    capabilities[prop] = ControlCapability(
                        property_type=prop,
                        supported=False,
                        current_value=0.0,
                        min_value=min_v,
                        max_value=max_v,
                        step=step_v,
                    )
                    continue

                try:
                    val = float(self._capture.get(prop.to_cv2_prop()))
                    # OpenCV backends typically return -1.0 when a property is unsupported,
                    # except Exposure which naturally takes negative log2 values [-13..-1].
                    if prop == CameraControlProperty.EXPOSURE:
                        supported = -20.0 <= val <= 10000.0 and val != 0.0
                    else:
                        supported = val >= 0.0
                    capabilities[prop] = ControlCapability(
                        property_type=prop,
                        supported=supported,
                        current_value=val if supported else 0.0,
                        min_value= min(min_v, val) if supported else min_v,
                        max_value=max(max_v, val) if supported else max_v,
                        step=step_v,
                    )
                except Exception:
                    capabilities[prop] = ControlCapability(
                        property_type=prop,
                        supported=False,
                        current_value=0.0,
                        min_value=min_v,
                        max_value=max_v,
                        step=step_v,
                    )

            self.settings.controls = capabilities
            return capabilities

    def set_control(self, prop: CameraControlProperty, value: float) -> bool:
        """Apply a hardware control setting if supported by the active camera."""
        with self._lock:
            if self._capture is None or not self._capture.isOpened():
                return False

            cap_info = self.settings.controls.get(prop)
            if cap_info is not None and not cap_info.supported:
                logger.debug("Control %s is not supported by %s", prop.value, self.info.name)
                return False

            try:
                if prop == CameraControlProperty.EXPOSURE:
                    # Attempt to set manual exposure mode first if driver supports it
                    self._capture.set(int(cv2.CAP_PROP_AUTO_EXPOSURE), 0.25)
                elif prop == CameraControlProperty.WHITE_BALANCE:
                    self._capture.set(int(cv2.CAP_PROP_AUTO_WB), 0.0)
                elif prop == CameraControlProperty.FOCUS:
                    self._capture.set(int(cv2.CAP_PROP_AUTOFOCUS), 0.0)

                ok = bool(self._capture.set(prop.to_cv2_prop(), float(value)))
                readback = float(self._capture.get(prop.to_cv2_prop()))
                if cap_info is not None:
                    cap_info.current_value = readback if ok else cap_info.current_value
                return ok
            except Exception as exc:
                logger.warning("Failed to set camera control %s=%s: %s", prop.value, value, exc)
                return False

    def get_control(self, prop: CameraControlProperty) -> float | None:
        """Read current value of a hardware control, or None if unsupported."""
        with self._lock:
            cap_info = self.settings.controls.get(prop)
            if cap_info is not None and not cap_info.supported:
                return None
            if self._capture is None or not self._capture.isOpened():
                return cap_info.current_value if cap_info else None
            try:
                val = float(self._capture.get(prop.to_cv2_prop()))
                if cap_info is not None:
                    cap_info.current_value = val
                return val
            except Exception:
                return None


__all__ = [
    "COMMON_MICROSCOPE_RESOLUTIONS",
    "CameraConnectionError",
    "CameraDevice",
    "CameraDeviceInfo",
    "CaptureFactory",
    "VideoCaptureProtocol",
    "default_cv2_capture_factory",
]
