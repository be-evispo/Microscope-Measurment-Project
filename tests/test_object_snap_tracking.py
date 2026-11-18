"""Tests for Phase 6.3: Object Snap Tracking (OST) Core, Pipeline, UI & Persistence."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from core.drafting_assistance import (
    ConstraintPipeline,
    OrthoSettings,
    SnapMode,
    SnapSettings,
    TrackingAxis,
    TrackingEngine,
    TrackingManager,
    TrackingSettings,
)
from core.geometry_overlay import CircleGeometry, LineGeometry, PointGeometry
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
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
    meta = ImageMetadata(width=600, height=400, filename="ost.png")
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
    buttons: Qt.MouseButton = Qt.MouseButton.LeftButton,
) -> None:
    ev = QMouseEvent(etype, pos, pos, Qt.MouseButton.LeftButton, buttons, Qt.KeyboardModifier.NoModifier)
    if etype == QMouseEvent.Type.MouseButtonPress:
        win.viewport.mousePressEvent(ev)
    elif etype == QMouseEvent.Type.MouseMove:
        win.viewport.mouseMoveEvent(ev)
    elif etype == QMouseEvent.Type.MouseButtonRelease:
        win.viewport.mouseReleaseEvent(ev)
    QApplication.processEvents()


# ---------------------------------------------------------------------------
# 1. Core TrackingManager: Acquisition, Dwell, FIFO, Retention & Invalidation
# ---------------------------------------------------------------------------


def test_tracking_manager_acquisition_dwell_fifo_and_invalidation() -> None:
    l1 = LineGeometry(geometry_id="L1", start=Point2D(0.0, 50.0), end=Point2D(100.0, 50.0))
    l2 = LineGeometry(geometry_id="L2", start=Point2D(50.0, 0.0), end=Point2D(50.0, 100.0))
    c1 = CircleGeometry(geometry_id="C1", center=Point2D(200.0, 150.0), radius=30.0, locked=True)
    geoms = [l1, l2, c1]
    tf = CoordinateTransform(zoom=1.0)
    settings = TrackingSettings(enabled=True, dwell_ms=250, max_references=2)
    mgr = TrackingManager()

    # Dwell behavior: before 250ms -> not acquired; at >=250ms -> acquired
    assert mgr.update_hover(geoms, Point2D(0.0, 50.0), tf, settings, image_id="IMG1", now_ms=100.0) is None
    assert mgr.update_hover(geoms, Point2D(0.0, 50.0), tf, settings, image_id="IMG1", now_ms=200.0) is None
    ref_ep = mgr.update_hover(geoms, Point2D(0.0, 50.0), tf, settings, image_id="IMG1", now_ms=360.0)
    assert ref_ep is not None
    assert ref_ep.snap_mode == SnapMode.ENDPOINT
    assert ref_ep.position == Point2D(0.0, 50.0)

    # Re-hovering same point does NOT duplicate or toggle off
    assert mgr.acquire_now(geoms, Point2D(0.0, 50.0), tf, settings, image_id="IMG1") is None
    assert len(mgr.references) == 1

    # Unsupported mode (e.g. NEAREST along segment away from endpoint/midpoint) is rejected
    assert mgr.acquire_now([l1], Point2D(25.0, 50.0), tf, settings, image_id="IMG1") is None

    # Acquire Intersection (50, 50), then Quadrant on locked Circle (230, 150) -> FIFO evicts first
    ref_int = mgr.acquire_now(geoms, Point2D(50.0, 50.0), tf, settings, image_id="IMG1")
    assert ref_int is not None and ref_int.snap_mode == SnapMode.INTERSECTION
    ref_quad = mgr.acquire_now(geoms, Point2D(230.0, 150.0), tf, settings, image_id="IMG1")
    assert ref_quad is not None and ref_quad.snap_mode == SnapMode.QUADRANT
    assert [r.reference_id for r in mgr.references] == [ref_int.reference_id, ref_quad.reference_id]

    # Center & Midpoint acquisition
    mgr.clear()
    ref_ctr = mgr.acquire_now(geoms, Point2D(200.0, 150.0), tf, settings, image_id="IMG1")
    assert ref_ctr is not None and ref_ctr.snap_mode == SnapMode.CENTER
    ref_mid = mgr.acquire_now([l1], Point2D(50.0, 50.0), tf, settings, image_id="IMG1")
    assert ref_mid is not None and ref_mid.snap_mode == SnapMode.MIDPOINT

    # Explicit release
    assert mgr.release_reference(ref_mid.reference_id) is True
    assert len(mgr.references) == 1

    # Invalidation on hidden / deleted / image mismatch
    c1_hidden = CircleGeometry(geometry_id="C1", center=Point2D(200.0, 150.0), radius=30.0, visible=False)
    mgr.invalidate_stale([c1_hidden], active_image_id="IMG1")
    assert len(mgr.references) == 0


# ---------------------------------------------------------------------------
# 2. TrackingEngine: Guides, Intersections & Tie-Breaking
# ---------------------------------------------------------------------------


def test_tracking_engine_guides_intersections_and_tolerance() -> None:
    l1 = LineGeometry(geometry_id="L1", start=Point2D(100.0, 50.0), end=Point2D(100.0, 90.0))
    l2 = LineGeometry(geometry_id="L2", start=Point2D(200.0, 140.0), end=Point2D(250.0, 140.0))
    tf = CoordinateTransform(zoom=1.0)
    settings = TrackingSettings(enabled=True, tracking_tolerance_px=8.0)
    mgr = TrackingManager()
    mgr.acquire_now([l1], Point2D(100.0, 50.0), tf, settings, image_id="IMG1")
    mgr.acquire_now([l2], Point2D(200.0, 140.0), tf, settings, image_id="IMG1")
    refs = mgr.references

    # Intersection candidate (100, 140)
    res_int = TrackingEngine.resolve(Point2D(103.0, 138.0), refs, tf, settings)
    assert res_int.active is True
    assert res_int.axis == TrackingAxis.INTERSECTION
    assert res_int.resolved_position == Point2D(100.0, 140.0)

    # Alternate intersection candidate (200, 50)
    res_int2 = TrackingEngine.resolve(Point2D(198.0, 52.0), refs, tf, settings)
    assert res_int2.active is True
    assert res_int2.axis == TrackingAxis.INTERSECTION
    assert res_int2.resolved_position == Point2D(200.0, 50.0)

    # Single-axis horizontal fallback along y=50 away from x=200
    res_h = TrackingEngine.resolve(Point2D(150.0, 53.0), refs, tf, settings)
    assert res_h.active is True
    assert res_h.axis == TrackingAxis.HORIZONTAL
    assert res_h.resolved_position == Point2D(150.0, 50.0)

    # Out of tolerance -> inactive
    res_out = TrackingEngine.resolve(Point2D(150.0, 95.0), refs, tf, settings)
    assert res_out.active is False


# ---------------------------------------------------------------------------
# 3. ConstraintPipeline: OSNAP > OST > Ortho > Raw
# ---------------------------------------------------------------------------


def test_constraint_pipeline_osnap_ost_ortho_priority() -> None:
    p_a = PointGeometry(geometry_id="PA", position=Point2D(100.0, 50.0))
    p_b = PointGeometry(geometry_id="PB", position=Point2D(200.0, 150.0))
    p_snap = PointGeometry(geometry_id="PS", position=Point2D(102.0, 148.0))
    tf = CoordinateTransform(zoom=1.0)
    trk_cfg = TrackingSettings(enabled=True, tracking_tolerance_px=8.0)
    mgr = TrackingManager()
    mgr.acquire_now([p_a], Point2D(100.0, 50.0), tf, trk_cfg)
    mgr.acquire_now([p_b], Point2D(200.0, 150.0), tf, trk_cfg)

    # 1) Explicit OSNAP wins over OST intersection (100, 150) and Ortho
    r_osnap = ConstraintPipeline.resolve_point(
        Point2D(102.0, 149.0),
        reference_point=Point2D(50.0, 50.0),
        geometries=[p_a, p_b, p_snap],
        transform=tf,
        osnap_settings=SnapSettings(enabled=True, tolerance_px=8.0),
        ortho_settings=OrthoSettings(enabled=True),
        tracking_references=mgr.references,
        tracking_settings=trk_cfg,
    )
    assert r_osnap.snapped is True
    assert r_osnap.resolved_position == Point2D(102.0, 148.0)
    assert r_osnap.tracked is False
    assert r_osnap.ortho_applied is False
    assert r_osnap.tracking_result is not None and r_osnap.tracking_result.suspended_by_osnap is True

    # 2) Without OSNAP match, OST intersection (100, 150) wins over Ortho
    r_ost = ConstraintPipeline.resolve_point(
        Point2D(100.5, 151.0),
        reference_point=Point2D(50.0, 120.0),
        geometries=[p_a, p_b],
        transform=tf,
        osnap_settings=SnapSettings(enabled=False),
        ortho_settings=OrthoSettings(enabled=True),
        tracking_references=mgr.references,
        tracking_settings=trk_cfg,
    )
    assert r_ost.tracked is True
    assert r_ost.resolved_position == Point2D(100.0, 150.0)
    assert r_ost.ortho_applied is False

    # 3) Without OST match, Ortho constrains cursor
    r_ortho = ConstraintPipeline.resolve_point(
        Point2D(160.0, 125.0),
        reference_point=Point2D(50.0, 120.0),
        geometries=[p_a, p_b],
        transform=tf,
        osnap_settings=SnapSettings(enabled=False),
        ortho_settings=OrthoSettings(enabled=True),
        tracking_references=mgr.references,
        tracking_settings=trk_cfg,
    )
    assert r_ortho.ortho_applied is True
    assert r_ortho.resolved_position == Point2D(160.0, 120.0)


# ---------------------------------------------------------------------------
# 4. Viewport Integration, F11 Shortcut & Persistence
# ---------------------------------------------------------------------------


def test_ost_viewport_integration_f11_and_persistence(tmp_path: Path) -> None:
    win = _make_window(tmp_path, "ost_ui.json")
    try:
        # F11 toggles OST; F8 remains Capture Snapshot
        assert win.menu_bar.act_ost.shortcut().toString() == "F11"
        win.menu_bar.act_ost.trigger()
        QApplication.processEvents()
        assert win.viewport.tracking_settings.enabled is True
        assert win.left_toolbar.btn_ost_toggle.isChecked() is True
        assert win.status_bar.lbl_ost.text() == "OST: ON"

        # Reference points for virtual intersection at (100, 200)
        win.geometry_controller.create_point(Point2D(100.0, 80.0), label="A")
        win.geometry_controller.create_point(Point2D(260.0, 200.0), label="B")
        geoms = win.geometry_controller.list_geometries()
        img_id = win.geometry_controller.active_image.image_id

        # Acquire both references deterministically in viewport's TrackingManager after selecting Point tool
        win.viewport.set_geometry_tool(GeometryToolMode.POINT)
        win.viewport.tracking_manager.acquire_now(
            geoms, Point2D(100.0, 80.0), win.viewport.transform, win.viewport.tracking_settings, image_id=img_id
        )
        win.viewport.tracking_manager.acquire_now(
            geoms, Point2D(260.0, 200.0), win.viewport.transform, win.viewport.tracking_settings, image_id=img_id
        )

        # Place Point at virtual intersection (100, 200)
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 102.0, 198.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_tracking_result is not None
        assert win.viewport.active_tracking_result.axis == TrackingAxis.INTERSECTION
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 102.0, 198.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 102.0, 198.0))

        pts = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "point"]
        assert len(pts) == 3
        assert pts[2].position == Point2D(100.0, 200.0)
        # References cleared after commit
        assert win.viewport.tracking_manager.references == ()

        # Escape & image switch clear references
        win.viewport.tracking_manager.acquire_now(
            geoms, Point2D(100.0, 80.0), win.viewport.transform, win.viewport.tracking_settings, image_id=img_id
        )
        assert len(win.viewport.tracking_manager.references) == 1
        win.viewport.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        QApplication.processEvents()
        assert win.viewport.tracking_manager.references == ()
    finally:
        win.close()

    # Persistence survives restart & legacy/invalid JSON falls back safely
    win2 = _make_window(tmp_path, "ost_ui.json")
    try:
        assert win2.viewport.tracking_settings.enabled is True
        assert win2.left_toolbar.btn_ost_toggle.isChecked() is True
    finally:
        win2.close()

    cfg_path = tmp_path / "legacy_trk.json"
    cfg_path.write_text(json.dumps({"tracking": {"enabled": "bad", "dwell_ms": -5}}), encoding="utf-8")
    cfg_bad = ConfigurationManager(config_path=cfg_path)
    cfg_bad.load()
    trk = cfg_bad.config.tracking.to_tracking_settings()
    assert trk.enabled is False
    assert trk.dwell_ms == 250
