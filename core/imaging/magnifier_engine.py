"""Real-time Image-Space Magnifier Engine for MicroMeasure.

Extracts bounded Regions of Interest (ROI) in original image coordinates,
applies non-destructive OpenCV enhancement filters (grayscale, brightness,
contrast, sharpening, edge enhancement) exclusively to the extracted ROI,
magnifies the region (2x, 3x, 5x, 8x, 10x, 15x), and computes exact crosshair
and selected-point coordinates in preview space without mutating the source image.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np
import numpy.typing as npt

from core.imaging.image_processor import ImageProcessor
from core.measurement.coordinate_transform import CoordinateTransform, Point2D

ImageArray = npt.NDArray[np.uint8]

SUPPORTED_MAGNIFICATIONS: tuple[int, ...] = (2, 3, 5, 8, 10, 15)
DEFAULT_MAGNIFICATION: int = 5
DEFAULT_ROI_SIZE: int = 40


@dataclass
class MagnifierFilterParams:
    """Non-destructive filter parameters applied exclusively to the magnifier ROI."""

    grayscale: bool = False
    contrast: float = 1.0          # Range: [0.2, 3.0], 1.0 = neutral
    brightness: float = 0.0        # Range: [-100.0, +100.0], 0.0 = neutral
    sharpen_strength: float = 0.0  # Range: [0.0, 2.0], 0.0 = disabled
    edge_enhancement: bool = False

    @property
    def is_identity(self) -> bool:
        """Return True if all magnifier filter settings are at neutral defaults."""
        return (
            not self.grayscale
            and abs(self.contrast - 1.0) < 1e-6
            and abs(self.brightness) < 1e-6
            and self.sharpen_strength <= 1e-6
            and not self.edge_enhancement
        )

    def reset(self) -> None:
        """Reset all magnifier filter parameters to neutral defaults."""
        self.grayscale = False
        self.contrast = 1.0
        self.brightness = 0.0
        self.sharpen_strength = 0.0
        self.edge_enhancement = False


@dataclass
class MagnifierConfig:
    """Configuration for ROI dimensions, magnification factor, and overlay rendering."""

    roi_width: int = DEFAULT_ROI_SIZE
    roi_height: int = DEFAULT_ROI_SIZE
    magnification: int = DEFAULT_MAGNIFICATION
    show_crosshair: bool = True
    use_nearest_neighbor: bool = True

    def __post_init__(self) -> None:
        if self.roi_width < 4 or self.roi_height < 4:
            raise ValueError("Magnifier ROI dimensions must be at least 4x4 pixels.")
        if self.magnification < 1:
            raise ValueError("Magnification factor must be at least 1x.")

    @property
    def output_dimensions(self) -> tuple[int, int]:
        """Return (output_width, output_height) in pixels after magnification."""
        return (
            int(self.roi_width * self.magnification),
            int(self.roi_height * self.magnification),
        )


@dataclass(frozen=True)
class MagnifierROIResult:
    """Immutable result produced by MagnifierEngine for a single cursor position."""

    cursor_image_point: Point2D
    clamped_image_point: Point2D
    roi_bounds: tuple[int, int, int, int]  # (x0, y0, width, height) in image space
    crosshair_roi_point: Point2D           # (rx, ry) relative to ROI top-left
    crosshair_preview_point: Point2D       # (px, py) in magnified preview coordinates
    magnification: int
    roi_image: ImageArray
    filtered_roi_image: ImageArray
    preview_image: ImageArray
    selected_points_preview: list[Point2D] = field(default_factory=list)


class MagnifierEngine:
    """Stateless & stateful engine for cursor-following ROI extraction and magnification."""

    def __init__(
        self,
        config: MagnifierConfig | None = None,
        filter_params: MagnifierFilterParams | None = None,
    ) -> None:
        self.config: MagnifierConfig = config or MagnifierConfig()
        self.filter_params: MagnifierFilterParams = filter_params or MagnifierFilterParams()

    def set_magnification(self, magnification: int) -> None:
        """Set the magnification zoom level (e.g., 2, 3, 5, 8, 10, 15)."""
        if magnification < 1:
            raise ValueError("Magnification must be a positive integer.")
        self.config.magnification = int(magnification)

    def set_roi_size(self, width: int, height: int) -> None:
        """Configure the image-space ROI dimensions (in pixels)."""
        if width < 4 or height < 4:
            raise ValueError("ROI width and height must be at least 4 pixels.")
        self.config.roi_width = int(width)
        self.config.roi_height = int(height)

    def reset_filters(self) -> None:
        """Reset magnifier-only enhancement filters to neutral defaults."""
        self.filter_params.reset()

    # ------------------------------------------------------------------
    # Coordinate Mapping Services
    # ------------------------------------------------------------------

    @staticmethod
    def viewport_to_image(
        transform: CoordinateTransform,
        viewport_x: float,
        viewport_y: float,
    ) -> Point2D:
        """Convert viewport cursor coordinates (px) to original image coordinates (px)."""
        return transform.viewport_to_image(viewport_x, viewport_y)

    @staticmethod
    def clamp_to_image(
        image_x: float,
        image_y: float,
        image_width: int,
        image_height: int,
    ) -> Point2D:
        """Clamp an image-space coordinate to valid image bounds [0, width-1] x [0, height-1]."""
        if image_width <= 0 or image_height <= 0:
            return Point2D(0.0, 0.0)
        cx = max(0.0, min(float(image_width - 1), float(image_x)))
        cy = max(0.0, min(float(image_height - 1), float(image_y)))
        return Point2D(cx, cy)

    @staticmethod
    def compute_roi_bounds(
        image_x: float,
        image_y: float,
        image_width: int,
        image_height: int,
        roi_width: int,
        roi_height: int,
    ) -> tuple[int, int, int, int]:
        """Compute bounded ROI (x0, y0, w, h) strictly within [0, image_width) x [0, image_height).

        Keeps the cursor centered when inside the interior of the image, and shifts
        the ROI window cleanly when the cursor approaches any image boundary so that
        no out-of-bounds pixels are ever accessed.
        """
        if image_width <= 0 or image_height <= 0:
            raise ValueError("Image dimensions must be strictly positive.")
        if roi_width <= 0 or roi_height <= 0:
            raise ValueError("ROI dimensions must be strictly positive.")

        actual_w = min(int(roi_width), int(image_width))
        actual_h = min(int(roi_height), int(image_height))

        half_w = actual_w * 0.5
        half_h = actual_h * 0.5

        ideal_x0 = int(round(image_x - half_w))
        ideal_y0 = int(round(image_y - half_h))

        x0 = max(0, min(image_width - actual_w, ideal_x0))
        y0 = max(0, min(image_height - actual_h, ideal_y0))
        return (x0, y0, actual_w, actual_h)

    @staticmethod
    def image_to_roi(
        image_x: float,
        image_y: float,
        roi_bounds: tuple[int, int, int, int],
    ) -> Point2D:
        """Convert original image coordinates (px) to ROI-local coordinates (px)."""
        x0, y0, w, h = roi_bounds
        rx = max(0.0, min(float(w), float(image_x) - float(x0)))
        ry = max(0.0, min(float(h), float(image_y) - float(y0)))
        return Point2D(rx, ry)

    @staticmethod
    def roi_to_preview(
        roi_x: float,
        roi_y: float,
        magnification: float,
    ) -> Point2D:
        """Convert ROI-local coordinates (px) to magnified preview coordinates (px)."""
        if magnification <= 0:
            raise ValueError("Magnification must be strictly positive.")
        return Point2D(float(roi_x) * float(magnification), float(roi_y) * float(magnification))

    # ------------------------------------------------------------------
    # Image Filtering & Magnification Pipeline
    # ------------------------------------------------------------------

    @staticmethod
    def enhance_edges(roi_bgr: ImageArray) -> ImageArray:
        """Apply non-destructive Sobel edge-enhancement visualization to a 3-channel BGR ROI."""
        gray = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY) if roi_bgr.ndim == 3 else roi_bgr
        grad_x = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        grad_y = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        mag = cv2.magnitude(grad_x, grad_y)
        mag_u8 = np.clip(mag, 0, 255).astype(np.uint8)
        edge_bgr = cv2.cvtColor(mag_u8, cv2.COLOR_GRAY2BGR)
        # Highlight edges in high-contrast cyan-tinted blend over the ROI
        edge_tinted = edge_bgr.copy()
        edge_tinted[:, :, 0] = mag_u8               # Blue channel
        edge_tinted[:, :, 1] = mag_u8               # Green channel
        edge_tinted[:, :, 2] = (mag_u8 // 3)        # Reduced Red for cyan contrast
        base = roi_bgr if roi_bgr.ndim == 3 else cv2.cvtColor(roi_bgr, cv2.COLOR_GRAY2BGR)
        return cv2.addWeighted(base, 0.65, edge_tinted, 0.75, 0.0)

    @classmethod
    def apply_filters(
        cls,
        roi_image: ImageArray,
        params: MagnifierFilterParams,
    ) -> ImageArray:
        """Apply non-destructive enhancement filters to an extracted ROI array."""
        if roi_image.ndim == 2:
            working = cv2.cvtColor(roi_image, cv2.COLOR_GRAY2BGR)
        else:
            working = roi_image.copy()

        if params.is_identity:
            return working

        if params.grayscale:
            working = ImageProcessor.to_grayscale(working, keep_3_channels=True)

        if abs(params.brightness) >= 1e-6 or abs(params.contrast - 1.0) >= 1e-6:
            working = ImageProcessor.adjust_brightness_contrast(
                working,
                brightness=params.brightness,
                contrast=params.contrast,
            )

        if params.sharpen_strength > 1e-6:
            working = ImageProcessor.sharpen(working, strength=params.sharpen_strength)

        if params.edge_enhancement:
            working = cls.enhance_edges(working)

        return working

    def extract_and_magnify(
        self,
        source_image: ImageArray,
        image_x: float,
        image_y: float,
        selected_points: list[Point2D] | None = None,
    ) -> MagnifierROIResult:
        """Extract ROI around (image_x, image_y), filter, magnify, and draw crosshair overlay.

        Operates strictly on the small ROI slice without copying or modifying the full
        source image.
        """
        if source_image is None or source_image.size == 0:
            raise ValueError("Source image cannot be empty.")

        img_h, img_w = source_image.shape[:2]
        raw_pt = Point2D(float(image_x), float(image_y))
        clamped_pt = self.clamp_to_image(image_x, image_y, img_w, img_h)

        roi_bounds = self.compute_roi_bounds(
            clamped_pt.x,
            clamped_pt.y,
            img_w,
            img_h,
            self.config.roi_width,
            self.config.roi_height,
        )
        x0, y0, rw, rh = roi_bounds

        # Extract only the small ROI slice (copying only rw x rh pixels, never the full frame)
        roi_slice = source_image[y0 : y0 + rh, x0 : x0 + rw].copy()
        if roi_slice.ndim == 2:
            roi_bgr = cv2.cvtColor(roi_slice, cv2.COLOR_GRAY2BGR)
        elif roi_slice.shape[2] == 4:
            roi_bgr = cv2.cvtColor(roi_slice, cv2.COLOR_BGRA2BGR)
        else:
            roi_bgr = roi_slice

        filtered_roi = self.apply_filters(roi_bgr, self.filter_params)

        mag = self.config.magnification
        target_w = self.config.roi_width * mag
        target_h = self.config.roi_height * mag
        interp = cv2.INTER_NEAREST if self.config.use_nearest_neighbor else cv2.INTER_LINEAR
        preview_bgr = cv2.resize(filtered_roi, (target_w, target_h), interpolation=interp)

        # Effective scale factors in case source image is smaller than configured ROI
        scale_x = float(target_w) / float(rw)
        scale_y = float(target_h) / float(rh)

        crosshair_roi = self.image_to_roi(clamped_pt.x, clamped_pt.y, roi_bounds)
        crosshair_preview = Point2D(crosshair_roi.x * scale_x, crosshair_roi.y * scale_y)

        mapped_selected: list[Point2D] = []
        if selected_points:
            for pt in selected_points:
                if x0 <= pt.x <= x0 + rw and y0 <= pt.y <= y0 + rh:
                    r_pt = self.image_to_roi(pt.x, pt.y, roi_bounds)
                    p_pt = Point2D(r_pt.x * scale_x, r_pt.y * scale_y)
                    mapped_selected.append(p_pt)
                    self._draw_selected_marker(preview_bgr, p_pt)

        if self.config.show_crosshair:
            self._draw_crosshair_overlay(preview_bgr, crosshair_preview)

        return MagnifierROIResult(
            cursor_image_point=raw_pt,
            clamped_image_point=clamped_pt,
            roi_bounds=roi_bounds,
            crosshair_roi_point=crosshair_roi,
            crosshair_preview_point=crosshair_preview,
            magnification=mag,
            roi_image=roi_bgr,
            filtered_roi_image=filtered_roi,
            preview_image=preview_bgr,
            selected_points_preview=mapped_selected,
        )

    @staticmethod
    def _draw_crosshair_overlay(preview_bgr: ImageArray, center: Point2D) -> None:
        """Render a precision target reticle at `center` on the magnified preview image."""
        h, w = preview_bgr.shape[:2]
        cx = max(0, min(w - 1, int(round(center.x))))
        cy = max(0, min(h - 1, int(round(center.y))))

        # Outer dark shadow lines for contrast on bright backgrounds
        cv2.line(preview_bgr, (0, cy), (w - 1, cy), (20, 24, 30), 2)
        cv2.line(preview_bgr, (cx, 0), (cx, h - 1), (20, 24, 30), 2)

        # Crisp cyan/green metrology crosshair lines with a 4 px center gap
        gap = 4
        color_bgr = (255, 229, 0)  # High-visibility cyan (#00E5FF in BGR)
        if cx - gap > 0:
            cv2.line(preview_bgr, (0, cy), (cx - gap, cy), color_bgr, 1)
        if cx + gap < w - 1:
            cv2.line(preview_bgr, (cx + gap, cy), (w - 1, cy), color_bgr, 1)
        if cy - gap > 0:
            cv2.line(preview_bgr, (cx, 0), (cx, cy - gap), color_bgr, 1)
        if cy + gap < h - 1:
            cv2.line(preview_bgr, (cx, cy + gap), (cx, h - 1), color_bgr, 1)

        # Target ring around the exact center pixel
        cv2.circle(preview_bgr, (cx, cy), 8, color_bgr, 1, cv2.LINE_AA)

    @staticmethod
    def _draw_selected_marker(preview_bgr: ImageArray, pt: Point2D) -> None:
        """Render a high-contrast marker for selected/draft points visible inside the ROI."""
        h, w = preview_bgr.shape[:2]
        px = max(0, min(w - 1, int(round(pt.x))))
        py = max(0, min(h - 1, int(round(pt.y))))
        color_bgr = (160, 214, 6)  # Emerald green (#06D6A0 in BGR)
        cv2.circle(preview_bgr, (px, py), 5, (20, 24, 30), 2, cv2.LINE_AA)
        cv2.circle(preview_bgr, (px, py), 5, color_bgr, 1, cv2.LINE_AA)
        cv2.line(preview_bgr, (px - 7, py), (px + 7, py), color_bgr, 1)
        cv2.line(preview_bgr, (px, py - 7), (px, py + 7), color_bgr, 1)
