"""Mathematical geometry primitives and measurement calculations for MicroMeasure.

Provides pure, UI-independent geometric formulas for all 16 measurement tools:
- Point coordinates
- Point-to-point Euclidean distance
- Horizontal and vertical component distances
- Parallel line perpendicular distance
- Polyline cumulative length
- Three-point vector angle
- Rectangle width, height, area, and perimeter
- Circle (center-radius, 3-point, radius, diameter) radius, diameter, circumference, area
- Ellipse semi-axes, area, and Ramanujan perimeter
- Polygon Shoelace area and closed perimeter
- Circular arc center, radius, central angle, and arc length
- Freehand contour area and perimeter via OpenCV contour geometry
- Point-to-segment and point-to-geometry hit-testing in image coordinates
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

import cv2
import numpy as np

from core.measurement.coordinate_transform import Point2D


@dataclass(frozen=True)
class CircleMetrics:
    """Complete geometric parameters for a circle."""

    center: Point2D
    radius: float
    diameter: float
    circumference: float
    area: float


@dataclass(frozen=True)
class RectangleMetrics:
    """Complete geometric parameters for an axis-aligned rectangle."""

    top_left: Point2D
    bottom_right: Point2D
    width: float
    height: float
    area: float
    perimeter: float


@dataclass(frozen=True)
class EllipseMetrics:
    """Complete geometric parameters for an axis-aligned ellipse."""

    center: Point2D
    semi_axis_a: float
    semi_axis_b: float
    width: float
    height: float
    area: float
    perimeter: float


@dataclass(frozen=True)
class ArcMetrics:
    """Complete geometric parameters for a 3-point circular arc (p1 -> p2 -> p3)."""

    center: Point2D
    radius: float
    start_angle_deg: float
    span_angle_deg: float
    central_angle_deg: float
    arc_length: float
    chord_length: float


def euclidean_distance(p1: Point2D, p2: Point2D) -> float:
    """Calculate exact Euclidean distance between two 2D points: d = sqrt((x2-x1)^2 + (y2-y1)^2)."""
    return math.hypot(p2.x - p1.x, p2.y - p1.y)


def horizontal_distance(p1: Point2D, p2: Point2D) -> float:
    """Calculate horizontal component |x2 - x1| between two points."""
    return abs(p2.x - p1.x)


def vertical_distance(p1: Point2D, p2: Point2D) -> float:
    """Calculate vertical component |y2 - y1| between two points."""
    return abs(p2.y - p1.y)


def parallel_line_distance(line_p1: Point2D, line_p2: Point2D, parallel_point: Point2D) -> tuple[float, Point2D]:
    """Calculate perpendicular distance from `parallel_point` to the infinite line through `line_p1` and `line_p2`.

    Returns:
        Tuple of (perpendicular_distance, foot_of_perpendicular_on_reference_line).
    """
    dx = line_p2.x - line_p1.x
    dy = line_p2.y - line_p1.y
    length_sq = dx * dx + dy * dy
    if length_sq < 1e-12:
        raise ValueError("Reference line endpoints must not be coincident.")

    # Projection parameter t of parallel_point onto line_p1 -> line_p2
    t = ((parallel_point.x - line_p1.x) * dx + (parallel_point.y - line_p1.y) * dy) / length_sq
    foot = Point2D(line_p1.x + t * dx, line_p1.y + t * dy)
    dist = euclidean_distance(parallel_point, foot)
    return dist, foot


def polyline_length(points: Sequence[Point2D]) -> float:
    """Calculate the sum of Euclidean distances between consecutive points."""
    if len(points) < 2:
        raise ValueError("Polyline requires at least 2 points.")
    return sum(euclidean_distance(points[i], points[i + 1]) for i in range(len(points) - 1))


def angle_three_points_degrees(p1: Point2D, vertex: Point2D, p2: Point2D) -> float:
    """Calculate the interior angle (in degrees, [0, 180]) formed by p1 -> vertex -> p2."""
    v1x, v1y = p1.x - vertex.x, p1.y - vertex.y
    v2x, v2y = p2.x - vertex.x, p2.y - vertex.y
    norm1 = math.hypot(v1x, v1y)
    norm2 = math.hypot(v2x, v2y)
    if norm1 == 0.0 or norm2 == 0.0:
        raise ValueError("Cannot compute angle with coincident vertex and arm point.")
    cos_theta = (v1x * v2x + v1y * v2y) / (norm1 * norm2)
    cos_theta = max(-1.0, min(1.0, cos_theta))
    return math.degrees(math.acos(cos_theta))


def rectangle_metrics(p1: Point2D, p2: Point2D) -> RectangleMetrics:
    """Compute width, height, area, and perimeter of a rectangle from two opposite corners."""
    x0, x1 = min(p1.x, p2.x), max(p1.x, p2.x)
    y0, y1 = min(p1.y, p2.y), max(p1.y, p2.y)
    w = x1 - x0
    h = y1 - y0
    return RectangleMetrics(
        top_left=Point2D(x0, y0),
        bottom_right=Point2D(x1, y1),
        width=w,
        height=h,
        area=w * h,
        perimeter=2.0 * (w + h),
    )


def circle_metrics_from_center_and_point(center: Point2D, rim_point: Point2D) -> CircleMetrics:
    """Compute circle metrics from center point and a point on the circumference."""
    r = euclidean_distance(center, rim_point)
    return CircleMetrics(
        center=center,
        radius=r,
        diameter=2.0 * r,
        circumference=2.0 * math.pi * r,
        area=math.pi * r * r,
    )


def circle_metrics_from_diameter_points(p1: Point2D, p2: Point2D) -> CircleMetrics:
    """Compute circle metrics from two opposite diameter endpoints."""
    center = Point2D((p1.x + p2.x) * 0.5, (p1.y + p2.y) * 0.5)
    d = euclidean_distance(p1, p2)
    r = d * 0.5
    return CircleMetrics(
        center=center,
        radius=r,
        diameter=d,
        circumference=math.pi * d,
        area=math.pi * r * r,
    )


def circle_from_three_points(p1: Point2D, p2: Point2D, p3: Point2D) -> tuple[Point2D, float]:
    """Compute circle (center, radius) passing through three non-collinear points."""
    ax, ay = p1.x, p1.y
    bx, by = p2.x, p2.y
    cx, cy = p3.x, p3.y

    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-10:
        raise ValueError("Three points are collinear; cannot construct a unique circle.")

    a_sq = ax * ax + ay * ay
    b_sq = bx * bx + by * by
    c_sq = cx * cx + cy * cy

    ux = (a_sq * (by - cy) + b_sq * (cy - ay) + c_sq * (ay - by)) / d
    uy = (a_sq * (cx - bx) + b_sq * (ax - cx) + c_sq * (bx - ax)) / d
    center = Point2D(ux, uy)
    radius = center.distance_to(p1)
    return center, radius


def circle_metrics_from_three_points(p1: Point2D, p2: Point2D, p3: Point2D) -> CircleMetrics:
    """Compute complete CircleMetrics from three circumference points."""
    center, r = circle_from_three_points(p1, p2, p3)
    return CircleMetrics(
        center=center,
        radius=r,
        diameter=2.0 * r,
        circumference=2.0 * math.pi * r,
        area=math.pi * r * r,
    )


def ellipse_metrics_from_corners(p1: Point2D, p2: Point2D) -> EllipseMetrics:
    """Compute ellipse parameters from two opposite bounding-box corners.

    Uses Ramanujan's second approximation for ellipse perimeter.
    """
    w = abs(p2.x - p1.x)
    h = abs(p2.y - p1.y)
    cx = (p1.x + p2.x) * 0.5
    cy = (p1.y + p2.y) * 0.5
    a = w * 0.5
    b = h * 0.5
    area = math.pi * a * b
    if a == 0.0 and b == 0.0:
        perim = 0.0
    else:
        perim = math.pi * (3.0 * (a + b) - math.sqrt((3.0 * a + b) * (a + 3.0 * b)))
    return EllipseMetrics(
        center=Point2D(cx, cy),
        semi_axis_a=a,
        semi_axis_b=b,
        width=w,
        height=h,
        area=area,
        perimeter=perim,
    )


def polygon_area_shoelace(points: Sequence[Point2D]) -> float:
    """Calculate the area of a simple polygon using the Shoelace formula."""
    n = len(points)
    if n < 3:
        raise ValueError("Polygon requires at least 3 vertices.")
    area2 = 0.0
    for i in range(n):
        j = (i + 1) % n
        area2 += points[i].x * points[j].y - points[j].x * points[i].y
    return abs(area2) * 0.5


def polygon_perimeter(points: Sequence[Point2D]) -> float:
    """Calculate closed perimeter of a polygon."""
    n = len(points)
    if n < 3:
        raise ValueError("Polygon requires at least 3 vertices.")
    return sum(euclidean_distance(points[i], points[(i + 1) % n]) for i in range(n))


def arc_metrics_from_three_points(p1: Point2D, p_mid: Point2D, p3: Point2D) -> ArcMetrics:
    """Compute circular arc geometry passing from `p1` through `p_mid` to `p3`.

    Angles are computed in standard screen/Qt convention (CCW degrees from +X axis
    for QPainter.drawArc compatibility, plus positive central angle in [0, 360]).
    """
    center, radius = circle_from_three_points(p1, p_mid, p3)

    # Standard mathematical angles in radians (-pi, pi] in image coords (Y down -> invert Y for CCW)
    a1 = math.atan2(-(p1.y - center.y), p1.x - center.x)
    am = math.atan2(-(p_mid.y - center.y), p_mid.x - center.x)
    a3 = math.atan2(-(p3.y - center.y), p3.x - center.x)

    def _norm_pos(angle_rad: float) -> float:
        return angle_rad % (2.0 * math.pi)

    ccw_mid = _norm_pos(am - a1)
    ccw_end = _norm_pos(a3 - a1)

    if ccw_mid <= ccw_end:
        span_rad = ccw_end
    else:
        span_rad = -(2.0 * math.pi - ccw_end)

    central_deg = abs(math.degrees(span_rad))
    arc_len = radius * abs(span_rad)
    chord_len = euclidean_distance(p1, p3)
    return ArcMetrics(
        center=center,
        radius=radius,
        start_angle_deg=math.degrees(a1),
        span_angle_deg=math.degrees(span_rad),
        central_angle_deg=central_deg,
        arc_length=arc_len,
        chord_length=chord_len,
    )


def freehand_contour_metrics(points: Sequence[Point2D]) -> tuple[float, float]:
    """Compute (area, closed_perimeter) of an irregular freehand contour using OpenCV contour geometry."""
    if len(points) < 3:
        raise ValueError("Freehand contour requires at least 3 points.")
    contour = np.array([[[p.x, p.y]] for p in points], dtype=np.float32)
    area = float(cv2.contourArea(contour))
    perimeter = float(cv2.arcLength(contour, closed=True))
    return area, perimeter


def point_to_segment_distance(pt: Point2D, seg_a: Point2D, seg_b: Point2D) -> float:
    """Compute shortest Euclidean distance from `pt` to line segment `seg_a -> seg_b`."""
    dx = seg_b.x - seg_a.x
    dy = seg_b.y - seg_a.y
    len_sq = dx * dx + dy * dy
    if len_sq < 1e-12:
        return euclidean_distance(pt, seg_a)
    t = max(0.0, min(1.0, ((pt.x - seg_a.x) * dx + (pt.y - seg_a.y) * dy) / len_sq))
    proj = Point2D(seg_a.x + t * dx, seg_a.y + t * dy)
    return euclidean_distance(pt, proj)
