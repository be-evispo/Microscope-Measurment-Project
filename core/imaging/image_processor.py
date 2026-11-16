"""Non-destructive image enhancement and filtering processor for MicroMeasure.

Provides stateless, deterministic OpenCV/NumPy algorithms for brightness,
contrast, grayscale conversion, and unsharp-mask / kernel sharpening.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
import numpy.typing as npt

ImageArray = npt.NDArray[np.uint8]


@dataclass
class ImageProcessingParameters:
    """Parameters defining the active non-destructive enhancement pipeline."""

    brightness: float = 0.0        # Range: [-100.0, +100.0]
    contrast: float = 1.0          # Multiplier: [0.2, 3.0], 1.0 = neutral
    grayscale: bool = False
    sharpen_strength: float = 0.0  # Range: [0.0, 2.0], 0.0 = disabled

    @property
    def is_identity(self) -> bool:
        """Return True if all parameters are at their neutral/unmodified values."""
        return (
            abs(self.brightness) < 1e-6
            and abs(self.contrast - 1.0) < 1e-6
            and not self.grayscale
            and self.sharpen_strength <= 1e-6
        )

    def reset(self) -> None:
        """Reset all enhancement parameters to neutral defaults."""
        self.brightness = 0.0
        self.contrast = 1.0
        self.grayscale = False
        self.sharpen_strength = 0.0


class ImageProcessor:
    """Stateless image processing operations operating on 8-bit BGR or Grayscale arrays."""

    @staticmethod
    def adjust_brightness_contrast(
        image: ImageArray,
        brightness: float = 0.0,
        contrast: float = 1.0,
    ) -> ImageArray:
        """Apply linear contrast and brightness adjustment: out = clip(alpha * img + beta, 0, 255).

        Args:
            image: Source uint8 image array.
            brightness: Additive intensity shift in [-255, 255].
            contrast: Multiplicative contrast factor (> 0, 1.0 = no change).
        """
        if contrast <= 0.0:
            raise ValueError("Contrast factor must be strictly positive.")
        if abs(brightness) < 1e-6 and abs(contrast - 1.0) < 1e-6:
            return image.copy()
        return cv2.convertScaleAbs(image, alpha=float(contrast), beta=float(brightness))

    @staticmethod
    def to_grayscale(image: ImageArray, keep_3_channels: bool = True) -> ImageArray:
        """Convert a BGR image to grayscale.

        Args:
            image: Source uint8 image array (2D or 3D BGR).
            keep_3_channels: If True, returns a 3-channel BGR array with R=G=B for
                uniform downstream overlay rendering.
        """
        if image.ndim == 2:
            if keep_3_channels:
                return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
            return image.copy()

        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if keep_3_channels:
            return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        return gray

    @staticmethod
    def sharpen(image: ImageArray, strength: float = 1.0) -> ImageArray:
        """Apply unsharp masking to enhance fine optical edges and microstructure detail.

        Args:
            image: Source uint8 image array.
            strength: Sharpening intensity in [0.0, 3.0]. 0.0 returns a copy of the input.
        """
        if strength < 0.0:
            raise ValueError("Sharpening strength must be non-negative.")
        if strength == 0.0:
            return image.copy()

        blurred = cv2.GaussianBlur(image, (0, 0), sigmaX=1.5)
        return cv2.addWeighted(image, 1.0 + float(strength), blurred, -float(strength), 0.0)

    @classmethod
    def apply_pipeline(
        cls,
        base_image: ImageArray,
        params: ImageProcessingParameters,
    ) -> ImageArray:
        """Apply the complete non-destructive enhancement pipeline to a base image."""
        result = base_image.copy()
        if params.grayscale:
            result = cls.to_grayscale(result, keep_3_channels=True)
        if abs(params.brightness) >= 1e-6 or abs(params.contrast - 1.0) >= 1e-6:
            result = cls.adjust_brightness_contrast(
                result,
                brightness=params.brightness,
                contrast=params.contrast,
            )
        if params.sharpen_strength > 1e-6:
            result = cls.sharpen(result, strength=params.sharpen_strength)
        return result
