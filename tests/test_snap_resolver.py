"""Tests for SnapResolver priority, tolerance, and zoom/pan handling (Phase 6.1)."""

from __future__ import annotations

import pytest

from core.drafting_assistance import (
    ObjectSnapEngine,
    SnapCandidate,
    SnapMode,
    SnapResolver,
    SnapSettings,
)
from core.geometry_overlay import GeometryType, LineGeometry
from core.measurement.coordinate_transform import CoordinateTransform, Point2D


def test_priority_and_tolerance_resolution() -> None:
    settings = SnapSettings(tolerance_px=12.0)
    transform = CoordinateTransform(zoom=1.0, pan_x=0.0, pan_y=0.0)
    cursor = Point2D(10.0, 10.0)

    # Nearest is 1px away, Endpoint is 5px away (both within 12px tolerance -> Endpoint wins)
    cands = [
        SnapCandidate(Point2D(11.0, 10.0), SnapMode.NEAREST, "G1", 1.0, GeometryType.LINE),
        SnapCandidate(Point2D(15.0, 10.0), SnapMode.ENDPOINT, "G1", 5.0, GeometryType.LINE),
    ]
    res = SnapResolver.resolve(cursor, cands, transform, settings)
    assert res.snapped is True
    assert res.snap_mode == SnapMode.ENDPOINT
    assert res.resolved_position == Point2D(15.0, 10.0)

    # Distant high-priority candidate (20px > 12px tolerance) does NOT override nearby Nearest (2px)
    cands2 = [
        SnapCandidate(Point2D(30.0, 10.0), SnapMode.INTERSECTION, "G1", 20.0, GeometryType.LINE),
        SnapCandidate(Point2D(12.0, 10.0), SnapMode.NEAREST, "G1", 2.0, GeometryType.LINE),
    ]
    res2 = SnapResolver.resolve(cursor, cands2, transform, settings)
    assert res2.snapped is True
    assert res2.snap_mode == SnapMode.NEAREST


def test_zoom_invariant_viewport_tolerance_and_deterministic_ties() -> None:
    line = LineGeometry(geometry_id="L1", start=Point2D(0.0, 0.0), end=Point2D(100.0, 0.0))
    settings = SnapSettings(tolerance_px=12.0)

    # Cursor is 6 image px from endpoint (0, 0)
    cursor = Point2D(6.0, 0.0)
    # At 1x zoom: 6 vp px <= 12 -> snaps
    res_1x = ObjectSnapEngine.snap(
        [line], cursor, CoordinateTransform(zoom=1.0, pan_x=50.0, pan_y=30.0), settings
    )
    assert res_1x.snapped is True
    assert res_1x.snap_mode == SnapMode.ENDPOINT

    # At 4x zoom: 6 image px = 24 vp px > 12 -> endpoint is outside tolerance; nearest/perp at (6, 0) is 0px!
    res_4x = ObjectSnapEngine.snap(
        [line], cursor, CoordinateTransform(zoom=4.0, pan_x=50.0, pan_y=30.0), settings
    )
    assert res_4x.snapped is True
    assert res_4x.snap_mode == SnapMode.PERPENDICULAR

    # Deterministic tie-break on equal priority and equal distance
    tie_cands = [
        SnapCandidate(Point2D(5.0, 0.0), SnapMode.ENDPOINT, "G2", 2.0, GeometryType.POINT),
        SnapCandidate(Point2D(1.0, 0.0), SnapMode.ENDPOINT, "G1", 2.0, GeometryType.POINT),
    ]
    res_tie = SnapResolver.resolve(
        Point2D(3.0, 0.0), tie_cands, CoordinateTransform(zoom=1.0), settings
    )
    assert res_tie.geometry_id == "G1"
