"""Contour extraction, thresholding, and geometric filtering using OpenCV (Phase 6 — Section 11.4)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math

import cv2
import numpy as np
import numpy.typing as npt

from core.detection.edge_detection import EdgeDetector
from core.measurement.coordinate_transform import Point2D


class ContourSegmentationMode(str, Enum):
    """Supported foreground segmentation methods prior to contour extraction."""

    BINARY_THRESHOLD = "binary_threshold"
    OTSU_THRESHOLD = "otsu_threshold"
    ADAPTIVE_MEAN = "adaptive_mean"
    ADAPTIVE_GAUSSIAN = "adaptive_gaussian"
    CANNY_EDGES = "canny_edges"


@dataclass(frozen=True)
class ContourDetectionParams:
    """Configurable parameters for contour extraction and geometric filtering."""

    segmentation_mode: ContourSegmentationMode = ContourSegmentationMode.BINARY_THRESHOLD
    threshold_value: int = 120
    invert_threshold: bool = True
    adaptive_block_size: int = 15
    adaptive_c: float = 3.0
    blur_ksize: int = 3
    min_area: float = 50.0
    max_area: float = 1_000_000.0
    min_perimeter: float = 10.0
    approx_epsilon_ratio: float = 0.012
    external_only: bool = True
    ignore_border_touching: bool = True
    max_candidates: int = 50


@dataclass
class DetectedContour:
    """Represents a detected contour candidate with area, perimeter, and bounding rectangle."""

    candidate_id: str
    points: list[Point2D]
    raw_points: list[Point2D]
    area_px: float
    perimeter_px: float
    bounding_rect: tuple[int, int, int, int]
    centroid: Point2D
    circularity: float
    selected: bool = True

    @property
    def bbox_width(self) -> int:
        return self.bounding_rect[2]

    @property
    def bbox_height(self) -> int:
        return self.bounding_rect[3]

    def to_polygon_points(self) -> list[Point2D]:
        """Return polygon vertices suitable for `MeasurementToolType.POLYGON`."""
        return list(self.points) if len(self.points) >= 3 else list(self.raw_points)

    def to_rectangle_points(self) -> list[Point2D]:
        """Return `[top_left, bottom_right]` of bounding box for `MeasurementToolType.RECTANGLE`."""
        x, y, w, h = self.bounding_rect
        return [Point2D(float(x), float(y)), Point2D(float(x + w), float(y + h))]


class ContourDetector:
    """Extracts contours via binary/adaptive thresholding and computes area, perimeter, and bounding boxes."""

    @classmethod
    def segment_binary_mask(
        cls,
        image: npt.NDArray[np.uint8],
        params: ContourDetectionParams | None = None,
    ) -> npt.NDArray[np.uint8]:
        """Generate a 8-bit binary foreground mask according to `params`."""
        cfg = params or ContourDetectionParams()
        gray = EdgeDetector.to_grayscale(image)

        if cfg.blur_ksize > 1:
            k = EdgeDetector._normalize_odd_kernel(cfg.blur_ksize, minimum=3, maximum=15)
            gray = cv2.GaussianBlur(gray, (k, k), 0)

        mode = cfg.segmentation_mode
        thresh_val = max(0, min(255, int(cfg.threshold_value)))
        thresh_type = cv2.THRESH_BINARY_INV if cfg.invert_threshold else cv2.THRESH_BINARY

        if mode == ContourSegmentationMode.BINARY_THRESHOLD:
            _, mask = cv2.threshold(gray, thresh_val, 255, thresh_type)
        elif mode == ContourSegmentationMode.OTSU_THRESHOLD:
            _, mask = cv2.threshold(gray, 0, 255, thresh_type | cv2.THRESH_OTSU)
        elif mode in (ContourSegmentationMode.ADAPTIVE_MEAN, ContourSegmentationMode.ADAPTIVE_GAUSSIAN):
            block = EdgeDetector._normalize_odd_kernel(cfg.adaptive_block_size, minimum=3, maximum=51)
            adaptive_method = (
                cv2.ADAPTIVE_THRESH_MEAN_C
                if mode == ContourSegmentationMode.ADAPTIVE_MEAN
                else cv2.ADAPTIVE_THRESH_GAUSSIAN_C
            )
            mask = cv2.adaptiveThreshold(
                gray,
                255,
                adaptive_method,
                thresh_type,
                block,
                float(cfg.adaptive_c),
            )
        elif mode == ContourSegmentationMode.CANNY_EDGES:
            low_t = max(10, thresh_val // 2)
            high_t = max(low_t + 10, min(255, thresh_val))
            edges = cv2.Canny(gray, low_t, high_t)
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
            mask = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
        else:
            raise ValueError(f"Unsupported ContourSegmentationMode: {mode}")

        return mask

    @classmethod
    def detect(
        cls,
        image: npt.NDArray[np.uint8],
        params: ContourDetectionParams | None = None,
    ) -> list[DetectedContour]:
        """Extract and filter contours from `image`, returning confirmable `DetectedContour` items."""
        cfg = params or ContourDetectionParams()
        mask = cls.segment_binary_mask(image, cfg)
        img_h, img_w = mask.shape[:2]

        retr_mode = cv2.RETR_EXTERNAL if cfg.external_only else cv2.RETR_LIST
        contours, _ = cv2.findContours(mask, retr_mode, cv2.CHAIN_APPROX_NONE)
        if not contours:
            return []

        candidates: list[DetectedContour] = []
        for cnt in contours:
            if len(cnt) < 3:
                continue

            area = float(cv2.contourArea(cnt))
            if not (cfg.min_area <= area <= cfg.max_area):
                continue

            perim = float(cv2.arcLength(cnt, True))
            if perim < cfg.min_perimeter:
                continue

            x, y, w, h = cv2.boundingRect(cnt)
            if cfg.ignore_border_touching and (
                x <= 1 or y <= 1 or (x + w) >= (img_w - 1) or (y + h) >= (img_h - 1)
            ):
                # Skip whole-frame border artifacts unless the contour is well inside
                if w >= img_w - 4 and h >= img_h - 4:
                    continue

            eps = max(0.5, float(cfg.approx_epsilon_ratio) * perim)
            approx = cv2.approxPolyDP(cnt, eps, True)
            poly_pts = [Point2D(float(pt[0][0]), float(pt[0][1])) for pt in approx]
            raw_pts = [Point2D(float(pt[0][0]), float(pt[0][1])) for pt in cnt]
            if len(poly_pts) < 3:
                poly_pts = raw_pts[:: max(1, len(raw_pts) // 16)]
            if len(poly_pts) < 3:
                continue

            moments = cv2.moments(cnt)
            if abs(moments["m00"]) > 1e-6:
                cx = float(moments["m10"] / moments["m00"])
                cy = float(moments["m01"] / moments["m00"])
            else:
                cx = float(x) + float(w) * 0.5
                cy = float(y) + float(h) * 0.5

            circ = (4.0 * math.pi * area) / (perim * perim) if perim > 1e-6 else 0.0
            candidates.append(
                DetectedContour(
                    candidate_id="",
                    points=poly_pts,
                    raw_points=raw_pts,
                    area_px=area,
                    perimeter_px=perim,
                    bounding_rect=(int(x), int(y), int(w), int(h)),
                    centroid=Point2D(cx, cy),
                    circularity=min(1.0, max(0.0, circ)),
                    selected=True,
                )
            )

        # Sort largest area first and assign sequential IDs
        candidates.sort(key=lambda c: c.area_px, reverse=True)
        limit = max(1, int(cfg.max_candidates))
        trimmed = candidates[:limit]
        for idx, item in enumerate(trimmed, start=1):
            item.candidate_id = f"CNT-{idx:02d}"
        return trimmed
