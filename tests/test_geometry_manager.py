"""Unit tests for GeometryManager CRUD, hit-testing, locking, visibility, and Undo/Redo."""

from __future__ import annotations

import pytest

from core.geometry_overlay import (
    CircleGeometry,
    GeometryLockedError,
    GeometryManager,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.measurement.coordinate_transform import Point2D


def test_crud_stable_ids_and_deep_copy_safety() -> None:
    mgr = GeometryManager()
    pt = PointGeometry(geometry_id="GEO-PT1", position=Point2D(10.0, 20.0), label="P1")
    added = mgr.add_geometry(pt, select=True)
    assert added.geometry_id == "GEO-PT1"
    assert mgr.selected_ids == ["GEO-PT1"]

    # Mutating returned copy must not mutate internal state
    added.label = "MUTATED"
    fetched = mgr.get_geometry("GEO-PT1")
    assert fetched.label == "P1"

    # Duplicate ID rejected
    with pytest.raises(ValueError):
        mgr.add_geometry(PointGeometry(geometry_id="GEO-PT1", position=Point2D(0.0, 0.0)))

    assert len(mgr.list_geometries()) == 1
    mgr.delete_geometry("GEO-PT1")
    assert mgr.list_geometries() == []
    assert mgr.selected_ids == []


def test_hit_testing_and_hidden_object_behavior() -> None:
    mgr = GeometryManager()
    line = LineGeometry(geometry_id="L1", start=Point2D(0.0, 0.0), end=Point2D(100.0, 0.0))
    circle = CircleGeometry(geometry_id="C1", center=Point2D(50.0, 0.0), radius=20.0)
    mgr.add_geometry(line)
    mgr.add_geometry(circle)

    # Circle was added last (topmost)
    hit = mgr.hit_test(Point2D(70.0, 0.0), tolerance=5.0)
    assert hit is not None
    assert hit.geometry_id == "C1"

    # Vertex hit-test on line endpoint
    vhit = mgr.hit_test_vertex(Point2D(2.0, 1.0), tolerance=5.0)
    assert vhit == ("L1", 0)

    # Hidden objects cannot be selected or hit-tested
    mgr.select("C1")
    assert mgr.selected_ids == ["C1"]
    mgr.set_visibility("C1", False)
    assert mgr.selected_ids == []
    assert mgr.select("C1") is False

    # Hit-test now falls through to L1
    hit_after_hide = mgr.hit_test(Point2D(70.0, 0.0), tolerance=5.0)
    assert hit_after_hide is not None
    assert hit_after_hide.geometry_id == "L1"
    assert len(mgr.list_geometries(include_hidden=False)) == 1
    assert len(mgr.list_geometries(include_hidden=True)) == 2


def test_locked_object_behavior() -> None:
    mgr = GeometryManager()
    rect = RectangleGeometry(geometry_id="R1", origin=Point2D(10.0, 10.0), width=20.0, height=30.0)
    mgr.add_geometry(rect, select=True)
    mgr.set_locked("R1", True)

    # Locked objects remain visible and selectable
    assert mgr.get_geometry("R1").visible is True
    assert mgr.select("R1") is True

    # Editing operations must fail on locked objects
    with pytest.raises(GeometryLockedError):
        mgr.move_geometry("R1", 5.0, 5.0)
    with pytest.raises(GeometryLockedError):
        mgr.resize_geometry("R1", 2, Point2D(50.0, 60.0))
    with pytest.raises(GeometryLockedError):
        mgr.update_properties("R1", label="Blocked")

    # Unlocking restores editability
    mgr.set_locked("R1", False)
    moved = mgr.move_geometry("R1", 5.0, -5.0)
    assert isinstance(moved, RectangleGeometry)
    assert moved.origin == Point2D(15.0, 5.0)


def test_move_resize_and_property_editing() -> None:
    mgr = GeometryManager()
    pt = mgr.add_geometry(PointGeometry(geometry_id="P1", position=Point2D(1.0, 2.0)))
    line = mgr.add_geometry(LineGeometry(geometry_id="L1", start=Point2D(0.0, 0.0), end=Point2D(10.0, 0.0)))
    circle = mgr.add_geometry(CircleGeometry(geometry_id="C1", center=Point2D(20.0, 20.0), radius=5.0))
    rect = mgr.add_geometry(RectangleGeometry(geometry_id="R1", origin=Point2D(10.0, 10.0), width=20.0, height=20.0))

    # Resize circle radius via handle 1
    c_resized = mgr.resize_geometry(circle.geometry_id, 1, Point2D(35.0, 20.0))
    assert isinstance(c_resized, CircleGeometry)
    assert c_resized.radius == pytest.approx(15.0)

    # Resize rectangle bottom-right handle (2) past top-left -> normalizes origin/width/height
    r_resized = mgr.resize_geometry(rect.geometry_id, 2, Point2D(2.0, 5.0))
    assert isinstance(r_resized, RectangleGeometry)
    assert r_resized.origin == Point2D(2.0, 5.0)
    assert r_resized.width == pytest.approx(8.0)
    assert r_resized.height == pytest.approx(5.0)

    # Resize line end handle (1) and point handle (0)
    l_resized = mgr.resize_geometry(line.geometry_id, 1, Point2D(12.0, 4.0))
    assert isinstance(l_resized, LineGeometry)
    assert l_resized.end == Point2D(12.0, 4.0)

    p_resized = mgr.resize_geometry(pt.geometry_id, 0, Point2D(9.0, 9.0))
    assert isinstance(p_resized, PointGeometry)
    assert p_resized.position == Point2D(9.0, 9.0)

    # Property editing
    updated = mgr.update_properties("L1", label="Edge A", color="#FF0000", snap_provenance={"snapped": True})
    assert updated.label == "Edge A"
    assert updated.color == "#FF0000"
    assert updated.snap_provenance == {"snapped": True}


def test_undo_redo_across_all_operations_and_selection_consistency() -> None:
    mgr = GeometryManager()
    assert mgr.can_undo is False
    assert mgr.can_redo is False

    # 1. Create
    mgr.add_geometry(PointGeometry(geometry_id="P1", position=Point2D(10.0, 10.0)), select=True)
    # 2. Move
    mgr.move_geometry("P1", 5.0, 5.0)
    # 3. Property change
    mgr.update_properties("P1", label="MovedPoint", color="#00FF00")
    # 4. Lock change
    mgr.set_locked("P1", True)
    # 5. Visibility change (hides & deselects)
    mgr.set_visibility("P1", False)
    # 6. Delete
    mgr.delete_geometry("P1")
    assert mgr.list_geometries() == []

    # Undo delete -> P1 restored (hidden, locked)
    assert mgr.undo() is True
    p_restored = mgr.get_geometry("P1")
    assert p_restored.geometry_id == "P1"
    assert p_restored.visible is False
    assert p_restored.locked is True

    # Undo visibility -> visible and selected again
    assert mgr.undo() is True
    assert mgr.get_geometry("P1").visible is True
    assert mgr.selected_ids == ["P1"]

    # Undo lock
    assert mgr.undo() is True
    assert mgr.get_geometry("P1").locked is False

    # Undo property edit
    assert mgr.undo() is True
    assert mgr.get_geometry("P1").label == ""

    # Undo move
    assert mgr.undo() is True
    p_orig = mgr.get_geometry("P1")
    assert isinstance(p_orig, PointGeometry)
    assert p_orig.position == Point2D(10.0, 10.0)

    # Undo create
    assert mgr.undo() is True
    assert mgr.list_geometries() == []
    assert mgr.can_undo is False

    # Redo all the way back to deleted
    while mgr.can_redo:
        assert mgr.redo() is True
    assert mgr.list_geometries() == []
