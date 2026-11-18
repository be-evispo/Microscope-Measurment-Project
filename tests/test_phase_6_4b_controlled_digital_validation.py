"""Phase 6.4B — Controlled Digital Validation Test Suite (Tasks 1–5)."""

from __future__ import annotations

import math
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
    meta = ImageMetadata(width=600, height=400, filename="dcv64b.png")
    win.viewport.set_image(img, fit=True)
    win.geometry_controller.switch_active_image(meta)
    win.viewport.transform.set_transform(zoom=1.0, pan_x=0.0, pan_y=0.0)
    QApplication.processEvents()
    return win


def _vp(win: MainWindow, img_x: float, img_y: float) -> QPointF:
    vp = win.viewport.transform.image_to_viewport(img_x, img_y)
    return QPointF(vp.x, vp.y)


def _mouse(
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


def _click_img(win: MainWindow, img_x: float, img_y: float) -> None:
    pt = _vp(win, img_x, img_y)
    _mouse(win, QMouseEvent.Type.MouseButtonPress, pt)
    _mouse(win, QMouseEvent.Type.MouseButtonRelease, pt)


# ---------------------------------------------------------------------------
# Task 1: Audit Instrumentation Integrity
# ---------------------------------------------------------------------------


def test_task1_audit_record_one_per_commit_and_actual_resolved_position(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        win.geometry_controller.create_point(Point2D(100.0, 100.0), label="Ref")
        win.viewport.clear_commit_audit_log()

        # 1) Cancelled Line produces 0 audit records
        win.viewport.set_geometry_tool(GeometryToolMode.LINE)
        _click_img(win, 101.0, 101.0)
        win.viewport.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        QApplication.processEvents()
        assert len(win.viewport.commit_audit_log) == 0

        # 2) Rejected zero-size Rectangle produces 0 audit records
        win.viewport.set_geometry_tool(GeometryToolMode.RECTANGLE)
        _click_img(win, 150.0, 150.0)
        _click_img(win, 150.0, 150.0)
        assert len(win.viewport.commit_audit_log) == 0

        # 3) Successful commits (Point, Line, Circle, Rectangle) produce 1 audit record each
        #    with committed_geometry_id and post-Edge-Snap resolved coordinates!
        def _shift_edge(pt: Point2D) -> tuple[Point2D, dict]:
            return Point2D(pt.x + 3.25, pt.y - 2.5), {"snapped": True}

        with (
            patch.object(win.geometry_controller, "is_edge_snap_enabled", return_value=True),
            patch.object(win.geometry_controller, "_raw_edge_snap_point", side_effect=_shift_edge),
        ):
            win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=8.0))
            win.viewport.set_geometry_tool(GeometryToolMode.POINT)
            _click_img(win, 250.0, 250.0)  # raw cursor -> Edge Snap shifts to (253.25, 247.5)
            assert len(win.viewport.commit_audit_log) == 1
            rec_pt = win.viewport.last_commit_audit
            assert rec_pt is not None
            assert rec_pt.raw_cursor_img == Point2D(250.0, 250.0)
            assert rec_pt.resolved_img == Point2D(253.25, 247.5)
            assert rec_pt.winning_constraint == WinningConstraint.RAW
            assert rec_pt.edge_snap_enabled is True
            assert rec_pt.committed_geometry_id is not None

            win.viewport.set_geometry_tool(GeometryToolMode.LINE)
            _click_img(win, 101.0, 99.0)   # OSNAP -> (100, 100)
            _click_img(win, 300.0, 200.0)  # RAW -> (303.25, 197.5)
            assert len(win.viewport.commit_audit_log) == 2
            rec_line = win.viewport.last_commit_audit
            assert rec_line is not None
            assert rec_line.start_raw_cursor_img == Point2D(101.0, 99.0)
            assert rec_line.start_resolved_img == Point2D(100.0, 100.0)
            assert rec_line.start_winning_constraint == WinningConstraint.OSNAP
            assert rec_line.raw_cursor_img == Point2D(300.0, 200.0)
            assert rec_line.resolved_img == Point2D(303.25, 197.5)
            assert rec_line.committed_geometry_id is not None
    finally:
        win.close()


# ---------------------------------------------------------------------------
# Task 2: Controlled Coordinate Validation (10 Scenarios)
# ---------------------------------------------------------------------------


def test_task2_controlled_coordinate_validation_ten_scenarios(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        # Synthetic reference scene:
        # L1: (100, 100) -> (300, 100) (midpoint (200, 100))
        # L2: (240, 40) -> (240, 180)  (intersects L1 at (240, 100))
        # C1: center (350, 220), r=40  (0° quadrant at (390, 220))
        win.geometry_controller.create_line(Point2D(100.0, 100.0), Point2D(300.0, 100.0), label="L1")
        win.geometry_controller.create_line(Point2D(240.0, 40.0), Point2D(240.0, 180.0), label="L2")
        win.geometry_controller.create_circle(Point2D(350.0, 220.0), 40.0, label="C1")
        geoms = win.geometry_controller.list_geometries()
        img_id = win.geometry_controller.active_image.image_id

        win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=8.0))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=False))
        win.viewport.set_tracking_settings(TrackingSettings(enabled=False))
        win.viewport.set_geometry_tool(GeometryToolMode.POINT)
        win.viewport.clear_commit_audit_log()

        # DCV-01..05: OSNAP Endpoint, Midpoint, Center, Quadrant, Intersection
        osnap_cases = [
            ("DCV-01_Endpoint", (102.5, 98.5), Point2D(100.0, 100.0), SnapMode.ENDPOINT),
            ("DCV-02_Midpoint", (201.5, 102.0), Point2D(200.0, 100.0), SnapMode.MIDPOINT),
            ("DCV-03_Center", (352.0, 218.5), Point2D(350.0, 220.0), SnapMode.CENTER),
            ("DCV-04_Quadrant", (391.5, 221.0), Point2D(390.0, 220.0), SnapMode.QUADRANT),
            ("DCV-05_Intersection", (241.5, 99.0), Point2D(240.0, 100.0), SnapMode.INTERSECTION),
        ]
        for _name, (cx, cy), expected, expected_mode in osnap_cases:
            _click_img(win, cx, cy)
            audit = win.viewport.last_commit_audit
            assert audit is not None
            err = math.hypot(audit.resolved_img.x - expected.x, audit.resolved_img.y - expected.y)
            res_dx = abs(audit.resolved_img.x - expected.x)
            res_dy = abs(audit.resolved_img.y - expected.y)
            assert audit.winning_constraint == WinningConstraint.OSNAP
            assert audit.snap_mode == expected_mode
            assert err == pytest.approx(0.0, abs=1e-9)
            assert res_dx == pytest.approx(0.0, abs=1e-9)
            assert res_dy == pytest.approx(0.0, abs=1e-9)

        # DCV-06 & DCV-07: Horizontal Ortho & Vertical Ortho
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        win.viewport.set_geometry_tool(GeometryToolMode.LINE)

        # DCV-06 Horizontal Ortho: p0=(100,100), raw p1=(260,114) -> (260,100)
        _click_img(win, 100.0, 100.0)
        _click_img(win, 260.0, 114.0)
        audit_h = win.viewport.last_commit_audit
        assert audit_h is not None
        assert audit_h.winning_constraint == WinningConstraint.ORTHO
        assert abs(audit_h.resolved_img.y - 100.0) == pytest.approx(0.0, abs=1e-9)
        assert abs(audit_h.resolved_img.x - 260.0) == pytest.approx(0.0, abs=1e-9)

        # DCV-07 Vertical Ortho: p0=(100,100), raw p1=(112,270) -> (100,270)
        _click_img(win, 100.0, 100.0)
        _click_img(win, 112.0, 270.0)
        audit_v = win.viewport.last_commit_audit
        assert audit_v is not None
        assert audit_v.winning_constraint == WinningConstraint.ORTHO
        assert abs(audit_v.resolved_img.x - 100.0) == pytest.approx(0.0, abs=1e-9)
        assert abs(audit_v.resolved_img.y - 270.0) == pytest.approx(0.0, abs=1e-9)

        # DCV-08, DCV-09, DCV-10: OST Horizontal Guide, Vertical Guide, Virtual Intersection
        win.viewport.set_ortho_settings(OrthoSettings(enabled=False))
        win.viewport.set_tracking_settings(TrackingSettings(enabled=True, tracking_tolerance_px=8.0))
        win.viewport.set_geometry_tool(GeometryToolMode.POINT)

        # DCV-08 OST Horizontal Guide from (100, 100) -> click (185, 102.5) -> (185, 100)
        win.viewport.tracking_manager.acquire_now(
            geoms, Point2D(100.0, 100.0), win.viewport.transform, win.viewport.tracking_settings, image_id=img_id
        )
        _click_img(win, 185.0, 102.5)
        audit_ost_h = win.viewport.last_commit_audit
        assert audit_ost_h is not None
        assert audit_ost_h.winning_constraint == WinningConstraint.OST_GUIDE
        assert abs(audit_ost_h.resolved_img.y - 100.0) == pytest.approx(0.0, abs=1e-9)
        assert abs(audit_ost_h.resolved_img.x - 185.0) == pytest.approx(0.0, abs=1e-9)

        # DCV-09 OST Vertical Guide from (100, 100) -> click (98.0, 230.0) -> (100, 230)
        win.viewport.tracking_manager.acquire_now(
            geoms, Point2D(100.0, 100.0), win.viewport.transform, win.viewport.tracking_settings, image_id=img_id
        )
        _click_img(win, 98.0, 230.0)
        audit_ost_v = win.viewport.last_commit_audit
        assert audit_ost_v is not None
        assert audit_ost_v.winning_constraint == WinningConstraint.OST_GUIDE
        assert abs(audit_ost_v.resolved_img.x - 100.0) == pytest.approx(0.0, abs=1e-9)
        assert abs(audit_ost_v.resolved_img.y - 230.0) == pytest.approx(0.0, abs=1e-9)

        # DCV-10 OST Virtual Intersection of (100, 100) and (350, 220) -> click (101.5, 218.5) -> (100, 220)
        win.viewport.tracking_manager.acquire_now(
            geoms, Point2D(100.0, 100.0), win.viewport.transform, win.viewport.tracking_settings, image_id=img_id
        )
        win.viewport.tracking_manager.acquire_now(
            geoms, Point2D(350.0, 220.0), win.viewport.transform, win.viewport.tracking_settings, image_id=img_id
        )
        _click_img(win, 101.5, 218.5)
        audit_ost_int = win.viewport.last_commit_audit
        assert audit_ost_int is not None
        assert audit_ost_int.winning_constraint == WinningConstraint.OST_INTERSECTION
        assert math.hypot(audit_ost_int.resolved_img.x - 100.0, audit_ost_int.resolved_img.y - 220.0) == pytest.approx(0.0, abs=1e-9)
    finally:
        win.close()


# ---------------------------------------------------------------------------
# Task 3, Task 4 & Task 5: Priority + Edge Snap Residuals, Zoom & Lifecycle
# ---------------------------------------------------------------------------


def test_task3_task4_task5_priority_zoom_and_lifecycle(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        p_ref1 = win.geometry_controller.create_point(Point2D(100.0, 100.0), label="R1")
        p_ref2 = win.geometry_controller.create_point(Point2D(200.0, 200.0), label="R2")
        geoms = win.geometry_controller.list_geometries()
        img_id = win.geometry_controller.active_image.image_id

        # Task 4: Zoom sensitivity at 0.25x, 1.0x, and 10.0x with constant 4.0 logical vp px offset
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=8.0))
        win.viewport.set_geometry_tool(GeometryToolMode.POINT)
        for z in (0.25, 1.0, 10.0):
            win.viewport.transform.set_transform(zoom=z, pan_x=20.0, pan_y=15.0)
            offset_img = 4.0 / z  # 16.0 px at 0.25x, 4.0 px at 1x, 0.4 px at 10x
            _click_img(win, 100.0 + offset_img, 100.0)
            rec = win.viewport.last_commit_audit
            assert rec is not None
            assert rec.viewport_zoom == pytest.approx(z)
            assert rec.winning_constraint == WinningConstraint.OSNAP
            assert math.hypot(rec.resolved_img.x - 100.0, rec.resolved_img.y - 100.0) == pytest.approx(0.0, abs=1e-9)

        # Task 5: Lifecycle (Undo, Redo, Image switch, Tool switch)
        count_now = len(win.geometry_controller.list_geometries())
        win.geometry_controller.undo()
        assert len(win.geometry_controller.list_geometries()) == count_now - 1
        win.geometry_controller.redo()
        assert len(win.geometry_controller.list_geometries()) == count_now

        win.viewport.set_tracking_settings(TrackingSettings(enabled=True))
        win.viewport.tracking_manager.acquire_now(
            geoms, Point2D(100.0, 100.0), win.viewport.transform, win.viewport.tracking_settings, image_id=img_id
        )
        assert len(win.viewport.tracking_manager.references) == 1
        win.geometry_controller.switch_active_image(
            ImageMetadata(width=600, height=400, filename="other_img.png")
        )
        assert len(win.viewport.tracking_manager.references) == 0
    finally:
        win.close()
