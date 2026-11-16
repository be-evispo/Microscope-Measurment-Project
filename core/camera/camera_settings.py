"""Camera hardware settings, backend definitions, and capability descriptors."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

import cv2


class CameraBackend(StrEnum):
    """Supported OpenCV video capture backends on Windows."""

    AUTO = "AUTO"
    DIRECTSHOW = "DirectShow"
    MEDIA_FOUNDATION = "Media Foundation"

    def to_cv2_api(self) -> int:
        """Map backend enum to OpenCV CAP_* integer constant."""
        if self == CameraBackend.DIRECTSHOW:
            return int(cv2.CAP_DSHOW)
        if self == CameraBackend.MEDIA_FOUNDATION:
            return int(cv2.CAP_MSMF)
        return int(cv2.CAP_ANY)


class CameraControlProperty(StrEnum):
    """Hardware camera properties exposed via OpenCV VideoCapture."""

    BRIGHTNESS = "brightness"
    CONTRAST = "contrast"
    EXPOSURE = "exposure"
    GAIN = "gain"
    FOCUS = "focus"
    WHITE_BALANCE = "white_balance"
    SATURATION = "saturation"
    SHARPNESS = "sharpness"

    def to_cv2_prop(self) -> int:
        """Return corresponding cv2.CAP_PROP_* constant."""
        mapping: dict[CameraControlProperty, int] = {
            CameraControlProperty.BRIGHTNESS: int(cv2.CAP_PROP_BRIGHTNESS),
            CameraControlProperty.CONTRAST: int(cv2.CAP_PROP_CONTRAST),
            CameraControlProperty.EXPOSURE: int(cv2.CAP_PROP_EXPOSURE),
            CameraControlProperty.GAIN: int(cv2.CAP_PROP_GAIN),
            CameraControlProperty.FOCUS: int(cv2.CAP_PROP_FOCUS),
            CameraControlProperty.WHITE_BALANCE: int(cv2.CAP_PROP_WB_TEMPERATURE),
            CameraControlProperty.SATURATION: int(cv2.CAP_PROP_SATURATION),
            CameraControlProperty.SHARPNESS: int(cv2.CAP_PROP_SHARPNESS),
        }
        return mapping[self]


@dataclass
class ControlCapability:
    """Describes whether a hardware control is supported and its current value."""

    property_type: CameraControlProperty
    supported: bool
    current_value: float = 0.0
    min_value: float = -100.0
    max_value: float = 255.0
    step: float = 1.0


COMMON_MICROSCOPE_RESOLUTIONS: tuple[tuple[int, int], ...] = (
    (640, 480),
    (800, 600),
    (1024, 768),
    (1280, 720),
    (1280, 960),
    (1600, 1200),
    (1920, 1080),
    (2592, 1944),
    (3840, 2160),
)


@dataclass
class CameraSettings:
    """Configuration and hardware control parameters for a microscope camera."""

    width: int = 1280
    height: int = 720
    fps: float = 30.0
    backend: CameraBackend = CameraBackend.DIRECTSHOW
    controls: dict[CameraControlProperty, ControlCapability] = field(default_factory=dict)

    @property
    def resolution(self) -> tuple[int, int]:
        """Return (width, height) tuple."""
        return (self.width, self.height)
