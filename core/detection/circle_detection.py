"""Hough Circle Transform detection module using OpenCV (Phase 6 — Section 11.2)."""

from __future__ import annotations

from dataclasses import dataclass
import math

import cv2
import numpy as np
import numpy.typing as npt

from core.detection.edge_detection import EdgeDetector
from core.measurement.coordinate_transform import Point2D


@dataclass(frozen=True)
class CircleDetectionParams:
    """Configurable parameters for Hough Circle Transform (`cv2.HoughCircles`)."""

    min_radius: int = 10
    max_radius: int = 350
    min_center_distance: float = 40.0
    canny_high_threshold: float = 120.0
    accumulator_threshold: float = 30.0
    dp: float = 1.2
    blur_ksize: int = 5
    max_candidates: int = 50


@dataclass
class DetectedCircle:
    """Represents a detected circular feature candidate that can be edited or confirmed."""

    candidate_id: str
    center: Point2D
    radius: float
    selected: bool = True

    @property
    def diameter(self) -> float:
        return 2.0 * self.radius

    @property
    def circumference_px(self) -> float:
        return 2.0 * math.pi * self.radius

    @property
    def area_px(self) -> float:
        return math.pi * self.radius * self.radius

    def to_measurement_points(self) -> list[Point2D]:
        """Return `[center, boundary_point]` suitable for `MeasurementToolType.CIRCLE_CENTER`."""
        return [
            self.center,
            Point2D(self.center.x + self.radius, self.center.y),
        ]


class CircleDetector:
    """Detects circular features via Hough Circle Transform and returns confirmable candidates."""

    @classmethod
    def detect(
        cls,
        image: npt.NDArray[np.uint8],
        params: CircleDetectionParams | None = None,
    ) -> list[DetectedCircle]:
        """Run Hough Circle Transform on `image` and return sorted `DetectedCircle` candidates."""
        cfg = params or CircleDetectionParams()
        gray = EdgeDetector.to_grayscale(image)

        if cfg.blur_ksize > 1:
            k = cfg.blur_ksize if cfg.blur_ksize % 2 == 1 else cfg.blur_ksize + 1
            k = max(3, min(15, k))
            gray = cv2.GaussianBlur(gray, (k, k), 1.2)

        min_r = max(1, int(cfg.min_radius))
        max_r = max(min_r + 1, int(cfg.max_radius))
        min_dist = max(1.0, float(cfg.min_center_distance))
        param1 = max(10.0, float(cfg.canny_high_threshold))
        param2 = max(5.0, float(cfg.accumulator_threshold))
        dp = max(1.0, float(cfg.dp))

        circles = cv2.HoughCircles(
            gray,
            cv2.HOUGH_GRADIENT,
            dp=dp,
            minDist=min_dist,
            param1=param1,
            param2=param2,
            minRadius=min_r,
            maxRadius=max_r,
        )
        if circles is None or circles.size == 0:
            return []

        raw_list = circles[0]
        results: list[DetectedCircle] = []
        limit = max(1, int(cfg.max_candidates))
        for idx, item in enumerate(raw_list[:limit], start=1):
            cx, cy, r = float(item[0]), float(item[1]), float(item[2])
            if r <= 0:
                continue
            results.append(
                DetectedCircle(
                    candidate_id=f"CIR-{idx:02d}",
                    center=Point2D(cx, cy),
                    radius=r,
                    selected=True,
                )
            )
        return results
