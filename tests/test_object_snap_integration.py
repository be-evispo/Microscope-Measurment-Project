"""Integration tests for OSNAP in MicroscopeViewport & MainWindow (Phase 6.1)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from core.drafting_assistance import SnapMode, SnapSettings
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


def _make_window(tmp_path: Path) -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "settings.json")
    win = MainWindow(config_manager=cfg)
    win.resize(1200, 800)
    win.viewport.resize(600, 400)
    win.show()
    img = np.zeros((400, 600, 3), dtype=np.uint8)
    meta = ImageMetadata(width=600, height=400, filename="osnap.png")
    win.viewport.set_image(img, fit=True)
    win.geometry_controller.switch_active_image(meta)
    QApplication.processEvents()
    return win


def _vp_point(win: MainWindow, img_x: float, img_y: float) -> QPointF:
    vp = win.viewport.transform.image_to_viewport(img_x, img_y)
    return QPointF(vp.x, vp.y)


def _mouse_event(
    win: MainWindow,
    etype: QMouseEvent.Type,
    pos: QPointF,
    *,
    button: Qt.MouseButton = Qt.MouseButton.LeftButton,
    buttons: Qt.MouseButton = Qt.MouseButton.LeftButton,
) -> None:
    ev = QMouseEvent(etype, pos, pos, button, buttons, Qt.KeyboardModifier.NoModifier)
    if etype == QMouseEvent.Type.MouseButtonPress:
        win.viewport.mousePressEvent(ev)
    elif etype == QMouseEvent.Type.MouseMove:
        win.viewport.mouseMoveEvent(ev)
    elif etype == QMouseEvent.Type.MouseButtonRelease:
        win.viewport.mouseReleaseEvent(ev)
    QApplication.processEvents()


def test_osnap_creation_preview_commit_escape_and_edge_snap_compat(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        # Reference line (100, 100) -> (300, 100) and circle centered at (300, 200), r=40
        ref_line = win.geometry_controller.create_line(
            Point2D(100.0, 100.0), Point2D(300.0, 100.0), label="RefL"
        )
        ref_circ = win.geometry_controller.create_circle(
            Point2D(300.0, 200.0), 40.0, label="RefC"
        )

        # 1) Point creation snaps to Line endpoint (100, 100) when clicking 4px away
        win.viewport.set_geometry_tool(GeometryToolMode.POINT)
        near_ep = _vp_point(win, 103.0, 103.0)
        _mouse_event(win, QMouseEvent.Type.MouseMove, near_ep, buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.snap_mode == SnapMode.ENDPOINT
        assert win.viewport.active_snap_result.resolved_position == Point2D(100.0, 100.0)

        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, near_ep)
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, near_ep)
        pts = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "point"]
        assert len(pts) == 1
        assert pts[0].position == Point2D(100.0, 100.0)

        # 2) Line creation snaps start to Midpoint (200, 100) and end to Circle Center (300, 200)
        win.viewport.set_geometry_tool(GeometryToolMode.LINE)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 202.0, 102.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 202.0, 102.0))
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 298.0, 198.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.snap_mode == SnapMode.CENTER
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 298.0, 198.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 298.0, 198.0))
        lines = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "line"]
        assert len(lines) == 2
        created_line = lines[1]
        assert created_line.start == Point2D(200.0, 100.0)
        assert created_line.end == Point2D(300.0, 200.0)

        # 3) Circle & Rectangle creation + Escape cancellation clears active snap
        win.viewport.set_geometry_tool(GeometryToolMode.CIRCLE)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 301.0, 199.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 301.0, 199.0))
        ev_esc = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        win.viewport.keyPressEvent(ev_esc)
        QApplication.processEvents()
        assert win.viewport.active_snap_result is None

        win.viewport.set_geometry_tool(GeometryToolMode.RECTANGLE)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 101.0, 99.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 101.0, 99.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 299.0, 199.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 299.0, 199.0))
        rects = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "rectangle"]
        assert len(rects) == 1
        assert rects[0].origin == Point2D(100.0, 100.0)
        assert rects[0].width == pytest.approx(200.0)
        assert rects[0].height == pytest.approx(100.0)

        # 4) Disabling OSNAP preserves raw cursor placement
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.viewport.set_geometry_tool(GeometryToolMode.POINT)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 104.0, 104.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 104.0, 104.0))
        pts_after = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "point"]
        assert len(pts_after) == 2
        assert pts_after[1].position.x == pytest.approx(104.0, abs=1.5)
    finally:
        win.close()
