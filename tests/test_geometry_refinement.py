"""Focused tests for Phase 5C.3.3 — Interaction Refinement, Validation, and Project Integration."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from core.geometry_overlay import (
    CircleGeometry,
    GeometryDimensionDefinition,
    GeometryDimensionType,
    GeometryManager,
    LineGeometry,
    PointGeometry,
    compatible_dimension_types,
    validate_dimension_compatibility,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from database.database import DatabaseSessionManager
from features.geometry import GeometryController
from ui.geometry_overlay_renderer import GeometryToolMode
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _vp_point(win: MainWindow, img_x: float, img_y: float) -> QPointF:
    vp = win.viewport.transform.image_to_viewport(img_x, img_y)
    return QPointF(vp.x, vp.y)


def _mouse_press(win: MainWindow, pos: QPointF) -> None:
    ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        pos,
        pos,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    win.viewport.mousePressEvent(ev)


def _mouse_release(win: MainWindow, pos: QPointF) -> None:
    ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        pos,
        pos,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    win.viewport.mouseReleaseEvent(ev)


def _key_press(win: MainWindow, key: Qt.Key) -> None:
    ev = QKeyEvent(QKeyEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
    win.viewport.keyPressEvent(ev)


def _new_window(tmp_path: Path, name: str = "ref.json") -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / name)
    win = MainWindow(config_manager=cfg)
    win.resize(1024, 720)
    win.viewport.resize(500, 400)
    return win


# ---------------------------------------------------------------------------
# A1 & A2: Point+Line / Line+Point Normalization & Duplicate Prevention
# ---------------------------------------------------------------------------


def test_point_line_order_normalization_and_duplicate_prevention(tmp_path: Path) -> None:
    _ensure_qapp()
    ctrl = GeometryController()
    pt = ctrl.create_point(Point2D(5.0, 12.0), label="P")
    line = ctrl.create_line(Point2D(0.0, 0.0), Point2D(10.0, 0.0), label="L")

    # Both (Point, Line) and (Line, Point) orders expose POINT_TO_LINE_DISTANCE
    assert GeometryDimensionType.POINT_TO_LINE_DISTANCE in compatible_dimension_types([pt, line])
    assert GeometryDimensionType.POINT_TO_LINE_DISTANCE in compatible_dimension_types([line, pt])
    assert validate_dimension_compatibility(GeometryDimensionType.POINT_TO_LINE_DISTANCE, [pt, line])[0]
    assert validate_dimension_compatibility(GeometryDimensionType.POINT_TO_LINE_DISTANCE, [line, pt])[0]

    # calculate_dimension works in either order
    d1 = ctrl.calculate_dimension(GeometryDimensionType.POINT_TO_LINE_DISTANCE, [pt.geometry_id, line.geometry_id])
    d2 = ctrl.calculate_dimension(GeometryDimensionType.POINT_TO_LINE_DISTANCE, [line.geometry_id, pt.geometry_id])
    assert d1.pixel_value == pytest.approx(12.0)
    assert d2.pixel_value == pytest.approx(12.0)

    # create_dimension_definition accepts (line, pt) and normalizes to (pt, line)
    defn_p2l = ctrl.create_dimension_definition(
        GeometryDimensionType.POINT_TO_LINE_DISTANCE,
        (line.geometry_id, pt.geometry_id),
        label="P2L",
    )
    assert defn_p2l.source_geometry_ids == (pt.geometry_id, line.geometry_id)

    # Duplicate P2L rejected
    with pytest.raises(ValueError, match="Duplicate"):
        ctrl.create_dimension_definition(
            GeometryDimensionType.POINT_TO_LINE_DISTANCE,
            (pt.geometry_id, line.geometry_id),
        )

    # Symmetric types: same order & reversed order rejected, while different types on same pair allowed
    c1 = ctrl.create_circle(Point2D(0.0, 0.0), 5.0)
    c2 = ctrl.create_circle(Point2D(20.0, 0.0), 3.0)
    ctrl.create_dimension_definition(GeometryDimensionType.CIRCLE_CENTER_DISTANCE, (c1.geometry_id, c2.geometry_id))
    ctrl.create_dimension_definition(GeometryDimensionType.CIRCLE_EDGE_CLEARANCE, (c1.geometry_id, c2.geometry_id))

    with pytest.raises(ValueError, match="Duplicate"):
        ctrl.create_dimension_definition(
            GeometryDimensionType.CIRCLE_CENTER_DISTANCE, (c1.geometry_id, c2.geometry_id)
        )
    with pytest.raises(ValueError, match="Duplicate"):
        ctrl.create_dimension_definition(
            GeometryDimensionType.CIRCLE_EDGE_CLEARANCE, (c2.geometry_id, c1.geometry_id)
        )


# ---------------------------------------------------------------------------
# B1 & B2: No-Op Property & Dimension Definition Updates
# ---------------------------------------------------------------------------


def test_noop_property_and_dimension_updates_preserve_undo_and_clean_state(tmp_path: Path) -> None:
    win = _new_window(tmp_path, "noop.json")
    db = DatabaseSessionManager(tmp_path / "noop.db")
    ctrl = GeometryController(db_manager=db)
    ctrl.switch_active_image(ImageMetadata(image_id="IMG-NOOP", filename="n.png", width=400, height=400))

    c1 = ctrl.create_circle(Point2D(10.0, 10.0), 5.0, label="C1", select=True)
    c2 = ctrl.create_circle(Point2D(40.0, 10.0), 5.0, label="C2")
    defn = ctrl.create_dimension_definition(
        GeometryDimensionType.CIRCLE_CENTER_DISTANCE, (c1.geometry_id, c2.geometry_id), label="D1"
    )
    assert ctrl.save_active_geometry() is True
    assert ctrl.has_unsaved_changes() is False

    undo_depth_before = len(ctrl.manager._undo_stack)
    updated_at_before = defn.updated_at

    # No-op property update -> no undo push, still clean
    ctrl.update_properties(c1.geometry_id, label="C1", color=c1.color)
    assert len(ctrl.manager._undo_stack) == undo_depth_before
    assert ctrl.has_unsaved_changes() is False

    # No-op dimension definition update -> no timestamp change, no undo push, still clean
    after_dim = ctrl.update_dimension_definition(defn.definition_id, label="D1", visible=True)
    assert after_dim.updated_at == updated_at_before
    assert len(ctrl.manager._undo_stack) == undo_depth_before
    assert ctrl.has_unsaved_changes() is False

    # Inspector blur without text change does not emit property_update_requested
    win.geometry_inspector.refresh_properties([c1])
    emitted = []
    win.geometry_inspector.property_update_requested.connect(lambda *a: emitted.append(a))
    win.geometry_inspector._on_name_editing_finished()
    assert emitted == []

    db.close()
    win.close()


# ---------------------------------------------------------------------------
# C1 & C2: Multi-Selection Delete & Circle Edge-Snap Correction
# ---------------------------------------------------------------------------


def test_multi_selection_delete_with_lock_preservation_and_single_undo(tmp_path: Path) -> None:
    win = _new_window(tmp_path, "multidel.json")
    win.viewport.set_image(np.zeros((400, 400, 3), dtype=np.uint8), fit=True)

    p1 = win.geometry_controller.create_point(Point2D(20.0, 20.0), label="P1")
    p2 = win.geometry_controller.create_point(Point2D(40.0, 40.0), label="P2")
    p_locked = win.geometry_controller.create_point(Point2D(60.0, 60.0), label="PLocked")
    win.geometry_controller.set_locked(p_locked.geometry_id, True)

    win.geometry_controller.select_geometry(p1.geometry_id, multi=False)
    win.geometry_controller.select_geometry(p2.geometry_id, multi=True)
    win.geometry_controller.select_geometry(p_locked.geometry_id, multi=True)
    win.viewport.set_geometry_tool(GeometryToolMode.SELECT)

    _key_press(win, Qt.Key.Key_Delete)

    remaining_ids = [g.geometry_id for g in win.geometry_controller.list_geometries()]
    assert remaining_ids == [p_locked.geometry_id]
    assert win.geometry_controller.selected_ids == [p_locked.geometry_id]

    # Single Undo restores both deleted objects
    assert win.geometry_controller.undo() is True
    restored_ids = {g.geometry_id for g in win.geometry_controller.list_geometries()}
    assert restored_ids == {p1.geometry_id, p2.geometry_id, p_locked.geometry_id}
    win.close()


def test_circle_snaps_radius_edge_point_only_preserving_clicked_center(tmp_path: Path) -> None:
    win = _new_window(tmp_path, "circlesnap.json")
    arr = np.zeros((200, 200, 3), dtype=np.uint8)
    # Sharp vertical edge at x = 150, and another edge near center x = 102
    arr[:, 102:150] = 255
    meta = ImageMetadata(image_id="IMG-CSNAP", filename="csnap.png", width=200, height=200)
    win.image_manager.set_source_image(arr, meta)
    win.viewport.set_image(arr, fit=True)
    win.geometry_controller.switch_active_image(meta, save_pending=False)

    win.edge_snap_controller.measurement_config.enabled = True
    win.edge_snap_controller.measurement_config.min_confidence = 0.2
    win.viewport.set_geometry_tool(GeometryToolMode.CIRCLE)

    # Click center at (100, 100) near edge x=102, and radius edge point at (148, 100) near edge x=150
    _mouse_press(win, _vp_point(win, 100.0, 100.0))
    _mouse_release(win, _vp_point(win, 100.0, 100.0))
    _mouse_press(win, _vp_point(win, 148.0, 100.0))
    _mouse_release(win, _vp_point(win, 148.0, 100.0))

    circle = win.geometry_controller.list_geometries()[-1]
    assert isinstance(circle, CircleGeometry)
    # Center must stay at clicked (100, 100) — NOT snapped to x=102!
    assert circle.center.x == pytest.approx(100.0, abs=0.8)
    assert circle.center.y == pytest.approx(100.0, abs=0.8)
    # Radius point snapped toward x=149.5 -> radius ~ 49.5 (not 48.0)
    assert circle.snap_provenance.get("snapped") is True
    assert circle.radius > 48.8
    win.close()


# ---------------------------------------------------------------------------
# D: Project Save/Load Integration, Legacy Compatibility & Failure Safety
# ---------------------------------------------------------------------------


def test_project_save_load_roundtrip_legacy_and_failure_safety(tmp_path: Path) -> None:
    img_path = tmp_path / "specimen.png"
    cv2.imwrite(str(img_path), np.full((240, 320, 3), 80, dtype=np.uint8))

    win = _new_window(tmp_path, "proj_geom.json")
    assert win.image_controller.open_image_from_path(img_path) is True

    c1 = win.geometry_controller.create_circle(Point2D(80.0, 80.0), 20.0, label="PadA")
    c2 = win.geometry_controller.create_circle(Point2D(180.0, 80.0), 15.0, label="PadB")
    defn = win.geometry_controller.create_dimension_definition(
        GeometryDimensionType.CIRCLE_EDGE_CLEARANCE,
        (c1.geometry_id, c2.geometry_id),
        label="PadGap",
    )

    # Save project -> persists geometries & dimension definitions atomically
    summary = win.project_controller.create_project("PCB Lot 1", save_current_workspace=True)
    assert win.geometry_controller.has_unsaved_changes() is False

    # Create legacy project with NO geometry
    legacy_summary = win.project_controller.project_repo.create_project("Legacy Project")
    assert win.project_controller.load_project(legacy_summary.project_id) is True
    assert win.geometry_controller.list_geometries() == []
    assert win.geometry_controller.list_dimension_definitions() == []

    # Reload PCB Lot 1 -> restores geometries & dimension definitions
    assert win.project_controller.load_project(summary.project_id) is True
    restored_geoms = win.geometry_controller.list_geometries()
    restored_defs = win.geometry_controller.list_dimension_definitions()
    assert {g.geometry_id for g in restored_geoms} == {c1.geometry_id, c2.geometry_id}
    assert len(restored_defs) == 1
    assert restored_defs[0].definition_id == defn.definition_id
    assert restored_defs[0].label == "PadGap"

    # Project save failure preserves dirty geometry state
    win.geometry_controller.move_geometry(c1.geometry_id, 5.0, 5.0)
    assert win.geometry_controller.has_unsaved_changes() is True
    assert win.geometry_controller.geometry_repo is not None
    with patch.object(
        win.geometry_controller.geometry_repo,
        "replace_image_geometry_state",
        side_effect=RuntimeError("Write error"),
    ):
        win.project_controller.save_workspace_to_project(summary.project_id)
    assert win.geometry_controller.has_unsaved_changes() is True
    win.close()
