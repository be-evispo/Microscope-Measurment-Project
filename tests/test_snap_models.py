"""Tests for OSNAP data models (Phase 6.1)."""

from __future__ import annotations

import pytest

from core.drafting_assistance import SnapCandidate, SnapMode, SnapResult
from core.geometry_overlay.geometry_models import GeometryType
from core.measurement.coordinate_transform import Point2D


def test_snap_candidate_validation_and_immutability() -> None:
    cand = SnapCandidate(
        position=Point2D(10.0, 20.0),
        snap_mode=SnapMode.ENDPOINT,
        geometry_id="GEO-1",
        distance_px=2.5,
        source_geometry_type=GeometryType.LINE,
        metadata={"sub": "start"},
    )
    assert cand.position == Point2D(10.0, 20.0)
    assert cand.snap_mode == SnapMode.ENDPOINT
    assert cand.geometry_id == "GEO-1"
    assert cand.distance_px == 2.5

    with pytest.raises(ValueError):
        SnapCandidate(
            position=Point2D(float("nan"), 0.0),
            snap_mode=SnapMode.ENDPOINT,
            geometry_id="GEO-1",
            distance_px=1.0,
            source_geometry_type=GeometryType.POINT,
        )

    with pytest.raises(ValueError):
        SnapCandidate(
            position=Point2D(0.0, 0.0),
            snap_mode=SnapMode.ENDPOINT,
            geometry_id="GEO-1",
            distance_px=-1.0,
            source_geometry_type=GeometryType.POINT,
        )

    with pytest.raises(ValueError):
        SnapCandidate(
            position=Point2D(0.0, 0.0),
            snap_mode=SnapMode.ENDPOINT,
            geometry_id="",
            distance_px=1.0,
            source_geometry_type=GeometryType.POINT,
        )


def test_snap_result_none_and_validation() -> None:
    orig = Point2D(15.0, 25.0)
    none_res = SnapResult.none(orig)
    assert none_res.snapped is False
    assert none_res.original_position == orig
    assert none_res.resolved_position == orig
    assert none_res.snap_mode is None
    assert none_res.geometry_id is None

    with pytest.raises(ValueError):
        SnapResult(
            original_position=orig,
            resolved_position=orig,
            snap_mode=None,
            geometry_id="GEO-1",
            distance_viewport_px=1.0,
            snapped=True,
        )
