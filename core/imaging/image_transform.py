"""Geometric image transformations (crop, rotate, flip) for MicroMeasure."""

from __future__ import annotations

from enum import IntEnum

import cv2
import numpy as np
import numpy.typing as npt

ImageArray = npt.NDArray[np.uint8]


class RotationAngle(IntEnum):
    """Supported orthogonal rotation angles in degrees clockwise."""

    ROTATE_90_CW = 90
    ROTATE_180 = 180
    ROTATE_90_CCW = 270


class ImageTransform:
    """Stateless geometric transformations on uint8 image arrays."""

    @staticmethod
    def crop(
        image: ImageArray,
        x: int,
        y: int,
        width: int,
        height: int,
    ) -> ImageArray:
        """Extract a rectangular sub-region [y:y+height, x:x+width] clamped to image bounds.

        Raises:
            ValueError: If the requested crop region has non-positive area or lies outside the image.
        """
        if width <= 0 or height <= 0:
            raise ValueError("Crop width and height must be strictly positive.")

        img_h, img_w = image.shape[:2]
        x0 = max(0, min(img_w, int(x)))
        y0 = max(0, min(img_h, int(y)))
        x1 = max(0, min(img_w, int(x + width)))
        y1 = max(0, min(img_h, int(y + height)))

        if x1 <= x0 or y1 <= y0:
            raise ValueError(
                f"Invalid crop rectangle ({x}, {y}, {width}, {height}) for image size {img_w}x{img_h}."
            )
        return image[y0:y1, x0:x1].copy()

    @staticmethod
    def rotate(image: ImageArray, angle: RotationAngle | int) -> ImageArray:
        """Rotate image orthogonally by 90° CW, 180°, or 90° CCW (270° CW)."""
        deg = int(angle) % 360
        if deg == 0:
            return image.copy()
        if deg == 90:
            return cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
        if deg == 180:
            return cv2.rotate(image, cv2.ROTATE_180)
        if deg == 270:
            return cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)
        raise ValueError(f"Unsupported orthogonal rotation angle: {angle}. Use 90, 180, or 270.")

    @staticmethod
    def flip_horizontal(image: ImageArray) -> ImageArray:
        """Mirror image horizontally (left-to-right)."""
        return cv2.flip(image, 1)

    @staticmethod
    def flip_vertical(image: ImageArray) -> ImageArray:
        """Mirror image vertically (top-to-bottom)."""
        return cv2.flip(image, 0)
