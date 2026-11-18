"""Focused tests for Phase 6.6.2 — Distance Geometry Reference Expansion."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationStatus
from core.drafting_assistance import (
    MeasurementPointAcquisitionMethod,
    OrthoSettings,
    SnapMode,
    SnapSettings,
    TrackingSettings,
    deserialize_measurement_geometry_references,
)
from core.geometry_overlay import GeometryType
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
        image_id="IMG-662-MAIN",
        width=600,
        height=400,
        filename="geom_expand.png",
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


def _click_distance_pair(
    win: MainWindow, p0_img: tuple[float, float], p1_img: tuple[float, float]
) -> None:
    _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, *p0_img), buttons=Qt.MouseButton.NoButton)
    _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, *p0_img))
    _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, *p0_img))
    _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, *p1_img), buttons=Qt.MouseButton.NoButton)
    _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, *p1_img))
    _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, *p1_img))


# ----------------------------------------------------------------------
# 1. All Supported Geometry Types & Discrete Snap Modes
# ----------------------------------------------------------------------


def test_all_four_geometry_types_and_five_discrete_snap_modes(tmp_path: Path) -> None:
    """Verify Point, Line, Circle, Rectangle with ENDPOINT, MIDPOINT, CENTER, QUADRANT, INTERSECTION."""
    win = _make_window(tmp_path)
    try:
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=8.0))
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        pt = win.geometry_controller.create_point(Point2D(50.25, 60.75), label="Pt1")
        ln1 = win.geometry_controller.create_line(
            Point2D(100.0, 100.0), Point2D(200.0, 100.0), label="Ln1"
        )
        ln2 = win.geometry_controller.create_line(
            Point2D(150.0, 50.0), Point2D(150.0, 150.0), label="Ln2"
        )
        circ = win.geometry_controller.create_circle(
            Point2D(300.5, 200.5), 40.0, label="Circ1"
        )
        rect = win.geometry_controller.create_rectangle(
            Point2D(400.0, 100.0), 80.0, 60.0, label="Rect1"
        )

        # 1) Point.ENDPOINT -> Line.ENDPOINT
        _click_distance_pair(win, (51.0, 61.0), (101.0, 101.0))
        r1 = win.measurement_engine.records[-1]
        assert r1.points == [Point2D(50.25, 60.75), Point2D(100.0, 100.0)]
        p1 = deserialize_measurement_geometry_references(r1.parameters["geometry_references"])
        assert p1[0].geometry_type == GeometryType.POINT
        assert p1[0].snap_mode == SnapMode.ENDPOINT
        assert p1[0].source_geometry_id == pt.geometry_id
        assert p1[1].geometry_type == GeometryType.LINE
        assert p1[1].snap_mode == SnapMode.ENDPOINT
        assert p1[1].source_geometry_id == ln1.geometry_id

        # 2) Line/Line INTERSECTION at (150, 100) beats Line.MIDPOINT (150, 100) deterministically
        #    -> Circle.QUADRANT at 0 deg (340.5, 200.5)
        _click_distance_pair(win, (150.5, 100.5), (340.0, 200.5))
        r2 = win.measurement_engine.records[-1]
        assert r2.points == [Point2D(150.0, 100.0), Point2D(340.5, 200.5)]
        p2 = deserialize_measurement_geometry_references(r2.parameters["geometry_references"])
        assert p2[0].snap_mode == SnapMode.INTERSECTION
        assert p2[0].geometry_reference is not None
        assert {p2[0].source_geometry_id, p2[0].geometry_reference.secondary_geometry_id} == {
            ln1.geometry_id,
            ln2.geometry_id,
        }
        assert p2[1].geometry_type == GeometryType.CIRCLE
        assert p2[1].snap_mode == SnapMode.QUADRANT
        assert p2[1].source_geometry_id == circ.geometry_id

        # 3) Rectangle.ENDPOINT (corner 480, 160) -> Rectangle.CENTER (440, 130)
        _click_distance_pair(win, (479.5, 159.5), (440.5, 130.5))
        r3 = win.measurement_engine.records[-1]
        assert r3.points == [Point2D(480.0, 160.0), Point2D(440.0, 130.0)]
        assert r3.pixel_value == pytest.approx(50.0)
        p3 = deserialize_measurement_geometry_references(r3.parameters["geometry_references"])
        assert p3[0].geometry_type == GeometryType.RECTANGLE
        assert p3[0].snap_mode == SnapMode.ENDPOINT
        assert p3[1].geometry_type == GeometryType.RECTANGLE
        assert p3[1].snap_mode == SnapMode.CENTER

        # 4) Rectangle.MIDPOINT (top edge 440, 100) -> Line.MIDPOINT (with INTERSECTION disabled)
        modes = dict(win.viewport.osnap_settings.enabled_modes)
        modes[SnapMode.INTERSECTION] = False
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, enabled_modes=modes))
        _click_distance_pair(win, (440.5, 100.5), (150.5, 100.5))
        r4 = win.measurement_engine.records[-1]
        assert r4.points == [Point2D(440.0, 100.0), Point2D(150.0, 100.0)]
        p4 = deserialize_measurement_geometry_references(r4.parameters["geometry_references"])
        assert p4[0].geometry_type == GeometryType.RECTANGLE
        assert p4[0].snap_mode == SnapMode.MIDPOINT
        assert p4[1].geometry_type == GeometryType.LINE
        assert p4[1].snap_mode == SnapMode.MIDPOINT
    finally:
        win.close()


# ----------------------------------------------------------------------
# 2. Exclusions, Invalid/Unavailable Candidates, Mixed Acquisition & Preview Parity
# ----------------------------------------------------------------------


def test_excluded_modes_no_artificial_intersections_mixed_and_preview_parity(tmp_path: Path) -> None:
    """Verify PERPENDICULAR/TANGENT/NEAREST are excluded, no artificial intersections, and preview==commit."""
    win = _make_window(tmp_path, with_vertical_edge_at_x=350)
    try:
        # Enable ALL OSNAP modes globally to confirm DISTANCE filters out PERPENDICULAR/TANGENT/NEAREST
        all_modes = {m: True for m in SnapMode}
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, enabled_modes=all_modes, tolerance_px=8.0))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        win.edge_snap_controller.measurement_config.enabled = True
        win.edge_snap_controller.measurement_config.auto_accept = True

        # Two parallel non-intersecting lines (close, 4 px apart -> no artificial intersection)
        l_top = win.geometry_controller.create_line(Point2D(100.0, 100.0), Point2D(250.0, 100.0))
        l_bot = win.geometry_controller.create_line(Point2D(100.0, 104.0), Point2D(250.0, 104.0))
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        # Hover between parallel non-intersecting lines -> no artificial INTERSECTION
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 130.0, 102.0), buttons=Qt.MouseButton.NoButton)
        assert (
            win.viewport.active_snap_result is None
            or win.viewport.active_snap_result.snap_mode != SnapMode.INTERSECTION
        )

        # Preview/commit parity: Point 0 snaps to Line endpoint (100, 100); Point 1 falls back to Edge Snap at x=350
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 101.0, 99.5), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is not None
        preview_p0 = win.viewport.active_snap_result.resolved_position
        assert preview_p0 == Point2D(100.0, 100.0)

        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 101.0, 99.5))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 101.0, 99.5))

        # Point 1 near vertical edge at x=350 with Ortho active -> Ortho + Edge Snap preserves y=100.0
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 352.0, 108.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 352.0, 108.0))

        rec = win.measurement_engine.records[-1]
        assert rec.points[0] == preview_p0
        assert rec.points[1].x == pytest.approx(350.0, abs=1.5)
        assert rec.points[1].y == pytest.approx(100.0)
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert prov[0].acquisition_method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE
        assert prov[0].source_geometry_id == l_top.geometry_id
        assert prov[1].acquisition_method == MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT
    finally:
        win.close()


# ----------------------------------------------------------------------
# 3. Historical Integrity, Persistence, Undo/Redo, Calibration & QC
# ----------------------------------------------------------------------


def test_historical_integrity_persistence_undo_redo_and_qc_for_expanded_refs(tmp_path: Path) -> None:
    """Verify Rectangle/Line references survive mutation, deletion, calibration change, undo/redo, DB save/load, and QC."""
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
        rect = win.geometry_controller.create_rectangle(Point2D(100.0, 100.0), 80.0, 40.0, label="Pad")
        line = win.geometry_controller.create_line(Point2D(280.0, 100.0), Point2D(280.0, 200.0), label="Edge")

        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)
        # Snap Rect top-left (100, 100) -> Line midpoint (280, 150)
        _click_distance_pair(win, (101.0, 101.0), (280.5, 150.5))

        rec = win.measurement_engine.records[0]
        assert rec.points == [Point2D(100.0, 100.0), Point2D(280.0, 150.0)]
        orig_geom_refs = dict(rec.parameters["geometry_references"])

        # Associate with QC Inspection
        _p, ver = win.inspection_controller.engine.create_profile(
            "QC-662",
            "Pad Spec",
            characteristics=[
                {
                    "characteristic_code": "D1",
                    "characteristic_name": "Pad-to-Edge",
                    "measurement_type": MeasurementToolType.DISTANCE,
                    "nominal_value": 186.8,
                    "lower_tolerance": -10.0,
                    "upper_tolerance": 10.0,
                    "unit": MeasurementUnit.MICROMETER,
                }
            ],
        )
        batch, _, sessions = win.inspection_controller.engine.create_batch("B-662", ver.id, sample_count=1)
        att, _ev = win.inspection_controller.engine.associate_measurement_attempt(
            sessions[0].id, ver.characteristics[0].id, rec
        )
        assert att.provenance["geometry_references"] == orig_geom_refs

        # Mutate & delete source geometries
        win.geometry_controller.move_geometry(rect.geometry_id, 40.0, 40.0)
        win.geometry_controller.delete_geometry(line.geometry_id)
        assert rec.points == [Point2D(100.0, 100.0), Point2D(280.0, 150.0)]
        assert rec.parameters["geometry_references"] == orig_geom_refs

        # Calibration invalidation & restoration + Undo/Redo
        win.calibration_engine._status = CalibrationStatus.INVALID  # noqa: SLF001
        win.measurement_engine.sync_calibration_preserving_snapshots(None)
        assert rec.parameters["geometry_references"] == orig_geom_refs

        win.measurement_controller.undo()
        assert len(win.measurement_engine.records) == 0
        win.measurement_controller.redo()
        assert len(win.measurement_engine.records) == 1
        assert win.measurement_engine.records[0].parameters["geometry_references"] == orig_geom_refs

        # Save & reload project
        proj_repo = ProjectRepository(win.db_manager)
        proj = proj_repo.create_project("Phase 6.6.2 Persist")
        proj_repo.save_workspace_to_project(
            proj.project_id,
            image_metadata=win.image_manager.metadata,
            measurements=list(win.measurement_engine.records),
            active_calibration_profile_id=prof.profile_id,
        )
        loaded = proj_repo.load_project_snapshot(proj.project_id)
        assert len(loaded.measurements) == 1
        assert loaded.measurements[0].parameters["geometry_references"] == orig_geom_refs
    finally:
        win.close()
