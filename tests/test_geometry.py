"""Unit tests for CoordinateTransform and pure geometric math primitives across all 16 tools."""

from __future__ import annotations

import math

import pytest

from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from core.measurement.geometry import (
    angle_three_points_degrees,
    arc_metrics_from_three_points,
    circle_from_three_points,
    circle_metrics_from_center_and_point,
    circle_metrics_from_diameter_points,
    circle_metrics_from_three_points,
    ellipse_metrics_from_corners,
    euclidean_distance,
    freehand_contour_metrics,
    horizontal_distance,
    parallel_line_distance,
    point_to_segment_distance,
    polygon_area_shoelace,
    polygon_perimeter,
    polyline_length,
    rectangle_metrics,
    vertical_distance,
)


class TestCoordinateTransform:
    """Verify exact invertible coordinate mapping between image and viewport space."""

    def test_identity_transform(self) -> None:
        tf = CoordinateTransform(zoom=1.0, pan_x=0.0, pan_y=0.0)
        vp = tf.image_to_viewport(125.5, 340.25)
        assert vp == Point2D(125.5, 340.25)
        img = tf.viewport_to_image(vp.x, vp.y)
        assert math.isclose(img.x, 125.5, rel_tol=1e-12)
        assert math.isclose(img.y, 340.25, rel_tol=1e-12)

    def test_zoom_and_pan_roundtrip(self) -> None:
        tf = CoordinateTransform(zoom=2.5, pan_x=48.0, pan_y=-32.0)
        vp = tf.image_to_viewport(100.0, 200.0)
        assert math.isclose(vp.x, 100.0 * 2.5 + 48.0)
        assert math.isclose(vp.y, 200.0 * 2.5 - 32.0)

        recovered = tf.viewport_to_image(vp.x, vp.y)
        assert math.isclose(recovered.x, 100.0, abs_tol=1e-12)
        assert math.isclose(recovered.y, 200.0, abs_tol=1e-12)

    def test_zoom_at_viewport_point_preserves_anchor(self) -> None:
        tf = CoordinateTransform(zoom=1.2, pan_x=30.0, pan_y=50.0)
        anchor_vp = Point2D(400.0, 300.0)
        before_img = tf.viewport_to_image(anchor_vp.x, anchor_vp.y)

        tf.zoom_at_viewport_point(1.75, anchor_vp.x, anchor_vp.y)
        after_img = tf.viewport_to_image(anchor_vp.x, anchor_vp.y)

        assert math.isclose(before_img.x, after_img.x, abs_tol=1e-9)
        assert math.isclose(before_img.y, after_img.y, abs_tol=1e-9)

    def test_measurements_invariant_under_zoom_and_pan(self) -> None:
        p1_img = Point2D(150.0, 220.0)
        p2_img = Point2D(450.0, 620.0)
        expected_dist = 500.0

        tf = CoordinateTransform(zoom=0.75, pan_x=120.0, pan_y=85.0)
        vp1 = tf.image_to_viewport(p1_img.x, p1_img.y)
        vp2 = tf.image_to_viewport(p2_img.x, p2_img.y)

        tf.zoom_at_viewport_point(3.2, 500.0, 400.0)
        tf.pan_by(-95.5, 42.25)

        vp1_after = tf.image_to_viewport(p1_img.x, p1_img.y)
        vp2_after = tf.image_to_viewport(p2_img.x, p2_img.y)
        rec1 = tf.viewport_to_image(vp1_after.x, vp1_after.y)
        rec2 = tf.viewport_to_image(vp2_after.x, vp2_after.y)

        assert math.isclose(euclidean_distance(rec1, rec2), expected_dist, rel_tol=1e-12)
        assert vp1 != vp2

    def test_invalid_zoom_rejected(self) -> None:
        with pytest.raises(ValueError):
            CoordinateTransform(zoom=0.0)
        with pytest.raises(ValueError):
            CoordinateTransform(zoom=-2.0)


class TestGeometryPrimitives:
    """Verify mathematical reference cases for all geometry functions."""

    def test_euclidean_and_component_distances(self) -> None:
        p1 = Point2D(10.0, 20.0)
        p2 = Point2D(13.0, 24.0)
        assert math.isclose(euclidean_distance(p1, p2), 5.0)
        assert math.isclose(horizontal_distance(p1, p2), 3.0)
        assert math.isclose(vertical_distance(p1, p2), 4.0)

    def test_parallel_line_perpendicular_distance(self) -> None:
        # Horizontal reference line y=10 from x=0 to x=100; parallel point at (40, 35) -> dist = 25
        dist, foot = parallel_line_distance(
            Point2D(0.0, 10.0),
            Point2D(100.0, 10.0),
            Point2D(40.0, 35.0),
        )
        assert math.isclose(dist, 25.0)
        assert math.isclose(foot.x, 40.0)
        assert math.isclose(foot.y, 10.0)

    def test_polyline_length(self) -> None:
        pts = [Point2D(0.0, 0.0), Point2D(3.0, 4.0), Point2D(3.0, 14.0)]
        assert math.isclose(polyline_length(pts), 15.0)

    def test_angle_three_points(self) -> None:
        v = Point2D(0.0, 0.0)
        p1 = Point2D(10.0, 0.0)
        p2 = Point2D(0.0, 10.0)
        assert math.isclose(angle_three_points_degrees(p1, v, p2), 90.0)

    def test_rectangle_metrics(self) -> None:
        rm = rectangle_metrics(Point2D(10.0, 20.0), Point2D(110.0, 70.0))
        assert math.isclose(rm.width, 100.0)
        assert math.isclose(rm.height, 50.0)
        assert math.isclose(rm.area, 5000.0)
        assert math.isclose(rm.perimeter, 300.0)

    def test_circle_center_diameter_and_three_point_metrics(self) -> None:
        cm1 = circle_metrics_from_center_and_point(Point2D(100.0, 100.0), Point2D(150.0, 100.0))
        assert math.isclose(cm1.radius, 50.0)
        assert math.isclose(cm1.diameter, 100.0)
        assert math.isclose(cm1.circumference, 100.0 * math.pi)
        assert math.isclose(cm1.area, 2500.0 * math.pi)

        cm2 = circle_metrics_from_diameter_points(Point2D(50.0, 100.0), Point2D(150.0, 100.0))
        assert math.isclose(cm2.center.x, 100.0)
        assert math.isclose(cm2.radius, 50.0)
        assert math.isclose(cm2.diameter, 100.0)

        cm3 = circle_metrics_from_three_points(
            Point2D(100.0, 50.0),
            Point2D(50.0, 100.0),
            Point2D(150.0, 100.0),
        )
        assert math.isclose(cm3.center.x, 100.0)
        assert math.isclose(cm3.center.y, 100.0)
        assert math.isclose(cm3.radius, 50.0)

    def test_ellipse_metrics(self) -> None:
        # When a == b == 50, ellipse reduces to circle of radius 50
        em = ellipse_metrics_from_corners(Point2D(0.0, 0.0), Point2D(100.0, 100.0))
        assert math.isclose(em.semi_axis_a, 50.0)
        assert math.isclose(em.semi_axis_b, 50.0)
        assert math.isclose(em.area, math.pi * 2500.0)
        assert math.isclose(em.perimeter, 100.0 * math.pi, rel_tol=1e-6)

    def test_polygon_shoelace_area_and_perimeter(self) -> None:
        rect = [
            Point2D(0.0, 0.0),
            Point2D(100.0, 0.0),
            Point2D(100.0, 50.0),
            Point2D(0.0, 50.0),
        ]
        assert math.isclose(polygon_area_shoelace(rect), 5000.0)
        assert math.isclose(polygon_perimeter(rect), 300.0)

    def test_arc_metrics_quarter_circle(self) -> None:
        # Quarter circle of radius 100 centered at (0, 0): (100, 0) -> (70.71, -70.71) -> (0, -100)
        r = 100.0
        p1 = Point2D(r, 0.0)
        pm = Point2D(r * math.cos(math.pi / 4.0), -r * math.sin(math.pi / 4.0))
        p3 = Point2D(0.0, -r)
        am = arc_metrics_from_three_points(p1, pm, p3)
        assert math.isclose(am.radius, 100.0, rel_tol=1e-6)
        assert math.isclose(am.central_angle_deg, 90.0, rel_tol=1e-6)
        assert math.isclose(am.arc_length, 0.5 * math.pi * 100.0, rel_tol=1e-6)

    def test_freehand_contour_metrics_square(self) -> None:
        square = [
            Point2D(0.0, 0.0),
            Point2D(80.0, 0.0),
            Point2D(80.0, 80.0),
            Point2D(0.0, 80.0),
        ]
        area, perim = freehand_contour_metrics(square)
        assert math.isclose(area, 6400.0, rel_tol=1e-5)
        assert math.isclose(perim, 320.0, rel_tol=1e-5)

    def test_point_to_segment_distance(self) -> None:
        assert math.isclose(
            point_to_segment_distance(Point2D(5.0, 4.0), Point2D(0.0, 0.0), Point2D(10.0, 0.0)),
            4.0,
        )

    def test_collinear_circle_raises(self) -> None:
        with pytest.raises(ValueError):
            circle_from_three_points(Point2D(0, 0), Point2D(5, 5), Point2D(10, 10))
