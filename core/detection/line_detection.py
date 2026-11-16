"""Standard and Probabilistic Hough Line detection using OpenCV (Phase 6 — Section 11.3)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math

import cv2
import numpy as np
import numpy.typing as npt

from core.detection.edge_detection import EdgeDetector
from core.measurement.coordinate_transform import Point2D


class HoughLineMode(str, Enum):
    """Supported Hough line detection algorithms."""

    PROBABILISTIC = "probabilistic"
    STANDARD = "standard"


@dataclass(frozen=True)
class LineDetectionParams:
    """Configurable parameters for Hough Line detection (`HoughLinesP` and `HoughLines`)."""

    mode: HoughLineMode = HoughLineMode.PROBABILISTIC
    canny_low: int = 60
    canny_high: int = 160
    threshold: int = 50
    min_line_length: float = 40.0
    max_line_gap: float = 12.0
    blur_ksize: int = 3
    max_candidates: int = 50


@dataclass
class DetectedLine:
    """Represents a detected straight line segment with endpoints in image coordinates."""

    candidate_id: str
    p1: Point2D
    p2: Point2D
    selected: bool = True

    @property
    def length_px(self) -> float:
        return self.p1.distance_to(self.p2)

    @property
    def angle_deg(self) -> float:
        dx = self.p2.x - self.p1.x
        dy = self.p2.y - self.p1.y
        return math.degrees(math.atan2(dy, dx))

    def to_measurement_points(self) -> list[Point2D]:
        """Return `[p1, p2]` suitable for `MeasurementToolType.DISTANCE`."""
        return [self.p1, self.p2]


class LineDetector:
    """Detects straight lines in microscope imagery via Standard or Probabilistic Hough Transform."""

    @classmethod
    def detect(
        cls,
        image: npt.NDArray[np.uint8],
        params: LineDetectionParams | None = None,
    ) -> list[DetectedLine]:
        """Run Hough line detection and return confirmable `DetectedLine` candidates."""
        cfg = params or LineDetectionParams()
        gray = EdgeDetector.to_grayscale(image)
        h, w = gray.shape[:2]

        if cfg.blur_ksize > 1:
            k = cfg.blur_ksize if cfg.blur_ksize % 2 == 1 else cfg.blur_ksize + 1
            k = max(3, min(15, k))
            gray = cv2.GaussianBlur(gray, (k, k), 0)

        low_t = max(1, min(254, int(cfg.canny_low)))
        high_t = max(low_t + 1, min(255, int(cfg.canny_high)))
        edges = cv2.Canny(gray, low_t, high_t)

        thresh = max(5, int(cfg.threshold))
        limit = max(1, int(cfg.max_candidates))
        results: list[DetectedLine] = []

        if cfg.mode == HoughLineMode.PROBABILISTIC:
            min_len = max(1.0, float(cfg.min_line_length))
            max_gap = max(0.0, float(cfg.max_line_gap))
            lines_p = cv2.HoughLinesP(
                edges,
                rho=1.0,
                theta=np.pi / 180.0,
                threshold=thresh,
                minLineLength=min_len,
                maxLineGap=max_gap,
            )
            if lines_p is None or lines_p.size == 0:
                return []

            raw_segments: list[tuple[Point2D, Point2D, float]] = []
            for entry in lines_p:
                x1, y1, x2, y2 = float(entry[0][0]), float(entry[0][1]), float(entry[0][2]), float(entry[0][3])
                pt1 = Point2D(x1, y1)
                pt2 = Point2D(x2, y2)
                dist = pt1.distance_to(pt2)
                if dist >= min_len:
                    raw_segments.append((pt1, pt2, dist))

            # Sort longest first
            raw_segments.sort(key=lambda item: item[2], reverse=True)
            for idx, (pt1, pt2, _dist) in enumerate(raw_segments[:limit], start=1):
                results.append(
                    DetectedLine(
                        candidate_id=f"LIN-{idx:02d}",
                        p1=pt1,
                        p2=pt2,
                        selected=True,
                    )
                )
            return results

        # Standard Hough Transform: clip infinite (rho, theta) lines to image rectangle
        lines_std = cv2.HoughLines(edges, rho=1.0, theta=np.pi / 180.0, threshold=thresh)
        if lines_std is None or lines_std.size == 0:
            return []

        idx_counter = 0
        for entry in lines_std:
            if idx_counter >= limit:
                break
            rho, theta = float(entry[0][0]), float(entry[0][1])
            clipped = cls._clip_polar_line_to_image(rho, theta, w, h)
            if clipped is None:
                continue
            pt1, pt2 = clipped
            if pt1.distance_to(pt2) < max(1.0, float(cfg.min_line_length)):
                continue
            idx_counter += 1
            results.append(
                DetectedLine(
                    candidate_id=f"LIN-{idx_counter:02d}",
                    p1=pt1,
                    p2=pt2,
                    selected=True,
                )
            )
        return results

    @staticmethod
    def _clip_polar_line_to_image(
        rho: float,
        theta: float,
        width: int,
        height: int,
    ) -> tuple[Point2D, Point2D] | None:
        """Compute exact intersection of `x cos(theta) + y sin(theta) = rho` with `[0, w-1] x [0, h-1]`."""
        cos_t = math.cos(theta)
        sin_t = math.sin(theta)
        max_x = float(max(1, width - 1))
        max_y = float(max(1, height - 1))
        intersections: list[Point2D] = []

        # Left border x = 0 and Right border x = max_x
        if abs(sin_t) > 1e-7:
            y_left = rho / sin_t
            if -1e-4 <= y_left <= max_y + 1e-4:
                intersections.append(Point2D(0.0, max(0.0, min(max_y, y_left))))
            y_right = (rho - max_x * cos_t) / sin_t
            if -1e-4 <= y_right <= max_y + 1e-4:
                intersections.append(Point2D(max_x, max(0.0, min(max_y, y_right))))

        # Top border y = 0 and Bottom border y = max_y
        if abs(cos_t) > 1e-7:
            x_top = rho / cos_t
            if -1e-4 <= x_top <= max_x + 1e-4:
                pt_top = Point2D(max(0.0, min(max_x, x_top)), 0.0)
                if all(pt_top.distance_to(p) > 0.5 for p in intersections):
                    intersections.append(pt_top)
            x_bot = (rho - max_y * sin_t) / cos_t
            if -1e-4 <= x_bot <= max_x + 1e-4:
                pt_bot = Point2D(max(0.0, min(max_x, x_bot)), max_y)
                if all(pt_bot.distance_to(p) > 0.5 for p in intersections):
                    intersections.append(pt_bot)

        if len(intersections) < 2:
            return None
        return (intersections[0], intersections[1])
