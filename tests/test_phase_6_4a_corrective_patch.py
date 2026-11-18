"""Regression tests for Phase 6.4A: Precision Interaction Corrective Patch (Tasks 1–6)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from core.drafting_assistance import (
    OrthoSettings,
    SnapMode,
    SnapSettings,
    TrackingSettings,
    WinningConstraint,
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


def _make_window(tmp_path: Path, name: str = "settings.json") -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / name)
    cfg.load()
    win = MainWindow(config_manager=cfg)
    win.resize(1200, 800)
    win.viewport.resize(600, 400)
    win.show()
    img = np.zeros((400, 600, 3), dtype=np.uint8)
    meta = ImageMetadata(width=600, height=400, filename="patch64a.png")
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


# ---------------------------------------------------------------------------
# Task 1: Preserve Floating-Point Cursor Coordinates
# ---------------------------------------------------------------------------


def test_task1_floating_point_cursor_consistency_at_high_zoom(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        win.viewport.transform.set_transform(zoom=10.0, pan_x=25.0, pan_y=15.0)
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        win.viewport.set_geometry_tool(GeometryToolMode.LINE)

        # Click p0 at exact image (50.0, 50.0)
        p0_vp = _vp_point(win, 50.0, 50.0)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, p0_vp)
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, p0_vp)

        # Move to fractional viewport coordinate QPointF(333.4, 520.6) -> image x = (333.4 - 25.0)/10 = 30.84
        frac_vp = QPointF(333.4, 520.6)
        _mouse_event(win, QMouseEvent.Type.MouseMove, frac_vp, buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_ortho_result is not None
        preview_pt = win.viewport.active_ortho_result.constrained_position

        # Commit at the exact same fractional viewport position
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, frac_vp)
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, frac_vp)
        line = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "line"][0]
        assert line.end.x == pytest.approx(preview_pt.x, abs=1e-9)
        assert line.end.y == pytest.approx(preview_pt.y, abs=1e-9)
        assert line.end.x == pytest.approx(30.84, abs=1e-9)
    finally:
        win.close()


# ---------------------------------------------------------------------------
# Task 2 & Task 3: Constraint vs. Raster Edge Snap & Two-Point State Preservation
# ---------------------------------------------------------------------------


def test_task2_and_task3_edge_snap_respects_constraints_and_two_point_drag(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        ref_a = win.geometry_controller.create_point(Point2D(100.0, 100.0), label="A")
        ref_b = win.geometry_controller.create_point(Point2D(220.0, 160.0), label="B")
        geoms = win.geometry_controller.list_geometries()
        img_id = win.geometry_controller.active_image.image_id

        # Simulate active Raster Edge Snap that shifts any point by (+7.0, +9.0)
        def _fake_edge_snap(pt: Point2D) -> tuple[Point2D, dict]:
            return Point2D(pt.x + 7.0, pt.y + 9.0), {"snapped": True, "method": "mock_edge"}

        with (
            patch.object(win.geometry_controller, "is_edge_snap_enabled", return_value=True),
            patch.object(win.geometry_controller, "_raw_edge_snap_point", side_effect=_fake_edge_snap),
        ):
            # 1) OSNAP cannot be overridden by Edge Snap, while raw p1 in click-drag-release IS refined
            #    and p0's OSNAP state is preserved (Task 3)!
            win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=8.0))
            win.viewport.set_ortho_settings(OrthoSettings(enabled=False))
            win.viewport.set_geometry_tool(GeometryToolMode.LINE)

            p0_vp = _vp_point(win, 101.0, 101.0)  # snaps via OSNAP to (100, 100)
            p1_vp = _vp_point(win, 300.0, 250.0)  # raw cursor in free space
            _mouse_event(win, QMouseEvent.Type.MouseButtonPress, p0_vp)
            _mouse_event(win, QMouseEvent.Type.MouseMove, p1_vp)
            _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, p1_vp)

            assert win.viewport.last_commit_used_osnap is True
            lines = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "line"]
            assert len(lines) == 1
            # p0 stayed at exact OSNAP (100, 100); p1 was refined by Edge Snap to (307, 259)
            assert lines[0].start == Point2D(100.0, 100.0)
            assert lines[0].end.x == pytest.approx(307.0)
            assert lines[0].end.y == pytest.approx(259.0)

            # 2) Ortho: Edge Snap cannot violate horizontal axis alignment (y stays 100.0, x refines to 307.0)
            win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
            _mouse_event(win, QMouseEvent.Type.MouseButtonPress, p0_vp)
            _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, p0_vp)
            p1_ortho_vp = _vp_point(win, 300.0, 105.0)
            _mouse_event(win, QMouseEvent.Type.MouseButtonPress, p1_ortho_vp)
            _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, p1_ortho_vp)
            lines = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "line"]
            assert lines[1].start == Point2D(100.0, 100.0)
            assert lines[1].end.x == pytest.approx(307.0)
            assert lines[1].end.y == pytest.approx(100.0)

            # 3) OST Intersection: cannot be overridden by Edge Snap
            # 4) OST Guide: cannot violate guide alignment
            win.viewport.set_osnap_settings(SnapSettings(enabled=False))
            win.viewport.set_tracking_settings(TrackingSettings(enabled=True, tracking_tolerance_px=8.0))
            win.viewport.set_geometry_tool(GeometryToolMode.POINT)
            win.viewport.tracking_manager.acquire_now(
                geoms, Point2D(100.0, 100.0), win.viewport.transform, win.viewport.tracking_settings, image_id=img_id
            )
            win.viewport.tracking_manager.acquire_now(
                geoms, Point2D(220.0, 160.0), win.viewport.transform, win.viewport.tracking_settings, image_id=img_id
            )
            # Click at virtual intersection (100, 160) -> Edge Snap cannot override either coordinate
            int_vp = _vp_point(win, 101.0, 159.0)
            _mouse_event(win, QMouseEvent.Type.MouseButtonPress, int_vp)
            _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, int_vp)
            pts = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "point"]
            assert pts[-1].position == Point2D(100.0, 160.0)

            # Re-acquire (100, 100) and click along horizontal OST guide at (180, 101)
            win.viewport.tracking_manager.acquire_now(
                geoms, Point2D(100.0, 100.0), win.viewport.transform, win.viewport.tracking_settings, image_id=img_id
            )
            guide_vp = _vp_point(win, 180.0, 101.0)
            _mouse_event(win, QMouseEvent.Type.MouseButtonPress, guide_vp)
            _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, guide_vp)
            pts = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "point"]
            # Guide y=100.0 is preserved while x is refined by Edge Snap (180 + 7 = 187.0)
            assert pts[-1].position.x == pytest.approx(187.0)
            assert pts[-1].position.y == pytest.approx(100.0)
    finally:
        win.close()


# ---------------------------------------------------------------------------
# Task 4: Timer-Driven OST Dwell Acquisition
# ---------------------------------------------------------------------------


def test_task4_timer_driven_ost_dwell_and_lifecycle_guards(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        p1 = win.geometry_controller.create_point(Point2D(100.0, 100.0), label="P1")
        p2 = win.geometry_controller.create_point(Point2D(200.0, 100.0), label="P2")
        win.viewport.set_tracking_settings(TrackingSettings(enabled=True, dwell_ms=200))
        win.viewport.set_geometry_tool(GeometryToolMode.POINT)

        # 1) Stationary cursor: single mouseMoveEvent starts timer; timeout acquires without second move
        _mouse_event(
            win,
            QMouseEvent.Type.MouseMove,
            _vp_point(win, 101.0, 100.0),
            buttons=Qt.MouseButton.NoButton,
        )
        assert win.viewport._ost_dwell_timer.isActive() is True
        assert len(win.viewport.tracking_manager.references) == 0
        win.viewport._ost_dwell_timer.stop()
        win.viewport._on_ost_dwell_timeout()
        assert len(win.viewport.tracking_manager.references) == 1
        assert win.viewport.tracking_manager.references[0].geometry_id == p1.geometry_id

        # 2) Candidate change before timeout switches pending target to P2
        win.viewport.tracking_manager.clear()
        _mouse_event(
            win,
            QMouseEvent.Type.MouseMove,
            _vp_point(win, 101.0, 100.0),
            buttons=Qt.MouseButton.NoButton,
        )
        _mouse_event(
            win,
            QMouseEvent.Type.MouseMove,
            _vp_point(win, 201.0, 100.0),
            buttons=Qt.MouseButton.NoButton,
        )
        win.viewport._ost_dwell_timer.stop()
        win.viewport._on_ost_dwell_timeout()
        assert len(win.viewport.tracking_manager.references) == 1
        assert win.viewport.tracking_manager.references[0].geometry_id == p2.geometry_id

        # 3) Candidate deletion before timeout prevents stale acquisition
        win.viewport.tracking_manager.clear()
        _mouse_event(
            win,
            QMouseEvent.Type.MouseMove,
            _vp_point(win, 201.0, 100.0),
            buttons=Qt.MouseButton.NoButton,
        )
        win.geometry_controller.delete_geometry(p2.geometry_id)
        win.viewport._ost_dwell_timer.stop()
        win.viewport._on_ost_dwell_timeout()
        assert len(win.viewport.tracking_manager.references) == 0

        # 4) Disabling OST or switching tool before timeout stops timer and acquires nothing
        _mouse_event(
            win,
            QMouseEvent.Type.MouseMove,
            _vp_point(win, 101.0, 100.0),
            buttons=Qt.MouseButton.NoButton,
        )
        assert win.viewport._ost_dwell_timer.isActive() is True
        win.viewport.set_tracking_settings(TrackingSettings(enabled=False))
        assert win.viewport._ost_dwell_timer.isActive() is False
        win.viewport._on_ost_dwell_timeout()
        assert len(win.viewport.tracking_manager.references) == 0

        win.viewport.set_tracking_settings(TrackingSettings(enabled=True, dwell_ms=200))
        _mouse_event(
            win,
            QMouseEvent.Type.MouseMove,
            _vp_point(win, 101.0, 100.0),
            buttons=Qt.MouseButton.NoButton,
        )
        assert win.viewport._ost_dwell_timer.isActive() is True
        win.viewport.set_geometry_tool(GeometryToolMode.SELECT)
        assert win.viewport._ost_dwell_timer.isActive() is False
    finally:
        win.close()


# ---------------------------------------------------------------------------
# Task 5 & Task 6: Cancellation, Cursor Restoration & Commit-Only Audit
# ---------------------------------------------------------------------------


def test_task5_and_task6_cancellation_cursors_and_commit_audit(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        win.geometry_controller.create_point(Point2D(100.0, 100.0), label="Ref")
        geoms = win.geometry_controller.list_geometries()
        img_id = win.geometry_controller.active_image.image_id

        win.viewport.set_tracking_settings(TrackingSettings(enabled=True))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        win.viewport.set_geometry_tool(GeometryToolMode.LINE)
        win.viewport.clear_commit_audit_log()

        # Acquire OST reference with no draft p0 yet, then Right-Click cancel -> clears OST & keeps CrossCursor
        win.viewport.tracking_manager.acquire_now(
            geoms, Point2D(100.0, 100.0), win.viewport.transform, win.viewport.tracking_settings, image_id=img_id
        )
        assert len(win.viewport.tracking_manager.references) == 1
        _mouse_event(
            win,
            QMouseEvent.Type.MouseButtonPress,
            _vp_point(win, 150.0, 150.0),
            button=Qt.MouseButton.RightButton,
            buttons=Qt.MouseButton.RightButton,
        )
        assert len(win.viewport.tracking_manager.references) == 0
        assert win.viewport.cursor().shape() == Qt.CursorShape.CrossCursor
        assert win.viewport.tracking_settings.enabled is True
        assert win.viewport.ortho_settings.enabled is True
        assert len(win.viewport.commit_audit_log) == 0

        # Start Line draft p0, then Escape cancel -> keeps CrossCursor, records 0 commit audits
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 101.0, 101.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 101.0, 101.0))
        win.viewport.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        QApplication.processEvents()
        assert win.viewport.cursor().shape() == Qt.CursorShape.CrossCursor
        assert len(win.viewport.commit_audit_log) == 0

        # SELECT mode uses ArrowCursor
        win.viewport.set_geometry_tool(GeometryToolMode.SELECT)
        assert win.viewport.cursor().shape() == Qt.CursorShape.ArrowCursor

        # Commit a Line (p0 via OSNAP, p1 via Ortho) -> records exactly 1 commit audit record per committed geometry
        win.viewport.set_geometry_tool(GeometryToolMode.LINE)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 102.0, 101.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 102.0, 101.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 240.0, 112.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 240.0, 112.0))

        audits = win.viewport.commit_audit_log
        assert len(audits) == 1
        assert audits[0].start_winning_constraint == WinningConstraint.OSNAP
        assert audits[0].start_resolved_img == Point2D(100.0, 100.0)
        assert audits[0].active_geometry_tool == "line"
        assert audits[0].winning_constraint == WinningConstraint.ORTHO
        assert audits[0].resolved_img.y == pytest.approx(100.0)
        assert audits[0].committed_geometry_id is not None
        assert win.viewport.last_commit_audit == audits[0]
    finally:
        win.close()
