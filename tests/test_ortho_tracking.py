"""Tests for Phase 6.2: Ortho Tracking, ConstraintPipeline, Tool Integration, UI & Persistence."""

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
    OrthoAxis,
    OrthoEngine,
    OrthoSettings,
    SnapSettings,
)
from core.geometry_overlay import PointGeometry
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
    meta = ImageMetadata(width=600, height=400, filename="ortho.png")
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
# 1. Core OrthoEngine
# ---------------------------------------------------------------------------


def test_ortho_engine_axes_ties_disabled_and_missing_ref() -> None:
    ref = Point2D(100.0, 100.0)
    on = OrthoSettings(enabled=True)
    off = OrthoSettings(enabled=False)

    # Horizontal when |dx| > |dy|
    res_h = OrthoEngine.constrain(ref, Point2D(160.0, 115.0), on)
    assert res_h.active is True
    assert res_h.axis == OrthoAxis.HORIZONTAL
    assert res_h.constrained_position == Point2D(160.0, 100.0)
    assert res_h.original_position == Point2D(160.0, 115.0)
    assert res_h.reference_point == ref
    assert res_h.metadata["dx"] == pytest.approx(60.0)
    assert res_h.metadata["dy"] == pytest.approx(15.0)

    # Vertical when |dy| > |dx|
    res_v = OrthoEngine.constrain(ref, Point2D(110.0, 170.0), on)
    assert res_v.active is True
    assert res_v.axis == OrthoAxis.VERTICAL
    assert res_v.constrained_position == Point2D(100.0, 170.0)

    # Equal-delta tie-break -> HORIZONTAL
    res_tie = OrthoEngine.constrain(ref, Point2D(125.0, 125.0), on)
    assert res_tie.axis == OrthoAxis.HORIZONTAL
    assert res_tie.constrained_position == Point2D(125.0, 100.0)

    # Disabled Ortho
    res_off = OrthoEngine.constrain(ref, Point2D(160.0, 115.0), off)
    assert res_off.active is False
    assert res_off.constrained_position == Point2D(160.0, 115.0)

    # Missing reference point
    res_noref = OrthoEngine.constrain(None, Point2D(160.0, 115.0), on)
    assert res_noref.active is False
    assert res_noref.constrained_position == Point2D(160.0, 115.0)


# ---------------------------------------------------------------------------
# 2. ConstraintPipeline (OSNAP + Ortho)
# ---------------------------------------------------------------------------


def test_constraint_pipeline_osnap_precedence_and_zoom_invariance() -> None:
    pt_target = PointGeometry(geometry_id="P1", position=Point2D(200.0, 140.0))
    ref = Point2D(100.0, 100.0)
    ortho_on = OrthoSettings(enabled=True)

    # OSNAP disabled + Ortho enabled -> constrains horizontally
    r1 = ConstraintPipeline.resolve_point(
        Point2D(198.0, 138.0),
        reference_point=ref,
        geometries=[pt_target],
        transform=CoordinateTransform(zoom=1.0),
        osnap_settings=SnapSettings(enabled=False),
        ortho_settings=ortho_on,
    )
    assert r1.snapped is False
    assert r1.ortho_applied is True
    assert r1.resolved_position == Point2D(198.0, 100.0)

    # OSNAP match + Ortho enabled -> preserves exact OSNAP target and suspends Ortho
    r2 = ConstraintPipeline.resolve_point(
        Point2D(198.0, 138.0),
        reference_point=ref,
        geometries=[pt_target],
        transform=CoordinateTransform(zoom=1.0, pan_x=80.0, pan_y=40.0),
        osnap_settings=SnapSettings(enabled=True, tolerance_px=8.0),
        ortho_settings=ortho_on,
    )
    assert r2.snapped is True
    assert r2.ortho_applied is False
    assert r2.ortho_result.suspended_by_osnap is True
    assert r2.resolved_position == Point2D(200.0, 140.0)

    # No OSNAP match (far from target) + Ortho enabled -> Ortho constrains across arbitrary zoom/pan
    for zoom, px, py in ((0.5, 10.0, 20.0), (4.0, -100.0, -50.0)):
        r3 = ConstraintPipeline.resolve_point(
            Point2D(150.0, 112.0),
            reference_point=ref,
            geometries=[pt_target],
            transform=CoordinateTransform(zoom=zoom, pan_x=px, pan_y=py),
            osnap_settings=SnapSettings(enabled=True, tolerance_px=8.0),
            ortho_settings=ortho_on,
        )
        assert r3.snapped is False
        assert r3.ortho_applied is True
        assert r3.resolved_position == Point2D(150.0, 100.0)


# ---------------------------------------------------------------------------
# 3. Viewport Tool Integration & Undo/Redo
# ---------------------------------------------------------------------------


def test_ortho_viewport_tools_osnap_escape_and_undo(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        ref_pt = win.geometry_controller.create_point(Point2D(100.0, 100.0), label="StartRef")
        win.geometry_controller.create_point(Point2D(250.0, 180.0), label="EndRef")

        # Enable Ortho via F9 menu action
        win.menu_bar.act_ortho.trigger()
        QApplication.processEvents()
        assert win.viewport.ortho_settings.enabled is True
        assert win.left_toolbar.btn_ortho_toggle.isChecked() is True
        assert win.status_bar.lbl_ortho.text() == "ORTHO: ON"

        # 1) Point is unaffected by Ortho
        win.viewport.set_geometry_tool(GeometryToolMode.POINT)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 50.0, 60.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 50.0, 60.0))
        assert win.viewport.active_ortho_result is None

        # 2) Line: start snaps to (100, 100), end without OSNAP constrains horizontally to y=100
        win.viewport.set_geometry_tool(GeometryToolMode.LINE)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 102.0, 102.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 102.0, 102.0))
        _mouse_event(
            win,
            QMouseEvent.Type.MouseMove,
            _vp_point(win, 210.0, 120.0),
            buttons=Qt.MouseButton.NoButton,
        )
        assert win.viewport.active_ortho_result is not None
        assert win.viewport.active_ortho_result.active is True
        assert win.viewport.active_ortho_result.axis == OrthoAxis.HORIZONTAL
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 210.0, 120.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 210.0, 120.0))
        line1 = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "line"][0]
        assert line1.start == Point2D(100.0, 100.0)
        assert line1.end.y == pytest.approx(100.0)

        # 3) Line ending at OSNAP target (250, 180) preserves exact OSNAP endpoint despite Ortho
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 101.0, 101.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 101.0, 101.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 249.0, 179.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 249.0, 179.0))
        line2 = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "line"][1]
        assert line2.start == Point2D(100.0, 100.0)
        assert line2.end == Point2D(250.0, 180.0)

        # 4) Circle radius point constrains orthogonally
        win.viewport.set_geometry_tool(GeometryToolMode.CIRCLE)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 300.0, 200.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 300.0, 200.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 350.0, 210.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 350.0, 210.0))
        circ = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "circle"][0]
        assert circ.radius == pytest.approx(50.0, abs=1.5)

        # 5) Rectangle remains axis-aligned and does NOT collapse with Ortho ON; rejects zero-size
        win.viewport.set_geometry_tool(GeometryToolMode.RECTANGLE)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 40.0, 40.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 40.0, 40.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 90.0, 80.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 90.0, 80.0))
        rects = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "rectangle"]
        assert len(rects) == 1
        assert rects[0].width == pytest.approx(50.0, abs=1.5)
        assert rects[0].height == pytest.approx(40.0, abs=1.5)

        # Zero-dimension rectangle commit is rejected
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 120.0, 120.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 120.0, 120.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 120.0, 120.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 120.0, 120.0))
        assert len([g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "rectangle"]) == 1

        # 6) Escape & tool switching clear preview without disabling global Ortho
        win.viewport.set_geometry_tool(GeometryToolMode.LINE)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 100.0, 100.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 100.0, 100.0))
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 180.0, 110.0), buttons=Qt.MouseButton.NoButton)
        win.viewport.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        QApplication.processEvents()
        assert win.viewport.active_ortho_result is None
        assert win.viewport.ortho_settings.enabled is True

        # 7) Undo/Redo works normally
        count_before = len(win.geometry_controller.list_geometries())
        win.geometry_controller.undo()
        assert len(win.geometry_controller.list_geometries()) == count_before - 1
        win.geometry_controller.redo()
        assert len(win.geometry_controller.list_geometries()) == count_before
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 4. Configuration Persistence & Legacy Compatibility
# ---------------------------------------------------------------------------


def test_ortho_config_persistence_fallback_and_legacy_compat(tmp_path: Path) -> None:
    cfg_path = tmp_path / "ortho_cfg.json"
    # Legacy JSON without "ortho" key
    cfg_path.write_text(json.dumps({"default_unit": "mm"}), encoding="utf-8")
    cfg1 = ConfigurationManager(config_path=cfg_path)
    cfg1.load()
    assert cfg1.config.ortho.to_ortho_settings().enabled is False

    # Save Ortho enabled = True and reload
    cfg1.config.ortho.apply_ortho_settings(OrthoSettings(enabled=True, show_guide_line=True))
    assert cfg1.save() is True
    cfg2 = ConfigurationManager(config_path=cfg_path)
    cfg2.load()
    assert cfg2.config.ortho.to_ortho_settings().enabled is True

    # Invalid values fall back safely
    raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    raw["ortho"] = {"enabled": "invalid", "show_guide_line": 123}
    cfg_path.write_text(json.dumps(raw), encoding="utf-8")
    cfg3 = ConfigurationManager(config_path=cfg_path)
    cfg3.load()
    assert cfg3.config.ortho.to_ortho_settings().enabled is False
    assert cfg3.config.ortho.to_ortho_settings().show_guide_line is True
