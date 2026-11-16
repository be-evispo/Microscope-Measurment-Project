"""Connected-component and contour-based object counting using OpenCV (Phase 6 — Section 11.5)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import cv2
import numpy as np
import numpy.typing as npt

from core.detection.contour_detection import ContourDetectionParams, ContourDetector, ContourSegmentationMode
from core.measurement.coordinate_transform import Point2D


class ObjectCountingMethod(str, Enum):
    """Supported object counting algorithms."""

    CONNECTED_COMPONENTS = "connected_components"
    CONTOUR_BASED = "contour_based"


@dataclass(frozen=True)
class ObjectCountingParams:
    """Configurable parameters for object segmentation and geometric filtering."""

    method: ObjectCountingMethod = ObjectCountingMethod.CONNECTED_COMPONENTS
    segmentation_mode: ContourSegmentationMode = ContourSegmentationMode.BINARY_THRESHOLD
    threshold_value: int = 120
    invert_threshold: bool = True
    blur_ksize: int = 3
    min_area: float = 20.0
    max_area: float = 500_000.0
    min_width: int = 3
    max_width: int = 10_000
    min_height: int = 3
    max_height: int = 10_000
    min_aspect_ratio: float = 0.05
    max_aspect_ratio: float = 20.0
    ignore_border_touching: bool = True
    max_candidates: int = 200


@dataclass
class DetectedObject:
    """Represents a discrete segmented object candidate awaiting user confirmation."""

    candidate_id: str
    index: int
    centroid: Point2D
    bounding_rect: tuple[int, int, int, int]
    area_px: float
    aspect_ratio: float
    selected: bool = True

    @property
    def width(self) -> int:
        return self.bounding_rect[2]

    @property
    def height(self) -> int:
        return self.bounding_rect[3]

    def to_rectangle_points(self) -> list[Point2D]:
        """Return `[top_left, bottom_right]` of bounding box for `MeasurementToolType.RECTANGLE`."""
        x, y, w, h = self.bounding_rect
        return [Point2D(float(x), float(y)), Point2D(float(x + w), float(y + h))]

    def to_centroid_point(self) -> list[Point2D]:
        """Return `[centroid]` for `MeasurementToolType.POINT`."""
        return [self.centroid]


class ObjectCounter:
    """Counts and filters discrete objects via Connected Components or Contours with user confirmation."""

    @classmethod
    def detect(
        cls,
        image: npt.NDArray[np.uint8],
        params: ObjectCountingParams | None = None,
    ) -> list[DetectedObject]:
        """Segment and filter discrete objects, returning confirmable `DetectedObject` items."""
        cfg = params or ObjectCountingParams()
        seg_params = ContourDetectionParams(
            segmentation_mode=cfg.segmentation_mode,
            threshold_value=cfg.threshold_value,
            invert_threshold=cfg.invert_threshold,
            blur_ksize=cfg.blur_ksize,
        )
        mask = ContourDetector.segment_binary_mask(image, seg_params)
        img_h, img_w = mask.shape[:2]

        raw_objects: list[tuple[Point2D, tuple[int, int, int, int], float, float]] = []

        if cfg.method == ObjectCountingMethod.CONNECTED_COMPONENTS:
            num_labels, _labels, stats, centroids = cv2.connectedComponentsWithStats(
                mask, connectivity=8
            )
            # Label 0 is background
            for lbl in range(1, num_labels):
                x = int(stats[lbl, cv2.CC_STAT_LEFT])
                y = int(stats[lbl, cv2.CC_STAT_TOP])
                w = int(stats[lbl, cv2.CC_STAT_WIDTH])
                h = int(stats[lbl, cv2.CC_STAT_HEIGHT])
                area = float(stats[lbl, cv2.CC_STAT_AREA])
                cx, cy = float(centroids[lbl][0]), float(centroids[lbl][1])

                if cls._passes_filters(cfg, x, y, w, h, area, img_w, img_h):
                    aspect = float(w) / float(max(1, h))
                    raw_objects.append((Point2D(cx, cy), (x, y, w, h), area, aspect))
        else:
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for cnt in contours:
                if len(cnt) < 3:
                    continue
                area = float(cv2.contourArea(cnt))
                x, y, w, h = cv2.boundingRect(cnt)
                if not cls._passes_filters(cfg, x, y, w, h, area, img_w, img_h):
                    continue
                moments = cv2.moments(cnt)
                if abs(moments["m00"]) > 1e-6:
                    cx = float(moments["m10"] / moments["m00"])
                    cy = float(moments["m01"] / moments["m00"])
                else:
                    cx = float(x) + float(w) * 0.5
                    cy = float(y) + float(h) * 0.5
                aspect = float(w) / float(max(1, h))
                raw_objects.append((Point2D(cx, cy), (int(x), int(y), int(w), int(h)), area, aspect))

        # Sort top-to-bottom, left-to-right for intuitive spatial numbering
        raw_objects.sort(key=lambda item: (round(item[0].y / 25.0), item[0].x))
        limit = max(1, int(cfg.max_candidates))
        results: list[DetectedObject] = []
        for idx, (centroid, bbox, area, aspect) in enumerate(raw_objects[:limit], start=1):
            results.append(
                DetectedObject(
                    candidate_id=f"OBJ-{idx:02d}",
                    index=idx,
                    centroid=centroid,
                    bounding_rect=bbox,
                    area_px=area,
                    aspect_ratio=aspect,
                    selected=True,
                )
            )
        return results

    @staticmethod
    def _passes_filters(
        cfg: ObjectCountingParams,
        x: int,
        y: int,
        w: int,
        h: int,
        area: float,
        img_w: int,
        img_h: int,
    ) -> bool:
        if not (cfg.min_area <= area <= cfg.max_area):
            return False
        if not (cfg.min_width <= w <= cfg.max_width):
            return False
        if not (cfg.min_height <= h <= cfg.max_height):
            return False
        aspect = float(w) / float(max(1, h))
        if not (cfg.min_aspect_ratio <= aspect <= cfg.max_aspect_ratio):
            return False
        if cfg.ignore_border_touching and w >= img_w - 4 and h >= img_h - 4:
            return False
        return True
