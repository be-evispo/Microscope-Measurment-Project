"""Edge detection and threshold segmentation algorithms using OpenCV (Phase 6 — Section 11.1)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import cv2
import numpy as np
import numpy.typing as npt


class EdgeAlgorithm(str, Enum):
    """Supported edge detection and threshold segmentation methods."""

    CANNY = "canny"
    SOBEL = "sobel"
    LAPLACIAN = "laplacian"
    BINARY_THRESHOLD = "binary_threshold"
    OTSU_THRESHOLD = "otsu_threshold"
    ADAPTIVE_MEAN = "adaptive_mean"
    ADAPTIVE_GAUSSIAN = "adaptive_gaussian"


@dataclass(frozen=True)
class EdgeDetectionParams:
    """Configurable parameters for edge detection and segmentation."""

    algorithm: EdgeAlgorithm = EdgeAlgorithm.CANNY
    low_threshold: int = 80
    high_threshold: int = 180
    blur_ksize: int = 3
    aperture_size: int = 3
    invert_threshold: bool = False
    adaptive_block_size: int = 11
    adaptive_c: float = 2.0


@dataclass
class EdgeDetectionResult:
    """Output of an edge or segmentation pass."""

    edge_mask: npt.NDArray[np.uint8]
    edge_pixel_count: int
    edge_density_pct: float
    algorithm: EdgeAlgorithm
    params: EdgeDetectionParams


class EdgeDetector:
    """Provides parameterizable edge detection and threshold segmentation algorithms."""

    @staticmethod
    def to_grayscale(image: npt.NDArray[np.uint8]) -> npt.NDArray[np.uint8]:
        """Convert BGR/BGRA or single-channel image to 8-bit grayscale safely."""
        if image is None or image.size == 0:
            raise ValueError("Input image for edge detection is empty.")
        if image.ndim == 2:
            return image.copy()
        if image.ndim == 3 and image.shape[2] == 3:
            return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if image.ndim == 3 and image.shape[2] == 4:
            return cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
        raise ValueError(f"Unsupported image shape for grayscale conversion: {image.shape}")

    @staticmethod
    def _normalize_odd_kernel(size: int, minimum: int = 3, maximum: int = 31) -> int:
        k = max(minimum, min(maximum, int(size)))
        if k % 2 == 0:
            k += 1
        return min(maximum, k)

    @classmethod
    def detect(
        cls,
        image: npt.NDArray[np.uint8],
        params: EdgeDetectionParams | None = None,
    ) -> EdgeDetectionResult:
        """Execute the configured edge detection or thresholding algorithm."""
        cfg = params or EdgeDetectionParams()
        gray = cls.to_grayscale(image)

        if cfg.blur_ksize > 1:
            k_blur = cls._normalize_odd_kernel(cfg.blur_ksize, minimum=3, maximum=15)
            gray = cv2.GaussianBlur(gray, (k_blur, k_blur), 0)

        algo = cfg.algorithm
        low_t = max(0, min(255, int(cfg.low_threshold)))
        high_t = max(low_t + 1, min(255, int(cfg.high_threshold)))
        k_ap = cls._normalize_odd_kernel(cfg.aperture_size, minimum=3, maximum=7)

        if algo == EdgeAlgorithm.CANNY:
            mask = cv2.Canny(gray, threshold1=low_t, threshold2=high_t, apertureSize=k_ap)

        elif algo == EdgeAlgorithm.SOBEL:
            grad_x = cv2.Sobel(gray, cv2.CV_64F, 1, 0, ksize=k_ap)
            grad_y = cv2.Sobel(gray, cv2.CV_64F, 0, 1, ksize=k_ap)
            mag = cv2.magnitude(grad_x, grad_y)
            max_val = float(np.max(mag))
            if max_val > 1e-6:
                scaled = np.clip((mag / max_val) * 255.0, 0, 255).astype(np.uint8)
            else:
                scaled = np.zeros_like(gray, dtype=np.uint8)
            _, mask = cv2.threshold(scaled, low_t, 255, cv2.THRESH_BINARY)

        elif algo == EdgeAlgorithm.LAPLACIAN:
            lap = cv2.Laplacian(gray, cv2.CV_64F, ksize=k_ap)
            abs_lap = np.abs(lap)
            max_val = float(np.max(abs_lap))
            if max_val > 1e-6:
                scaled = np.clip((abs_lap / max_val) * 255.0, 0, 255).astype(np.uint8)
            else:
                scaled = np.zeros_like(gray, dtype=np.uint8)
            _, mask = cv2.threshold(scaled, low_t, 255, cv2.THRESH_BINARY)

        elif algo == EdgeAlgorithm.BINARY_THRESHOLD:
            thresh_type = cv2.THRESH_BINARY_INV if cfg.invert_threshold else cv2.THRESH_BINARY
            _, mask = cv2.threshold(gray, low_t, 255, thresh_type)

        elif algo == EdgeAlgorithm.OTSU_THRESHOLD:
            base_type = cv2.THRESH_BINARY_INV if cfg.invert_threshold else cv2.THRESH_BINARY
            _, mask = cv2.threshold(gray, 0, 255, base_type | cv2.THRESH_OTSU)

        elif algo in (EdgeAlgorithm.ADAPTIVE_MEAN, EdgeAlgorithm.ADAPTIVE_GAUSSIAN):
            block = cls._normalize_odd_kernel(cfg.adaptive_block_size, minimum=3, maximum=51)
            method = (
                cv2.ADAPTIVE_THRESH_MEAN_C
                if algo == EdgeAlgorithm.ADAPTIVE_MEAN
                else cv2.ADAPTIVE_THRESH_GAUSSIAN_C
            )
            thresh_type = cv2.THRESH_BINARY_INV if cfg.invert_threshold else cv2.THRESH_BINARY
            mask = cv2.adaptiveThreshold(
                gray,
                255,
                method,
                thresh_type,
                block,
                float(cfg.adaptive_c),
            )
        else:
            raise ValueError(f"Unsupported EdgeAlgorithm: {algo}")

        edge_px = int(np.count_nonzero(mask))
        total_px = max(1, mask.size)
        density = (edge_px / total_px) * 100.0
        return EdgeDetectionResult(
            edge_mask=mask,
            edge_pixel_count=edge_px,
            edge_density_pct=density,
            algorithm=algo,
            params=cfg,
        )

    @staticmethod
    def create_color_overlay(
        base_image: npt.NDArray[np.uint8],
        edge_mask: npt.NDArray[np.uint8],
        color_bgr: tuple[int, int, int] = (0, 255, 180),
        alpha: float = 0.75,
    ) -> npt.NDArray[np.uint8]:
        """Blend a binary edge/segmentation mask onto a copy of `base_image` without modifying input."""
        if base_image.ndim == 2:
            out = cv2.cvtColor(base_image, cv2.COLOR_GRAY2BGR)
        else:
            out = base_image.copy()

        if edge_mask.shape[:2] != out.shape[:2]:
            raise ValueError("Edge mask dimensions do not match base image dimensions.")

        weight = max(0.0, min(1.0, float(alpha)))
        active = edge_mask > 0
        if np.any(active):
            overlay_color = np.array(color_bgr, dtype=np.float32)
            out_float = out[active].astype(np.float32)
            blended = out_float * (1.0 - weight) + overlay_color * weight
            out[active] = np.clip(blended, 0, 255).astype(np.uint8)
        return out
