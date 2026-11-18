"""Interactive mouse, keyboard, selection, editing, and UI tests for Geometry Overlays (Phase 5B.2)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType
from core.geometry_overlay import (
    CircleGeometry,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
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


def _mouse_press(win: MainWindow, pos: QPointF, button: Qt.MouseButton = Qt.MouseButton.LeftButton) -> None:
    ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        pos,
        pos,
        button,
        button,
        Qt.KeyboardModifier.NoModifier,
    )
    win.viewport.mousePressEvent(ev)


def _mouse_move(win: MainWindow, pos: QPointF, buttons: Qt.MouseButton = Qt.MouseButton.LeftButton) -> None:
    ev = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        pos,
        pos,
        Qt.MouseButton.NoButton,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )
    win.viewport.mouseMoveEvent(ev)


def _mouse_release(win: MainWindow, pos: QPointF, button: Qt.MouseButton = Qt.MouseButton.LeftButton) -> None:
    ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        pos,
        pos,
        button,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    win.viewport.mouseReleaseEvent(ev)


def _key_press(win: MainWindow, key: Qt.Key) -> None:
    ev = QKeyEvent(QKeyEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
    win.viewport.keyPressEvent(ev)


def _new_window(tmp_path: Path, name: str = "cfg.json") -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / name)
    win = MainWindow(config_manager=cfg)
    win.resize(900, 700)
    win.viewport.resize(500, 400)
    win.viewport.set_image(np.zeros((400, 400, 3), dtype=np.uint8), fit=True)
    return win


# ---------------------------------------------------------------------------
# Drawing: Point, Line, Circle, Rectangle (all 4 directions), Preview & Cancel
# ---------------------------------------------------------------------------


def test_interactive_drawing_all_primitives_and_escape_cancel(tmp_path: Path) -> None:
    win = _new_window(tmp_path, "draw.json")

    # 1. Point (single click)
    win.viewport.set_geometry_tool(GeometryToolMode.POINT)
    assert win.left_toolbar._geometry_buttons[GeometryToolMode.POINT].isChecked()
    assert win.menu_bar._geometry_actions[GeometryToolMode.POINT].isChecked()
    _mouse_press(win, _vp_point(win, 50.0, 60.0))
    _mouse_release(win, _vp_point(win, 50.0, 60.0))
    geoms = win.geometry_controller.list_geometries()
    assert len(geoms) == 1 and isinstance(geoms[0], PointGeometry)
    assert geoms[0].position.x == pytest.approx(50.0, abs=1.0)
    assert geoms[0].position.y == pytest.approx(60.0, abs=1.0)

    # 2. Line (2-click) + preview check
    win.viewport.set_geometry_tool(GeometryToolMode.LINE)
    _mouse_press(win, _vp_point(win, 20.0, 20.0))
    _mouse_release(win, _vp_point(win, 20.0, 20.0))
    _mouse_move(win, _vp_point(win, 120.0, 20.0), Qt.MouseButton.NoButton)
    assert len(win.geometry_controller.list_geometries()) == 1  # preview not committed yet
    assert len(win.viewport._geometry_draft_points) == 1
    _mouse_press(win, _vp_point(win, 120.0, 20.0))
    _mouse_release(win, _vp_point(win, 120.0, 20.0))
    assert len(win.geometry_controller.list_geometries()) == 2
    assert isinstance(win.geometry_controller.list_geometries()[1], LineGeometry)
    assert win.viewport._geometry_draft_points == []

    # 3. Circle (center + radius point)
    win.viewport.set_geometry_tool(GeometryToolMode.CIRCLE)
    _mouse_press(win, _vp_point(win, 200.0, 200.0))
    _mouse_release(win, _vp_point(win, 200.0, 200.0))
    _mouse_press(win, _vp_point(win, 230.0, 200.0))
    _mouse_release(win, _vp_point(win, 230.0, 200.0))
    c_geom = win.geometry_controller.list_geometries()[2]
    assert isinstance(c_geom, CircleGeometry)
    assert c_geom.radius == pytest.approx(30.0, abs=1.5)

    # 4. Rectangle in all 4 directions (SE, NW, NE, SW) via click-drag-release
    win.viewport.set_geometry_tool(GeometryToolMode.RECTANGLE)
    for (x0, y0), (x1, y1) in [
        ((10.0, 10.0), (50.0, 40.0)),   # SE
        ((90.0, 80.0), (60.0, 50.0)),   # NW
        ((10.0, 90.0), (50.0, 60.0)),   # NE
        ((90.0, 10.0), (60.0, 40.0)),   # SW
    ]:
        _mouse_press(win, _vp_point(win, x0, y0))
        _mouse_move(win, _vp_point(win, x1, y1))
        _mouse_release(win, _vp_point(win, x1, y1))
        rect = win.geometry_controller.list_geometries()[-1]
        assert isinstance(rect, RectangleGeometry)
        assert rect.origin.x == pytest.approx(min(x0, x1), abs=1.5)
        assert rect.origin.y == pytest.approx(min(y0, y1), abs=1.5)
        assert rect.width == pytest.approx(abs(x1 - x0), abs=1.5)
        assert rect.height == pytest.approx(abs(y1 - y0), abs=1.5)

    # 5. Escape cancels active draft without committing
    count_before = len(win.geometry_controller.list_geometries())
    _mouse_press(win, _vp_point(win, 10.0, 10.0))
    _mouse_release(win, _vp_point(win, 10.0, 10.0))
    assert len(win.viewport._geometry_draft_points) == 1
    _key_press(win, Qt.Key.Key_Escape)
    assert win.viewport._geometry_draft_points == []
    assert len(win.geometry_controller.list_geometries()) == count_before
    win.close()


# ---------------------------------------------------------------------------
# Selection, Movement, Resizing, Locking, Hidden, Undo/Redo, Cancellation
# ---------------------------------------------------------------------------


def test_selection_move_resize_lock_hidden_and_single_undo(tmp_path: Path) -> None:
    win = _new_window(tmp_path, "edit.json")
    rect_bg = win.geometry_controller.create_rectangle(Point2D(20.0, 20.0), 100.0, 80.0, label="Bg")
    line_top = win.geometry_controller.create_line(Point2D(30.0, 60.0), Point2D(110.0, 60.0), label="Top")
    hidden_pt = win.geometry_controller.create_point(Point2D(250.0, 250.0), label="Hidden")
    win.geometry_controller.set_visibility(hidden_pt.geometry_id, False)

    win.viewport.set_geometry_tool(GeometryToolMode.SELECT)

    # Overlapping selection picks topmost (line_top)
    _mouse_press(win, _vp_point(win, 70.0, 60.0))
    _mouse_release(win, _vp_point(win, 70.0, 60.0))
    assert win.geometry_controller.selected_ids == [line_top.geometry_id]

    # Hidden object cannot be selected
    _mouse_press(win, _vp_point(win, 250.0, 250.0))
    _mouse_release(win, _vp_point(win, 250.0, 250.0))
    assert win.geometry_controller.selected_ids == []

    # Drag body of rect_bg (interior point away from corner handles) by (+20, +15) -> 1 undoable operation
    _mouse_press(win, _vp_point(win, 60.0, 80.0))
    _mouse_move(win, _vp_point(win, 70.0, 87.0))
    _mouse_move(win, _vp_point(win, 80.0, 95.0))
    _mouse_release(win, _vp_point(win, 80.0, 95.0))
    moved_rect = win.geometry_controller.get_geometry(rect_bg.geometry_id)
    assert isinstance(moved_rect, RectangleGeometry)
    assert moved_rect.origin.x == pytest.approx(40.0, abs=1.5)
    assert moved_rect.origin.y == pytest.approx(35.0, abs=1.5)

    # One undo restores original position completely
    assert win.geometry_controller.undo() is True
    undone_rect = win.geometry_controller.get_geometry(rect_bg.geometry_id)
    assert isinstance(undone_rect, RectangleGeometry)
    assert undone_rect.origin == Point2D(20.0, 20.0)

    # Resize line_top end handle (handle 1 at 110, 60) -> preserves ID & label
    _mouse_press(win, _vp_point(win, 110.0, 60.0))
    _mouse_move(win, _vp_point(win, 150.0, 60.0))
    _mouse_release(win, _vp_point(win, 150.0, 60.0))
    resized_line = win.geometry_controller.get_geometry(line_top.geometry_id)
    assert isinstance(resized_line, LineGeometry)
    assert resized_line.geometry_id == line_top.geometry_id
    assert resized_line.label == "Top"
    assert resized_line.end.x == pytest.approx(150.0, abs=1.5)

    # Cancel mid-drag with Escape restores original state without adding undo entry
    _mouse_press(win, _vp_point(win, 150.0, 60.0))
    _mouse_move(win, _vp_point(win, 220.0, 60.0))
    _key_press(win, Qt.Key.Key_Escape)
    after_cancel = win.geometry_controller.get_geometry(line_top.geometry_id)
    assert isinstance(after_cancel, LineGeometry)
    assert after_cancel.end.x == pytest.approx(150.0, abs=1.5)

    # Locked object remains selectable, but drag does not modify it
    win.geometry_controller.set_locked(rect_bg.geometry_id, True)
    _mouse_press(win, _vp_point(win, 60.0, 80.0))
    _mouse_move(win, _vp_point(win, 100.0, 120.0))
    _mouse_release(win, _vp_point(win, 100.0, 120.0))
    assert win.geometry_controller.selected_ids == [rect_bg.geometry_id]
    locked_rect = win.geometry_controller.get_geometry(rect_bg.geometry_id)
    assert isinstance(locked_rect, RectangleGeometry)
    assert locked_rect.origin == Point2D(20.0, 20.0)
    win.close()


# ---------------------------------------------------------------------------
# Snapping & Mode Exclusivity / Measurement Regression
# ---------------------------------------------------------------------------


def test_snapping_and_measurement_mode_exclusivity(tmp_path: Path) -> None:
    win = _new_window(tmp_path, "snap.json")
    arr = np.zeros((200, 200, 3), dtype=np.uint8)
    arr[:, 100:] = 255
    meta = ImageMetadata(image_id="IMG-SNAP-UI", filename="snap.png", width=200, height=200)
    win.image_manager.set_source_image(arr, meta)
    win.viewport.set_image(arr, fit=True)
    win.geometry_controller.switch_active_image(meta, save_pending=False)

    # Enable Edge Snapping -> point snaps to edge ~99.5 and records provenance
    win.edge_snap_controller.measurement_config.enabled = True
    win.edge_snap_controller.measurement_config.min_confidence = 0.2
    win.viewport.set_geometry_tool(GeometryToolMode.POINT)
    _mouse_press(win, _vp_point(win, 98.0, 100.0))
    _mouse_release(win, _vp_point(win, 98.0, 100.0))
    snapped_pt = win.geometry_controller.list_geometries()[-1]
    assert isinstance(snapped_pt, PointGeometry)
    assert snapped_pt.snap_provenance.get("snapped") is True
    assert abs(snapped_pt.position.x - 99.5) < 1.5

    # Disable Edge Snapping -> raw coordinates used
    win.edge_snap_controller.measurement_config.enabled = False
    _mouse_press(win, _vp_point(win, 98.0, 120.0))
    _mouse_release(win, _vp_point(win, 98.0, 120.0))
    raw_pt = win.geometry_controller.list_geometries()[-1]
    assert isinstance(raw_pt, PointGeometry)
    assert raw_pt.snap_provenance.get("snapped") is False

    # Activating a measurement drawing tool deactivates geometry mode cleanly
    win.viewport.set_active_tool(MeasurementToolType.DISTANCE)
    assert win.viewport.geometry_tool == GeometryToolMode.NONE
    assert not any(b.isChecked() for b in win.left_toolbar._geometry_buttons.values())

    # Existing measurement tool still creates measurement in MeasurementEngine
    _mouse_press(win, _vp_point(win, 20.0, 20.0))
    _mouse_release(win, _vp_point(win, 20.0, 20.0))
    _mouse_press(win, _vp_point(win, 60.0, 20.0))
    _mouse_release(win, _vp_point(win, 60.0, 20.0))
    assert len(win.measurement_engine.records) == 1
    win.close()
