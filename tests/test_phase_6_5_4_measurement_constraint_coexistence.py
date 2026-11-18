"""Focused tests for Phase 6.5.4 — Measurement Constraint Coexistence (OSNAP, OST, Ortho, Edge Snap)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType
from core.drafting_assistance import (
    MeasurementPointAcquisitionMethod,
    OrthoSettings,
    SnapSettings,
    TrackingAxis,
    TrackingSettings,
    WinningConstraint,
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
        image_id="IMG-654-MAIN",
        width=600,
        height=400,
        filename="coexistence.png",
    )
    win.image_manager._active_image = img  # noqa: SLF001
    win.image_manager._metadata = meta  # noqa: SLF001
    win.viewport.set_image(img, fit=True)
    win.geometry_controller.switch_active_image(meta, save_pending=False)
    win.viewport.set_active_tracking_image_id(meta.image_id)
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


def _acquire_ost_ref(win: MainWindow, img_x: float, img_y: float) -> None:
    _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, img_x, img_y), buttons=Qt.MouseButton.NoButton)
    win.viewport._on_ost_dwell_timeout()  # noqa: SLF001
    QApplication.processEvents()


# ----------------------------------------------------------------------
# 1. Priority Hierarchy: OSNAP > OST_INTERSECTION > OST_GUIDE > ORTHO > EDGE_SNAP > RAW
# ----------------------------------------------------------------------


def test_constraint_priority_osnap_beats_ost_and_ortho(tmp_path: Path) -> None:
    """Explicit OSNAP Circle CENTER must beat OST intersection, OST guide, and Ortho."""
    win = _make_window(tmp_path)
    try:
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=10.0))
        win.viewport.set_tracking_settings(TrackingSettings(enabled=True, dwell_ms=10))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))

        c1 = win.geometry_controller.create_circle(Point2D(100.25, 100.5), 20.0, label="C1")
        c2 = win.geometry_controller.create_circle(Point2D(300.75, 200.25), 20.0, label="C2")
        c3 = win.geometry_controller.create_circle(Point2D(300.75, 100.5), 20.0, label="C3")

        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        # Acquire OST refs on c1 and c2 -> intersection exists at (300.75, 100.5)
        _acquire_ost_ref(win, 100.25, 100.5)
        _acquire_ost_ref(win, 300.75, 200.25)
        assert len(win.viewport.tracking_manager.references) == 2

        # Click p0 at c1 center, then click near c3 center (where OST intersection ALSO exists)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 100.5, 100.5))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 100.5, 100.5))
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 301.0, 100.5), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.geometry_id == c3.geometry_id

        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 301.0, 100.5))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 301.0, 100.5))

        rec = win.measurement_engine.records[0]
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert prov[1].acquisition_method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE
        assert prov[1].winning_constraint == WinningConstraint.OSNAP.value
        assert prov[1].source_geometry_id == c3.geometry_id
    finally:
        win.close()


def test_ost_intersection_beats_single_guide_and_ost_guide_beats_ortho(tmp_path: Path) -> None:
    """Verify OST intersection > single OST guide > Ortho, and virtual intersection is not faked as geometry ref."""
    win = _make_window(tmp_path)
    try:
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=8.0))
        win.viewport.set_tracking_settings(TrackingSettings(enabled=True, dwell_ms=10))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))

        c1 = win.geometry_controller.create_circle(Point2D(100.25, 100.5), 15.0, label="C1")
        c2 = win.geometry_controller.create_circle(Point2D(300.75, 250.25), 15.0, label="C2")
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        # Acquire OST refs on c1 and c2
        _acquire_ost_ref(win, 100.25, 100.5)
        _acquire_ost_ref(win, 300.75, 250.25)

        # Point 0: click near c1 center (OSNAP)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 100.25, 100.5))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 100.25, 100.5))

        # Point 1: click near virtual intersection (300.75, 100.5) -> OST_INTERSECTION wins
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 301.5, 101.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_tracking_result is not None
        assert win.viewport.active_tracking_result.axis == TrackingAxis.INTERSECTION

        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 301.5, 101.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 301.5, 101.0))

        rec1 = win.measurement_engine.records[0]
        assert rec1.points == [Point2D(100.25, 100.5), Point2D(300.75, 100.5)]
        prov1 = deserialize_measurement_geometry_references(rec1.parameters["geometry_references"])
        assert prov1[1].acquisition_method == MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT
        assert prov1[1].winning_constraint == WinningConstraint.OST_INTERSECTION.value
        assert prov1[1].geometry_reference is None
        assert prov1[1].source_geometry_id is None
        assert len(prov1[1].tracking_reference_ids) == 2
        assert set(prov1[1].reference_geometry_ids) == {c1.geometry_id, c2.geometry_id}
        assert prov1[1].source_image_id == "IMG-654-MAIN"

        # Now test OST_GUIDE beats ORTHO:
        # Start new Distance from (50.0, 50.0), acquire OST ref on c2 (300.75, 250.25)
        _acquire_ost_ref(win, 300.75, 250.25)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 50.0, 50.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 50.0, 50.0))

        # Cursor at (200.0, 251.0): near horizontal OST guide y=250.25 (not Ortho from y=50)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 200.0, 251.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 200.0, 251.0))

        rec2 = win.measurement_engine.records[1]
        assert rec2.points[1].y == pytest.approx(250.25)
        prov2 = deserialize_measurement_geometry_references(rec2.parameters["geometry_references"])
        assert prov2[0].acquisition_method == MeasurementPointAcquisitionMethod.RAW
        assert prov2[1].acquisition_method == MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT
        assert prov2[1].winning_constraint == WinningConstraint.OST_GUIDE.value
        assert prov2[1].reference_geometry_ids == (c2.geometry_id,)
    finally:
        win.close()


def test_ortho_constraint_and_persistence_and_edge_snap_axis_preservation(tmp_path: Path) -> None:
    """Verify Ortho constrains Distance, preserves constrained axis with Edge Snap, and persists provenance."""
    win = _make_window(tmp_path, with_vertical_edge_at_x=350)
    try:
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.viewport.set_tracking_settings(TrackingSettings(enabled=False))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        win.edge_snap_controller.measurement_config.enabled = True
        win.edge_snap_controller.measurement_config.auto_accept = True

        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        # Point 0 at (100.0, 200.5)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 100.0, 200.5))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 100.0, 200.5))

        # Point 1 near vertical edge at x=350, slightly off-horizontal at y=210.0 ->
        # Ortho locks y=200.5, Edge Snap refines x -> 350.0 while keeping y=200.5!
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 353.0, 210.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 353.0, 210.0))

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.points[0].x == pytest.approx(100.0)
        assert rec.points[0].y == pytest.approx(200.5)
        assert rec.points[1].x == pytest.approx(350.0, abs=1.5)
        assert rec.points[1].y == pytest.approx(rec.points[0].y)

        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert prov[1].acquisition_method == MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT
        assert prov[1].winning_constraint == WinningConstraint.ORTHO.value
        assert prov[1].source_image_id == "IMG-654-MAIN"

        # Save & reload project preserves Ortho provenance
        proj_repo = ProjectRepository(win.db_manager)
        proj = proj_repo.create_project("Phase 6.5.4 Ortho")
        proj_repo.save_workspace_to_project(
            proj.project_id,
            image_metadata=win.image_manager.metadata,
            measurements=list(win.measurement_engine.records),
        )
        loaded = proj_repo.load_project_snapshot(proj.project_id)
        loaded_prov = deserialize_measurement_geometry_references(
            loaded.measurements[0].parameters["geometry_references"]
        )
        assert loaded_prov[1].acquisition_method == MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT
        assert loaded_prov[1].winning_constraint == WinningConstraint.ORTHO.value
    finally:
        win.close()


# ----------------------------------------------------------------------
# 2. Lifecycle, Cancellation, Raw Fallback & Zoom/Tolerance Consistency
# ----------------------------------------------------------------------


def test_lifecycle_cancellation_image_switch_raw_fallback_and_zoom_tolerance(tmp_path: Path) -> None:
    """Verify Escape/right-click/image-switch clear OST/Ortho state, raw mode works, and zoom tolerance holds."""
    win = _make_window(tmp_path)
    try:
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=8.0))
        win.viewport.set_tracking_settings(TrackingSettings(enabled=True, dwell_ms=10))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        win.geometry_controller.create_circle(Point2D(200.125, 200.875), 100.0)
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        # 1) Logical-pixel tolerance consistency across multiple zoom levels
        for zoom in (0.5, 1.0, 4.0, 8.0):
            win.viewport.transform.set_transform(zoom, 0.0, 0.0)
            # 4 logical viewport px away -> snaps
            vp_near = QPointF(200.125 * zoom + 4.0, 200.875 * zoom)
            _mouse_event(win, QMouseEvent.Type.MouseMove, vp_near, buttons=Qt.MouseButton.NoButton)
            assert win.viewport.active_snap_result is not None
            assert win.viewport.active_snap_result.resolved_position == Point2D(200.125, 200.875)
            # 12 logical viewport px away -> outside 8.0 px tolerance
            vp_far = QPointF(200.125 * zoom + 12.0, 200.875 * zoom)
            _mouse_event(win, QMouseEvent.Type.MouseMove, vp_far, buttons=Qt.MouseButton.NoButton)
            assert win.viewport.active_snap_result is None

        win.viewport.fit_to_window()

        # 2) Escape clears both draft and OST references
        _acquire_ost_ref(win, 200.125, 200.875)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 100.0, 100.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 100.0, 100.0))
        assert len(win.viewport.tracking_manager.references) == 1
        win.viewport.keyPressEvent(
            QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        )
        QApplication.processEvents()
        assert len(win.viewport.tracking_manager.references) == 0
        assert len(win.viewport._draft_points) == 0

        # 3) Image switch clears temporary tracking and draft
        _acquire_ost_ref(win, 200.125, 200.875)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 100.0, 100.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 100.0, 100.0))
        img2 = ImageMetadata(image_id="IMG-654-B", width=600, height=400, filename="b.png")
        win.geometry_controller.switch_active_image(img2, save_pending=False)
        assert len(win.viewport.tracking_manager.references) == 0
        assert len(win.viewport._draft_points) == 0

        # 4) Raw Distance when all drafting assistance features are disabled
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.viewport.set_tracking_settings(TrackingSettings(enabled=False))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=False))
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 50.0, 60.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 50.0, 60.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 150.0, 160.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 150.0, 160.0))
        assert len(win.measurement_engine.records) == 1
        assert "geometry_references" not in win.measurement_engine.records[0].parameters
    finally:
        win.close()
