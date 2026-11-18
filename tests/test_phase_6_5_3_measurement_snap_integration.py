"""Focused integration and regression tests for Phase 6.5.3 — Measurement Snap Integration."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationStatus
from core.drafting_assistance import (
    MeasurementPointAcquisitionMethod,
    SnapMode,
    SnapSettings,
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
        image_id="IMG-653-MAIN",
        width=600,
        height=400,
        filename="bore_pair.png",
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


# ----------------------------------------------------------------------
# 1. Acquisition, Settings & Eligibility
# ----------------------------------------------------------------------


def test_distance_circle_center_snap_acquisition_settings_and_eligibility(tmp_path: Path) -> None:
    """Verify Circle CENTER snap, CENTER mode toggle, global OSNAP toggle, hidden/locked rules, and fractional coords."""
    win = _make_window(tmp_path)
    try:
        c_a = win.geometry_controller.create_circle(
            Point2D(150.375, 200.625), 35.0, label="Bore A"
        )
        c_b = win.geometry_controller.create_circle(
            Point2D(400.875, 200.625), 42.0, label="Bore B"
        )
        win.geometry_controller.set_locked(c_b.geometry_id, True)

        c_hidden = win.geometry_controller.create_circle(
            Point2D(275.0, 100.0), 20.0, label="Hidden Bore"
        )
        win.geometry_controller.set_visibility(c_hidden.geometry_id, False)

        # 1) Hidden circle is excluded
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 275.5, 100.5), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is None

        # 2) PERPENDICULAR / TANGENT do not trigger on Point 0 (missing reference_point)
        win.geometry_controller.create_line(Point2D(250.0, 250.0), Point2D(350.0, 250.0), label="Ln")
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 275.0, 250.5), buttons=Qt.MouseButton.NoButton)
        assert (
            win.viewport.active_snap_result is None
            or win.viewport.active_snap_result.snap_mode not in (SnapMode.PERPENDICULAR, SnapMode.TANGENT)
        )

        # 3) Hover near Bore A center -> snaps with exact fractional coordinates
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 152.0, 202.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.snapped is True
        assert win.viewport.active_snap_result.snap_mode == SnapMode.CENTER
        assert win.viewport.active_snap_result.geometry_id == c_a.geometry_id
        assert win.viewport.active_snap_result.resolved_position == Point2D(150.375, 200.625)

        # 4) CENTER mode disabled prevents geometric center snapping
        modes_no_center = dict(win.viewport.osnap_settings.enabled_modes)
        modes_no_center[SnapMode.CENTER] = False
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, enabled_modes=modes_no_center))
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 152.0, 202.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is None

        # 5) Global OSNAP disabled prevents geometric snapping
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 401.0, 201.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is None

        # 6) Re-enable OSNAP -> locked circle Bore B remains eligible
        win.viewport.set_osnap_settings(SnapSettings(enabled=True))
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 401.0, 201.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.geometry_id == c_b.geometry_id
        assert win.viewport.active_snap_result.resolved_position == Point2D(400.875, 200.625)
    finally:
        win.close()


# ----------------------------------------------------------------------
# 2. Two-Point Provenance, Mixed Acquisition, Commit & Historical Integrity
# ----------------------------------------------------------------------


def test_distance_two_circle_centers_commit_persistence_and_historical_integrity(tmp_path: Path) -> None:
    """Verify full Distance workflow across two circle centers, persistence, and post-commit immutability."""
    win = _make_window(tmp_path)
    try:
        prof = win.calibration_engine.create_profile(
            profile_name="10x Cal",
            reference_distance=100.0,
            pixel_distance=200.0,  # 0.5 um/px
            unit=MeasurementUnit.MICROMETER,
            camera_identifier="Synthetic",
            resolution=(600, 400),
            set_active=True,
        )
        assert prof is not None

        c1 = win.geometry_controller.create_circle(
            Point2D(120.25, 180.5), 30.0, label="Bore 1"
        )
        c2 = win.geometry_controller.create_circle(
            Point2D(320.75, 180.5), 45.0, label="Bore 2"
        )

        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        # Click near Bore 1 center and Bore 2 rim (rim triggers CENTER snap as well)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 121.0, 181.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 121.0, 181.0))
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 321.0, 181.0), buttons=Qt.MouseButton.NoButton)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 321.0, 181.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 321.0, 181.0))

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.measurement_type == MeasurementToolType.DISTANCE
        assert rec.points == [Point2D(120.25, 180.5), Point2D(320.75, 180.5)]
        assert rec.pixel_value == pytest.approx(200.5)
        assert rec.physical_value == pytest.approx(100.25)

        assert "geometry_references" in rec.parameters
        prov_list = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert len(prov_list) == 2
        assert prov_list[0].point_index == 0
        assert prov_list[0].acquisition_method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE
        assert prov_list[0].source_geometry_id == c1.geometry_id
        assert prov_list[0].source_image_id == "IMG-653-MAIN"
        assert prov_list[0].snap_mode == SnapMode.CENTER
        assert prov_list[0].original_geometry_definition == {
            "center": {"x": 120.25, "y": 180.5},
            "radius": 30.0,
        }

        assert prov_list[1].point_index == 1
        assert prov_list[1].acquisition_method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE
        assert prov_list[1].source_geometry_id == c2.geometry_id
        assert prov_list[1].source_image_id == "IMG-653-MAIN"
        assert prov_list[1].snap_mode == SnapMode.CENTER
        assert prov_list[1].reference_id != prov_list[0].reference_id

        # Mutate & delete source circles -> committed measurement and snapshots remain intact
        win.geometry_controller.move_geometry(c1.geometry_id, 50.0, 50.0)
        win.geometry_controller.resize_geometry(c2.geometry_id, 1, Point2D(400.0, 180.5))
        win.geometry_controller.update_properties(c1.geometry_id, label="Renamed Bore 1")
        win.geometry_controller.set_visibility(c2.geometry_id, False)
        win.geometry_controller.delete_geometry(c1.geometry_id)
        win.geometry_controller.delete_geometry(c2.geometry_id)

        assert rec.points == [Point2D(120.25, 180.5), Point2D(320.75, 180.5)]
        assert rec.pixel_value == pytest.approx(200.5)
        assert rec.physical_value == pytest.approx(100.25)
        rehydrated = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert rehydrated[0].source_geometry_id == c1.geometry_id
        assert rehydrated[0].source_geometry_snapshot.label == "Bore 1"
        assert rehydrated[1].source_geometry_id == c2.geometry_id

        # Project Save / Load preserves geometry_references provenance
        proj_repo = ProjectRepository(win.db_manager)
        proj = proj_repo.create_project("Phase 6.5.3 Bore Pitch")
        proj_repo.save_workspace_to_project(
            proj.project_id,
            image_metadata=win.image_manager.metadata,
            measurements=list(win.measurement_engine.records),
            active_calibration_profile_id=prof.profile_id,
        )
        loaded = proj_repo.load_project_snapshot(proj.project_id)
        assert len(loaded.measurements) == 1
        loaded_prov = deserialize_measurement_geometry_references(
            loaded.measurements[0].parameters["geometry_references"]
        )
        assert loaded_prov == rehydrated
    finally:
        win.close()


def test_mixed_acquisition_geometry_ref_plus_edge_snap_and_precedence(tmp_path: Path) -> None:
    """Verify geometric reference takes precedence over Edge Snap, and mixed point provenance is preserved."""
    win = _make_window(tmp_path, with_vertical_edge_at_x=350)
    try:
        # Enable Raster Edge Snap with auto_accept=True
        win.edge_snap_controller.measurement_config.enabled = True
        win.edge_snap_controller.measurement_config.auto_accept = True

        # Circle centered near x=150 (no image edge there; bore interior)
        c1 = win.geometry_controller.create_circle(Point2D(150.0, 200.0), 30.0, label="Bore")
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        # Point 0: click near Circle center -> OSNAP CENTER wins over Edge Snap
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 151.0, 199.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 151.0, 199.0))

        # Point 1: click near vertical edge at x=350 (no circle there) -> Edge Snap runs
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 353.0, 200.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 353.0, 200.0))

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.points[0] == Point2D(150.0, 200.0)
        assert rec.points[1].x == pytest.approx(350.0, abs=1.5)
        assert "edge_snapping" in rec.parameters
        assert "geometry_references" in rec.parameters

        prov_list = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert len(prov_list) == 2
        assert prov_list[0].acquisition_method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE
        assert prov_list[0].source_geometry_id == c1.geometry_id
        assert prov_list[1].acquisition_method == MeasurementPointAcquisitionMethod.EDGE_SNAP
        assert prov_list[1].source_geometry_id is None
    finally:
        win.close()


# ----------------------------------------------------------------------
# 3. Preview Behavior & Calibration Validity
# ----------------------------------------------------------------------


def test_live_preview_uses_resolved_coordinates_and_respects_calibration_validity(tmp_path: Path) -> None:
    """Verify preview uses resolved snap point, displays physical distance when valid, and hides it when invalid."""
    win = _make_window(tmp_path)
    try:
        win.calibration_engine.create_profile(
            profile_name="Valid Cal",
            reference_distance=100.0,
            pixel_distance=100.0,  # 1.0 um/px
            unit=MeasurementUnit.MICROMETER,
            camera_identifier="Synthetic",
            resolution=(600, 400),
            set_active=True,
        )
        win.geometry_controller.create_circle(Point2D(100.0, 200.0), 25.0)
        win.geometry_controller.create_circle(Point2D(300.0, 200.0), 25.0)
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        # Acquire point 1 at (100, 200), hover near (300, 200)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 101.0, 201.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 101.0, 201.0))
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 302.0, 202.0), buttons=Qt.MouseButton.NoButton)

        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.resolved_position == Point2D(300.0, 200.0)

        # Render paintEvent into QPixmap to exercise _draw_draft_preview without creating records
        pixmap = QPixmap(win.viewport.size())
        win.viewport.render(pixmap)
        assert len(win.measurement_engine.records) == 0

        # Valid calibration provider returns valid snapshot
        snap, unit, is_valid = win.measurement_controller._provide_preview_calibration()
        assert is_valid is True
        assert snap is not None
        assert unit == MeasurementUnit.MICROMETER

        # Invalidate calibration -> preview provider must report invalid so no physical unit is shown
        win.calibration_engine._status = CalibrationStatus.INVALID  # noqa: SLF001
        snap_inv, unit_inv, is_valid_inv = win.measurement_controller._provide_preview_calibration()
        assert is_valid_inv is False
        assert snap_inv is None
        assert unit_inv is None
        win.viewport.render(pixmap)
        assert len(win.measurement_engine.records) == 0
    finally:
        win.close()


# ----------------------------------------------------------------------
# 4. Cancellation, Image Switch, Tool Switch & Uncommitted Invalidation
# ----------------------------------------------------------------------


def test_cancellation_tool_switch_image_switch_and_uncommitted_invalidation(tmp_path: Path) -> None:
    """Verify Escape, right-click, tool switch, image switch, and mid-draft geometry deletion."""
    win = _make_window(tmp_path)
    try:
        c1 = win.geometry_controller.create_circle(Point2D(100.0, 150.0), 25.0)
        c2 = win.geometry_controller.create_circle(Point2D(250.0, 150.0), 25.0)
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        # 1) Escape cancellation
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 101.0, 150.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 101.0, 150.0))
        assert len(win.viewport._draft_points) == 1
        win.viewport.keyPressEvent(
            QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        )
        QApplication.processEvents()
        assert len(win.viewport._draft_points) == 0
        assert len(win.measurement_engine.records) == 0

        # 2) Right-click cancellation
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 101.0, 150.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 101.0, 150.0))
        assert len(win.viewport._draft_points) == 1
        _mouse_event(
            win,
            QMouseEvent.Type.MouseButtonPress,
            _vp_point(win, 200.0, 200.0),
            button=Qt.MouseButton.RightButton,
            buttons=Qt.MouseButton.RightButton,
        )
        assert len(win.viewport._draft_points) == 0
        assert len(win.measurement_engine.records) == 0

        # 3) Tool switching clears temporary acquisition state
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 101.0, 150.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 101.0, 150.0))
        win.measurement_controller.select_tool(MeasurementToolType.RECTANGLE)
        assert len(win.viewport._draft_points) == 0
        assert len(win.viewport._measurement_draft_provenance) == 0

        # 4) Deleting first circle mid-draft rejects silent commit on second click
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 101.0, 150.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 101.0, 150.0))
        assert len(win.viewport._draft_points) == 1
        win.geometry_controller.delete_geometry(c1.geometry_id)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 250.0, 150.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 250.0, 150.0))
        assert len(win.viewport._draft_points) == 0
        assert len(win.measurement_engine.records) == 0

        # 5) Image switching invalidates temporary references
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 250.0, 150.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 250.0, 150.0))
        assert len(win.viewport._draft_points) == 1
        img2 = ImageMetadata(image_id="IMG-653-OTHER", width=600, height=400, filename="other.png")
        win.geometry_controller.switch_active_image(img2, save_pending=False)
        assert len(win.viewport._draft_points) == 0
        assert len(win.viewport._measurement_draft_provenance) == 0
        assert len(win.measurement_engine.records) == 0
    finally:
        win.close()


# ----------------------------------------------------------------------
# 5. Special Regression: _recompute_in_place() & Undo/Redo
# ----------------------------------------------------------------------


def test_recompute_in_place_and_calibration_sync_preserve_geometry_references(tmp_path: Path) -> None:
    """Explicitly test MeasurementEngine._recompute_in_place() and calibration sync preserve provenance."""
    win = _make_window(tmp_path)
    try:
        win.geometry_controller.create_circle(Point2D(100.0, 100.0), 20.0, label="C1")
        win.geometry_controller.create_circle(Point2D(300.0, 100.0), 20.0, label="C2")
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 100.5, 100.5))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 100.5, 100.5))
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 300.5, 100.5))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 300.5, 100.5))

        rec = win.measurement_engine.records[0]
        original_geom_refs = dict(rec.parameters["geometry_references"])

        # Directly invoke _recompute_in_place()
        win.measurement_engine._recompute_in_place(  # noqa: SLF001
            rec, list(rec.points), calibration_profile=None
        )
        assert "geometry_references" in rec.parameters
        assert rec.parameters["geometry_references"] == original_geom_refs

        # Apply calibration sync -> provenance must remain intact
        prof = win.calibration_engine.create_profile(
            profile_name="20x",
            reference_distance=50.0,
            pixel_distance=200.0,
            unit=MeasurementUnit.MICROMETER,
            camera_identifier="Synthetic",
            resolution=(600, 400),
            set_active=True,
        )
        win.measurement_engine.sync_calibration_preserving_snapshots(prof)
        assert rec.parameters["geometry_references"] == original_geom_refs
        assert rec.physical_value == pytest.approx(50.0)
    finally:
        win.close()
