"""Tests for Phase 6.1.1: OSNAP UI Controls, State Synchronization & Persistence."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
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


def _make_window(tmp_path: Path, name: str = "settings.json") -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / name)
    cfg.load()
    win = MainWindow(config_manager=cfg)
    win.resize(1200, 800)
    win.viewport.resize(600, 400)
    win.show()
    img = np.zeros((400, 600, 3), dtype=np.uint8)
    meta = ImageMetadata(width=600, height=400, filename="osnap_ui.png")
    win.viewport.set_image(img, fit=True)
    win.geometry_controller.switch_active_image(meta)
    QApplication.processEvents()
    return win


def test_osnap_settings_persistence_reload_and_invalid_fallback(tmp_path: Path) -> None:
    cfg_path = tmp_path / "osnap_persist.json"
    cfg1 = ConfigurationManager(config_path=cfg_path)
    cfg1.load()

    custom = SnapSettings(
        enabled=False,
        enabled_modes={
            SnapMode.ENDPOINT: True,
            SnapMode.MIDPOINT: False,
            SnapMode.CENTER: True,
            SnapMode.QUADRANT: False,
            SnapMode.INTERSECTION: True,
            SnapMode.PERPENDICULAR: False,
            SnapMode.TANGENT: False,
            SnapMode.NEAREST: False,
        },
        tolerance_px=14.5,
    )
    cfg1.config.osnap.apply_snap_settings(custom)
    assert cfg1.save() is True

    cfg2 = ConfigurationManager(config_path=cfg_path)
    cfg2.load()
    reloaded = cfg2.config.osnap.to_snap_settings()
    assert reloaded.enabled is False
    assert reloaded.tolerance_px == pytest.approx(14.5)
    assert reloaded.enabled_modes[SnapMode.MIDPOINT] is False
    assert reloaded.enabled_modes[SnapMode.ENDPOINT] is True

    # Invalid settings in JSON fall back to safe defaults
    raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    raw["osnap"] = {
        "enabled": "bad",
        "tolerance_px": -99.0,
        "enabled_modes": {"endpoint": "not_bool", "unknown": True},
    }
    cfg_path.write_text(json.dumps(raw), encoding="utf-8")

    cfg3 = ConfigurationManager(config_path=cfg_path)
    cfg3.load()
    fallback = cfg3.config.osnap.to_snap_settings()
    assert fallback.enabled is True
    assert fallback.tolerance_px == pytest.approx(8.0)
    assert fallback.enabled_modes[SnapMode.ENDPOINT] is True


def test_osnap_ui_controls_sync_restore_and_restart(tmp_path: Path) -> None:
    win = _make_window(tmp_path, "ui_sync.json")
    try:
        tb = win.left_toolbar
        assert tb.btn_osnap_toggle.isChecked() is True
        assert "ON" in win.status_bar.lbl_osnap.text()
        assert len(tb._osnap_mode_checkboxes) == 8

        # Disable Midpoint & adjust tolerance
        tb._osnap_mode_checkboxes[SnapMode.MIDPOINT].setChecked(False)
        tb.spn_osnap_tolerance.setValue(12.0)
        QApplication.processEvents()

        assert win.viewport.osnap_settings.enabled_modes[SnapMode.MIDPOINT] is False
        assert win.viewport.osnap_settings.tolerance_px == pytest.approx(12.0)
        assert "12.0 px" in win.status_bar.lbl_osnap.text()

        # Global disable overrides modes visually while preserving checked state
        tb.btn_osnap_toggle.click()
        QApplication.processEvents()
        assert tb.btn_osnap_toggle.isChecked() is False
        assert win.viewport.osnap_settings.enabled is False
        assert win.status_bar.lbl_osnap.text() == "OSNAP: OFF"
        assert tb._osnap_mode_checkboxes[SnapMode.MIDPOINT].isEnabled() is False
        assert tb._osnap_mode_checkboxes[SnapMode.MIDPOINT].isChecked() is False
        assert tb._osnap_mode_checkboxes[SnapMode.ENDPOINT].isChecked() is True

        # Re-enabling restores previous individual mode selections
        tb.btn_osnap_toggle.click()
        QApplication.processEvents()
        assert win.viewport.osnap_settings.enabled is True
        assert win.viewport.osnap_settings.enabled_modes[SnapMode.MIDPOINT] is False
        assert win.viewport.osnap_settings.enabled_modes[SnapMode.ENDPOINT] is True

        # Programmatic viewport change syncs back to UI & status bar
        prog = SnapSettings(enabled=True, tolerance_px=10.0)
        win.viewport.set_osnap_settings(prog)
        QApplication.processEvents()
        assert tb.spn_osnap_tolerance.value() == pytest.approx(10.0)
        assert tb._osnap_mode_checkboxes[SnapMode.MIDPOINT].isChecked() is True

        # Reset defaults button
        tb._osnap_mode_checkboxes[SnapMode.NEAREST].setChecked(False)
        tb.btn_osnap_reset.click()
        QApplication.processEvents()
        assert win.viewport.osnap_settings.tolerance_px == pytest.approx(8.0)
        assert win.viewport.osnap_settings.enabled_modes[SnapMode.NEAREST] is True

        # Disabled OSNAP does not snap during geometry creation
        win.geometry_controller.create_point(Point2D(100.0, 100.0), label="Ref")
        tb.btn_osnap_toggle.setChecked(False)
        QApplication.processEvents()
        win.viewport.set_geometry_tool(GeometryToolMode.POINT)
        vp = win.viewport.transform.image_to_viewport(104.0, 104.0)
        pt_vp = QPointF(vp.x, vp.y)
        ev_p = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            pt_vp,
            pt_vp,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        ev_r = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            pt_vp,
            pt_vp,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        win.viewport.mousePressEvent(ev_p)
        win.viewport.mouseReleaseEvent(ev_r)
        QApplication.processEvents()
        pts = [g for g in win.geometry_controller.list_geometries() if g.geometry_type.value == "point"]
        assert len(pts) == 2
        assert pts[1].position.x == pytest.approx(104.0, abs=1.5)
    finally:
        win.close()

    # Re-open window with same settings.json -> OSNAP state survives restart
    win2 = _make_window(tmp_path, "ui_sync.json")
    try:
        assert win2.left_toolbar.btn_osnap_toggle.isChecked() is False
        assert win2.viewport.osnap_settings.enabled is False
    finally:
        win2.close()
