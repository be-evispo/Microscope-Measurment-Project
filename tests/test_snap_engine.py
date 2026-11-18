"""Tests for ObjectSnapEngine candidate generation across all 8 modes (Phase 6.1)."""

from __future__ import annotations

import math

import pytest

from core.drafting_assistance import ObjectSnapEngine, SnapMode, SnapSettings
from core.geometry_overlay import (
    CircleGeometry,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.measurement.coordinate_transform import Point2D


def test_endpoint_midpoint_center_quadrant_nearest_perpendicular() -> None:
    line = LineGeometry(geometry_id="L1", start=Point2D(0.0, 0.0), end=Point2D(100.0, 0.0))
    rect = RectangleGeometry(geometry_id="R1", origin=Point2D(200.0, 50.0), width=40.0, height=20.0)
    circ = CircleGeometry(geometry_id="C1", center=Point2D(300.0, 100.0), radius=25.0)
    settings = SnapSettings()

    # Line candidates: cursor near midpoint (50, 4) -> perpendicular is (50, 0), midpoint is (50, 0)
    cands_line = ObjectSnapEngine.generate_candidates([line], Point2D(50.0, 4.0), settings)
    modes_line = {c.snap_mode for c in cands_line}
    assert {SnapMode.ENDPOINT, SnapMode.MIDPOINT, SnapMode.PERPENDICULAR, SnapMode.NEAREST}.issubset(
        modes_line
    )
    perp = next(c for c in cands_line if c.snap_mode == SnapMode.PERPENDICULAR)
    assert perp.position == Point2D(50.0, 0.0)

    # Cursor past end of line (120, 4) -> NO perpendicular projection outside segment!
    cands_outside = ObjectSnapEngine.generate_candidates([line], Point2D(120.0, 4.0), settings)
    assert all(c.snap_mode != SnapMode.PERPENDICULAR for c in cands_outside)

    # Rectangle center & corners
    cands_rect = ObjectSnapEngine.generate_candidates([rect], Point2D(220.0, 60.0), settings)
    rect_center = next(c for c in cands_rect if c.snap_mode == SnapMode.CENTER)
    assert rect_center.position == Point2D(220.0, 60.0)
    rect_corners = [c.position for c in cands_rect if c.snap_mode == SnapMode.ENDPOINT]
    assert len(rect_corners) == 4

    # Circle quadrants in +X right, +Y down convention
    cands_circ = ObjectSnapEngine.generate_candidates([circ], Point2D(300.0, 125.0), settings)
    quads = {c.metadata["angle_deg"]: c.position for c in cands_circ if c.snap_mode == SnapMode.QUADRANT}
    assert quads[0] == Point2D(325.0, 100.0)
    assert quads[90] == Point2D(300.0, 125.0)
    assert quads[180] == Point2D(275.0, 100.0)
    assert quads[270] == Point2D(300.0, 75.0)


def test_intersections_and_tangent_and_degeneracies() -> None:
    l1 = LineGeometry(geometry_id="L1", start=Point2D(0.0, 50.0), end=Point2D(100.0, 50.0))
    l2 = LineGeometry(geometry_id="L2", start=Point2D(50.0, 0.0), end=Point2D(50.0, 100.0))
    c1 = CircleGeometry(geometry_id="C1", center=Point2D(50.0, 50.0), radius=30.0)
    c2 = CircleGeometry(geometry_id="C2", center=Point2D(90.0, 50.0), radius=30.0)
    c_zero = CircleGeometry(geometry_id="C0", center=Point2D(200.0, 200.0), radius=0.0)
    l_zero = LineGeometry(geometry_id="L0", start=Point2D(220.0, 220.0), end=Point2D(220.0, 220.0))
    settings = SnapSettings()

    cands = ObjectSnapEngine.generate_candidates(
        [l1, l2, c1, c2, c_zero, l_zero],
        Point2D(50.0, 50.0),
        settings,
    )
    inters = [c.position for c in cands if c.snap_mode == SnapMode.INTERSECTION]
    # L1 x L2 at (50, 50)
    assert any(math.isclose(p.x, 50.0, abs_tol=1e-6) and math.isclose(p.y, 50.0, abs_tol=1e-6) for p in inters)
    # L1 x C1 at (20, 50) and (80, 50)
    assert any(math.isclose(p.x, 20.0, abs_tol=1e-6) and math.isclose(p.y, 50.0, abs_tol=1e-6) for p in inters)
    # C1 x C2 at x = 70
    assert any(math.isclose(p.x, 70.0, abs_tol=1e-6) for p in inters)

    # Tangent from external reference point (150, 50) to C1 (center (50, 50), r=30)
    t_cands = ObjectSnapEngine.generate_candidates(
        [c1],
        Point2D(59.0, 22.0),
        settings,
        reference_point=Point2D(150.0, 50.0),
    )
    tangents = [c for c in t_cands if c.snap_mode == SnapMode.TANGENT]
    assert len(tangents) == 2
    for t in tangents:
        # Radius at tangent point is perpendicular to (t - ref)
        vx, vy = t.position.x - 50.0, t.position.y - 50.0
        wx, wy = t.position.x - 150.0, t.position.y - 50.0
        assert abs(vx * wx + vy * wy) < 1e-6

    # Invalid reference point inside circle produces NO tangent candidates
    t_inside = ObjectSnapEngine.generate_candidates(
        [c1],
        Point2D(55.0, 50.0),
        settings,
        reference_point=Point2D(55.0, 50.0),
    )
    assert all(c.snap_mode != SnapMode.TANGENT for c in t_inside)


def test_hidden_locked_and_excluded_geometries() -> None:
    p_hidden = PointGeometry(geometry_id="P_HID", position=Point2D(10.0, 10.0), visible=False)
    p_locked = PointGeometry(geometry_id="P_LCK", position=Point2D(20.0, 20.0), locked=True)
    p_excl = PointGeometry(geometry_id="P_EXC", position=Point2D(30.0, 30.0))
    settings = SnapSettings()

    cands = ObjectSnapEngine.generate_candidates(
        [p_hidden, p_locked, p_excl],
        Point2D(20.0, 20.0),
        settings,
        excluded_geometry_ids=("P_EXC",),
    )
    ids = {c.geometry_id for c in cands}
    assert "P_HID" not in ids
    assert "P_EXC" not in ids
    assert "P_LCK" in ids  # Locked geometry remains a valid snap reference by default

    settings_no_lock = SnapSettings(exclude_locked=True)
    cands2 = ObjectSnapEngine.generate_candidates(
        [p_locked], Point2D(20.0, 20.0), settings_no_lock
    )
    assert cands2 == []
