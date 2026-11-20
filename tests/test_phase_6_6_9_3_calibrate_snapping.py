"""Phase 6.6.9 Scope Correction tests: CALIBRATE geometry-aware acquisition & provenance."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationStatus
from core.calibration.calibration_profile import CalibrationProfile
from core.drafting_assistance import (
    MeasurementPointAcquisitionMethod,
    OrthoSettings,
    SnapSettings,
    TrackingSettings,
    deserialize_measurement_geometry_references,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from database.repositories import CalibrationProfileRepository
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_window(tmp_path: Path, *, with_vertical_edge_at_x: int | None = None) -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "settings.json")
    win = MainWindow(config_manager=cfg)
    win.resize(1200, 800)
    win.viewport.resize(600, 400)
    win.show()

    img = np.zeros((400, 600, 3), dtype=np.uint8)
    if with_vertical_edge_at_x is not None:
        img[:, with_vertical_edge_at_x:] = 220
    meta = ImageMetadata(
        image_id="IMG-6693-CAL",
        width=600,
        height=400,
        filename="phase6693.png",
    )
    win.image_manager._active_image = img  # noqa: SLF001
    win.image_manager._metadata = meta  # noqa: SLF001
    win.viewport.set_image(img, fit=True)
    win.geometry_controller.switch_active_image(meta, save_pending=False)
    win.viewport.set_active_tracking_image_id(meta.image_id)
    win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
    win.viewport.set_ortho_settings(OrthoSettings(enabled=False))
    win.viewport.set_tracking_settings(TrackingSettings(enabled=False))
    QApplication.processEvents()
    return win


def _vp_point(win: MainWindow, img_x: float, img_y: float) -> QPointF:
    vp = win.viewport.transform.image_to_viewport(img_x, img_y)
    return QPointF(vp.x, vp.y)


def _mouse_event(
    win: MainWindow,
    etype: QEvent.Type,
    pos: QPointF,
    *,
    button: Qt.MouseButton = Qt.MouseButton.LeftButton,
    buttons: Qt.MouseButton = Qt.MouseButton.LeftButton,
) -> None:
    ev = QMouseEvent(etype, pos, pos, button, buttons, Qt.KeyboardModifier.NoModifier)
    if etype == QEvent.Type.MouseButtonPress:
        win.viewport.mousePressEvent(ev)
    elif etype == QEvent.Type.MouseMove:
        win.viewport.mouseMoveEvent(ev)
    elif etype == QEvent.Type.MouseButtonRelease:
        win.viewport.mouseReleaseEvent(ev)
    QApplication.processEvents()


def _move(win: MainWindow, img_x: float, img_y: float) -> None:
    _mouse_event(win, QEvent.Type.MouseMove, _vp_point(win, img_x, img_y), buttons=Qt.MouseButton.NoButton)


def _click(win: MainWindow, img_x: float, img_y: float) -> None:
    pt = _vp_point(win, img_x, img_y)
    _mouse_event(win, QEvent.Type.MouseMove, pt, buttons=Qt.MouseButton.NoButton)
    _mouse_event(win, QEvent.Type.MouseButtonPress, pt)
    _mouse_event(win, QEvent.Type.MouseButtonRelease, pt, buttons=Qt.MouseButton.NoButton)


def _acquire_ost_ref(win: MainWindow, img_x: float, img_y: float) -> None:
    win.viewport.set_tracking_settings(TrackingSettings(enabled=True, dwell_ms=0, max_references=4))
    _move(win, img_x, img_y)
    _move(win, img_x, img_y)
    QApplication.processEvents()


def test_calibrate_all_constraint_modes_and_preview_parity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path, with_vertical_edge_at_x=255)
    monkeypatch.setattr(
        win.calibration_controller,
        "open_manual_calibration_dialog",
        lambda initial_pixel_distance=None: None,
    )
    try:
        p0_geom = win.geometry_controller.create_point(Point2D(100.0, 100.0), label="P0")
        p1_geom = win.geometry_controller.create_point(Point2D(300.0, 100.0), label="P1")
        win.geometry_controller.create_point(Point2D(400.0, 220.0), label="P_ost_h")
        win.geometry_controller.create_point(Point2D(320.0, 320.0), label="P_ost_v")

        # 1) Explicit OSNAP -> exact 200.0 px calibration distance
        win.measurement_controller.select_tool(MeasurementToolType.CALIBRATE)
        _click(win, 101.0, 101.0)
        _move(win, 299.0, 99.0)
        assert win.viewport._active_snap_result is not None  # noqa: SLF001
        assert win.viewport._active_snap_result.resolved_position == Point2D(300.0, 100.0)  # noqa: SLF001
        _click(win, 299.0, 99.0)

        assert win.calibration_controller._last_ref_points == (Point2D(100.0, 100.0), Point2D(300.0, 100.0))  # noqa: SLF001
        assert win.right_toolbar.spn_pixel_dist.value() == pytest.approx(200.0)
        cal_prov = win.calibration_controller._last_ref_geometry_provenance  # noqa: SLF001
        assert cal_prov is not None
        prov = deserialize_measurement_geometry_references(cal_prov)
        assert [p.source_geometry_id for p in prov] == [p0_geom.geometry_id, p1_geom.geometry_id]

        # 2) OST Intersection
        win.measurement_controller.select_tool(MeasurementToolType.CALIBRATE)
        _click(win, 100.0, 100.0)
        _acquire_ost_ref(win, 400.0, 220.0)
        _acquire_ost_ref(win, 320.0, 320.0)
        _click(win, 321.0, 221.0)
        p_ost = win.calibration_controller._last_ref_points  # noqa: SLF001
        assert p_ost is not None
        assert p_ost[1].x == pytest.approx(320.0, abs=1e-6)
        assert p_ost[1].y == pytest.approx(220.0, abs=1e-6)

        # 3) OST Guide
        win.measurement_controller.select_tool(MeasurementToolType.CALIBRATE)
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _click(win, 120.0, 120.0)
        _acquire_ost_ref(win, 400.0, 220.0)
        _click(win, 240.0, 222.0)
        p_guide = win.calibration_controller._last_ref_points  # noqa: SLF001
        assert p_guide is not None
        assert p_guide[1].y == pytest.approx(220.0, abs=1e-6)

        # 4) Ortho
        win.measurement_controller.select_tool(MeasurementToolType.CALIBRATE)
        win.viewport.set_tracking_settings(TrackingSettings(enabled=False))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        _click(win, 120.0, 120.0)
        _click(win, 260.0, 128.0)
        p_ortho = win.calibration_controller._last_ref_points  # noqa: SLF001
        assert p_ortho is not None
        assert p_ortho[1].y == pytest.approx(120.0, abs=1e-6)

        # 5) Raster Edge Snap when OSNAP/Ortho/OST off (CALIBRATE uses calibration_config)
        win.measurement_controller.select_tool(MeasurementToolType.CALIBRATE)
        win.viewport.set_ortho_settings(OrthoSettings(enabled=False))
        win.edge_snap_controller.calibration_config.enabled = True
        win.edge_snap_controller.calibration_config.auto_accept = True
        _click(win, 120.0, 120.0)
        _click(win, 253.0, 120.0)
        p_edge = win.calibration_controller._last_ref_points  # noqa: SLF001
        assert p_edge is not None
        assert p_edge[1].x == pytest.approx(255.0, abs=1.5)

        # 6) Raw fallback + zero-length rejection
        win.measurement_controller.select_tool(MeasurementToolType.CALIBRATE)
        win.edge_snap_controller.calibration_config.enabled = False
        _click(win, 140.0, 140.0)
        _click(win, 140.0, 140.0)
        assert win.viewport._draft_points == []  # noqa: SLF001
    finally:
        win.close()


def test_calibrate_persistence_recalibration_invalidation_and_legacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path)
    monkeypatch.setattr(
        win.calibration_controller,
        "open_manual_calibration_dialog",
        lambda initial_pixel_distance=None: None,
    )
    try:
        p0 = win.geometry_controller.create_point(Point2D(100.0, 100.0), label="P0")
        p1 = win.geometry_controller.create_point(Point2D(300.0, 100.0), label="P1")
        win.measurement_controller.select_tool(MeasurementToolType.CALIBRATE)
        _click(win, 100.0, 100.0)
        _click(win, 300.0, 100.0)

        win.right_toolbar.txt_cal_name.setText("Snapped 10x")
        win.right_toolbar.spn_ref_len.setValue(1.0)
        profile = win.calibration_controller.save_manual_calibration_from_ui()
        assert profile is not None
        assert profile.pixel_distance == pytest.approx(200.0)
        orig_refs = dict(profile.reference_dimensions["geometry_references"])
        prov = deserialize_measurement_geometry_references(orig_refs)
        assert [p.source_geometry_id for p in prov] == [p0.geometry_id, p1.geometry_id]

        # Move & delete source CAD geometries -> historical calibration record remains immutable
        win.geometry_controller.move_geometry(p0.geometry_id, 50.0, 50.0)
        win.geometry_controller.delete_geometry(p1.geometry_id)
        assert profile.reference_dimensions["geometry_references"] == orig_refs
        assert profile.pixel_distance == pytest.approx(200.0)

        # CalibrationProfile dict roundtrip & SQLite repository reload
        rehydrated = CalibrationProfile.from_dict(profile.to_dict())
        assert rehydrated.reference_dimensions["geometry_references"] == orig_refs
        repo = CalibrationProfileRepository(win.db_manager)
        db_prof = repo.get_by_id(profile.profile_id)
        assert db_prof is not None
        assert db_prof.reference_dimensions["geometry_references"] == orig_refs

        # Recalibration & invalidation preserve saved profile provenance
        win.calibration_engine._status = CalibrationStatus.INVALID  # noqa: SLF001
        assert profile.reference_dimensions["geometry_references"] == orig_refs

        # Legacy CalibrationProfile without geometry_references loads cleanly
        legacy_dict = profile.to_dict()
        legacy_dict["reference_dimensions"] = {"known_distance": 1.0, "unit": "mm"}
        legacy_prof = CalibrationProfile.from_dict(legacy_dict)
        assert "geometry_references" not in legacy_prof.reference_dimensions
    finally:
        win.close()
