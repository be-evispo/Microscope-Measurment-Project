"""Phase 6.6.9 tests: Consolidated constraint dispatch (click & drag-and-release)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.drafting_assistance import (
    MeasurementPointAcquisitionMethod,
    OrthoSettings,
    SnapSettings,
    TrackingSettings,
    deserialize_measurement_geometry_references,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from database.repositories import ProjectRepository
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
        image_id="IMG-6692-MAIN",
        width=600,
        height=400,
        filename="phase6692.png",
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


def _drag_release(
    win: MainWindow,
    p0_img: tuple[float, float],
    p1_img: tuple[float, float],
) -> None:
    p0_vp = _vp_point(win, *p0_img)
    p1_vp = _vp_point(win, *p1_img)
    _mouse_event(win, QEvent.Type.MouseMove, p0_vp, buttons=Qt.MouseButton.NoButton)
    _mouse_event(win, QEvent.Type.MouseButtonPress, p0_vp)
    _mouse_event(win, QEvent.Type.MouseMove, p1_vp)
    _mouse_event(win, QEvent.Type.MouseButtonRelease, p1_vp, buttons=Qt.MouseButton.NoButton)


def _acquire_ost_ref(win: MainWindow, img_x: float, img_y: float) -> None:
    win.viewport.set_tracking_settings(TrackingSettings(enabled=True, dwell_ms=0, max_references=4))
    _move(win, img_x, img_y)
    _move(win, img_x, img_y)
    QApplication.processEvents()


@pytest.mark.parametrize("use_drag", [False, True])
def test_click_and_drag_release_dispatch_all_constraint_modes(
    tmp_path: Path, use_drag: bool
) -> None:
    win = _make_window(tmp_path, with_vertical_edge_at_x=255)
    try:
        p0_geom = win.geometry_controller.create_point(Point2D(100.25, 100.5), label="P0")
        p1_osnap = win.geometry_controller.create_point(Point2D(250.0, 100.5), label="P1_osnap")
        win.geometry_controller.create_point(Point2D(400.0, 220.0), label="P_ost_h")
        win.geometry_controller.create_point(Point2D(320.0, 320.0), label="P_ost_v")
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        def acquire_pair(a: tuple[float, float], b: tuple[float, float]) -> None:
            if use_drag:
                _drag_release(win, a, b)
            else:
                _click(win, *a)
                _click(win, *b)

        # 1) Explicit OSNAP beats Edge Snap (x=255)
        win.edge_snap_controller.measurement_config.enabled = True
        win.edge_snap_controller.measurement_config.auto_accept = True
        acquire_pair((100.25, 100.5), (252.0, 101.0))
        r1 = win.measurement_engine.records[0]
        assert r1.points == [Point2D(100.25, 100.5), Point2D(250.0, 100.5)]
        prov1 = deserialize_measurement_geometry_references(r1.parameters["geometry_references"])
        assert prov1[0].source_geometry_id == p0_geom.geometry_id
        assert prov1[1].source_geometry_id == p1_osnap.geometry_id

        # 2) OST Intersection (320, 220)
        _acquire_ost_ref(win, 400.0, 220.0)
        _acquire_ost_ref(win, 320.0, 320.0)
        acquire_pair((100.25, 100.5), (321.0, 221.0))
        r2 = win.measurement_engine.records[1]
        assert r2.points[1].x == pytest.approx(320.0, abs=1e-6)
        assert r2.points[1].y == pytest.approx(220.0, abs=1e-6)
        prov2 = deserialize_measurement_geometry_references(r2.parameters["geometry_references"])
        assert prov2[1].acquisition_method == MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT

        # 3) Ortho (OST off, OSNAP off, EdgeSnap off)
        win.viewport.set_tracking_settings(TrackingSettings(enabled=False))
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        win.edge_snap_controller.measurement_config.enabled = False
        acquire_pair((120.0, 120.0), (240.0, 128.0))
        r3 = win.measurement_engine.records[2]
        assert r3.points[1].y == pytest.approx(120.0, abs=1e-6)
        prov3 = deserialize_measurement_geometry_references(r3.parameters["geometry_references"])
        assert prov3[1].acquisition_method == MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT

        # 4) Raster Edge Snap when OSNAP/Ortho/OST off
        win.viewport.set_ortho_settings(OrthoSettings(enabled=False))
        win.edge_snap_controller.measurement_config.enabled = True
        acquire_pair((120.0, 120.0), (253.0, 120.0))
        r4 = win.measurement_engine.records[3]
        assert r4.points[1].x == pytest.approx(255.0, abs=1.5)
        assert win.viewport.last_measurement_commit_provenance[1].acquisition_method == (
            MeasurementPointAcquisitionMethod.EDGE_SNAP
        )
    finally:
        win.close()


def test_consolidated_dispatch_preserves_persistence_undo_and_qc(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        prof = win.calibration_engine.create_profile(
            profile_name="10x Cal",
            reference_distance=100.0,
            pixel_distance=100.0,
            unit=MeasurementUnit.MICROMETER,
            camera_identifier="Synthetic",
            resolution=(600, 400),
            set_active=True,
        )
        win.geometry_controller.create_point(Point2D(100.0, 100.0), label="P0")
        win.geometry_controller.create_point(Point2D(250.0, 100.0), label="P1")
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)
        _drag_release(win, (100.0, 100.0), (250.0, 100.0))

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        orig_refs = dict(rec.parameters["geometry_references"])

        proj_repo = ProjectRepository(win.db_manager)
        proj = proj_repo.create_project("Phase 6.6.9 Drag")
        proj_repo.save_workspace_to_project(
            proj.project_id,
            image_metadata=win.image_manager.metadata,
            measurements=[rec],
            active_calibration_profile_id=prof.profile_id,
        )
        loaded = proj_repo.load_project_snapshot(proj.project_id)
        assert loaded.measurements[0].parameters["geometry_references"] == orig_refs

        win.measurement_controller.undo()
        assert len(win.measurement_engine.records) == 0
        win.measurement_controller.redo()
        assert len(win.measurement_engine.records) == 1
        assert win.measurement_engine.records[0].parameters["geometry_references"] == orig_refs
    finally:
        win.close()
