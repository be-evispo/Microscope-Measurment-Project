"""Exact 2D coordinate transformation between image space and viewport space.

All measurement geometry in MicroMeasure is stored in original image pixel
coordinates (floating-point). This module provides deterministic, invertible
transformations between image coordinates and viewport/screen coordinates under
arbitrary zoom and pan operations.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Point2D:
    """Immutable 2D floating-point coordinate."""

    x: float
    y: float

    def distance_to(self, other: Point2D) -> float:
        """Compute Euclidean distance to another 2D point."""
        return math.hypot(self.x - other.x, self.y - other.y)

    def to_tuple(self) -> tuple[float, float]:
        """Return (x, y) tuple."""
        return (self.x, self.y)


class CoordinateTransform:
    """Manages affine zoom and pan transformation between image and viewport coordinates.

    Transformation equations:
        viewport_x = image_x * zoom + pan_x
        viewport_y = image_y * zoom + pan_y

        image_x = (viewport_x - pan_x) / zoom
        image_y = (viewport_y - pan_y) / zoom
    """

    MIN_ZOOM: float = 0.05
    MAX_ZOOM: float = 64.0

    def __init__(
        self,
        zoom: float = 1.0,
        pan_x: float = 0.0,
        pan_y: float = 0.0,
    ) -> None:
        if zoom <= 0:
            raise ValueError("Zoom factor must be strictly positive.")
        self._zoom: float = self._clamp_zoom(zoom)
        self._pan_x: float = float(pan_x)
        self._pan_y: float = float(pan_y)

    @property
    def zoom(self) -> float:
        """Current zoom scale factor (viewport pixels per image pixel)."""
        return self._zoom

    @property
    def pan_x(self) -> float:
        """Horizontal translation offset in viewport pixels."""
        return self._pan_x

    @property
    def pan_y(self) -> float:
        """Vertical translation offset in viewport pixels."""
        return self._pan_y

    @classmethod
    def _clamp_zoom(cls, zoom: float) -> float:
        return max(cls.MIN_ZOOM, min(cls.MAX_ZOOM, float(zoom)))

    def set_transform(self, zoom: float, pan_x: float, pan_y: float) -> None:
        """Explicitly set zoom and pan parameters."""
        if zoom <= 0:
            raise ValueError("Zoom factor must be strictly positive.")
        self._zoom = self._clamp_zoom(zoom)
        self._pan_x = float(pan_x)
        self._pan_y = float(pan_y)

    def pan_by(self, delta_viewport_x: float, delta_viewport_y: float) -> None:
        """Translate the viewport pan by the given screen/viewport pixel deltas."""
        self._pan_x += float(delta_viewport_x)
        self._pan_y += float(delta_viewport_y)

    def zoom_at_viewport_point(
        self,
        factor: float,
        anchor_viewport_x: float,
        anchor_viewport_y: float,
    ) -> float:
        """Zoom by a multiplicative factor while keeping the anchor point stationary.

        Args:
            factor: Multiplicative zoom factor (e.g., 1.25 to zoom in, 0.8 to zoom out).
            anchor_viewport_x: X coordinate in viewport space to keep anchored.
            anchor_viewport_y: Y coordinate in viewport space to keep anchored.

        Returns:
            Updated zoom factor.
        """
        if factor <= 0:
            raise ValueError("Zoom multiplier must be strictly positive.")

        image_anchor = self.viewport_to_image(anchor_viewport_x, anchor_viewport_y)
        new_zoom = self._clamp_zoom(self._zoom * factor)
        self._zoom = new_zoom
        self._pan_x = anchor_viewport_x - image_anchor.x * new_zoom
        self._pan_y = anchor_viewport_y - image_anchor.y * new_zoom
        return self._zoom

    def fit_to_viewport(
        self,
        image_width: int,
        image_height: int,
        viewport_width: int,
        viewport_height: int,
        margin_px: float = 24.0,
    ) -> float:
        """Compute and apply zoom and pan to center and fit the image inside the viewport."""
        if image_width <= 0 or image_height <= 0:
            raise ValueError("Image dimensions must be positive.")
        if viewport_width <= 0 or viewport_height <= 0:
            raise ValueError("Viewport dimensions must be positive.")

        avail_w = max(1.0, float(viewport_width) - 2.0 * margin_px)
        avail_h = max(1.0, float(viewport_height) - 2.0 * margin_px)

        scale_x = avail_w / float(image_width)
        scale_y = avail_h / float(image_height)
        self._zoom = self._clamp_zoom(min(scale_x, scale_y))

        scaled_w = image_width * self._zoom
        scaled_h = image_height * self._zoom
        self._pan_x = (viewport_width - scaled_w) * 0.5
        self._pan_y = (viewport_height - scaled_h) * 0.5
        return self._zoom

    def set_actual_pixels(
        self,
        image_width: int,
        image_height: int,
        viewport_width: int,
        viewport_height: int,
    ) -> None:
        """Set 1:1 (100%) pixel zoom centered in the viewport."""
        self._zoom = 1.0
        self._pan_x = (viewport_width - image_width) * 0.5
        self._pan_y = (viewport_height - image_height) * 0.5

    def image_to_viewport(self, image_x: float, image_y: float) -> Point2D:
        """Convert original image coordinates (px) to viewport coordinates (px)."""
        vx = image_x * self._zoom + self._pan_x
        vy = image_y * self._zoom + self._pan_y
        return Point2D(vx, vy)

    def viewport_to_image(self, viewport_x: float, viewport_y: float) -> Point2D:
        """Convert viewport coordinates (px) to original image coordinates (px)."""
        ix = (viewport_x - self._pan_x) / self._zoom
        iy = (viewport_y - self._pan_y) / self._zoom
        return Point2D(ix, iy)

    def image_distance_to_viewport(self, image_distance: float) -> float:
        """Scale a scalar distance from image space to viewport space."""
        return image_distance * self._zoom

    def viewport_distance_to_image(self, viewport_distance: float) -> float:
        """Scale a scalar distance from viewport space to image space."""
        return viewport_distance / self._zoom

    def is_within_image(
        self,
        image_x: float,
        image_y: float,
        image_width: int,
        image_height: int,
    ) -> bool:
        """Check whether an image-space point lies inside [0, width) x [0, height)."""
        return 0.0 <= image_x <= float(image_width) and 0.0 <= image_y <= float(image_height)
