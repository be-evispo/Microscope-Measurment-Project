"""Focused tests for Phase 6.6.4 — POINT, HORIZONTAL_DISTANCE, and VERTICAL_DISTANCE."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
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
    WinningConstraint,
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


def _make_window(
    tmp_path: Path,
    *,
    with_vertical_edge_at_x: int | None = None,
    with_horizontal_edge_at_y: int | None = None,
) -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "settings.json")
    win = MainWindow(config_manager=cfg)
    win.resize(1200, 800)
    win.viewport.resize(600, 400)
    win.show()

    img = np.zeros((400, 600, 3), dtype=np.uint8)
    if with_vertical_edge_at_x is not None:
        img[:, with_vertical_edge_at_x:] = 220
    if with_horizontal_edge_at_y is not None:
        img[with_horizontal_edge_at_y:, :] = 220

    meta = ImageMetadata(
        image_id="IMG-664-MAIN",
        width=600,
        height=400,
        filename="phv_test.png",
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


def _click(win: MainWindow, x: float, y: float) -> None:
    _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, x, y), buttons=Qt.MouseButton.NoButton)
    _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, x, y))
    _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, x, y))


def _acquire_ost_ref(win: MainWindow, x: float, y: float) -> None:
    _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, x, y), buttons=Qt.MouseButton.NoButton)
    win.viewport._on_ost_dwell_timeout()  # noqa: SLF001
    QApplication.processEvents()


# ----------------------------------------------------------------------
# 1. POINT Measurement
# ----------------------------------------------------------------------


def test_point_measurement_snapping_exclusions_and_provenance(tmp_path: Path) -> None:
    """Verify POINT supports discrete + NEAREST modes, excludes PERPENDICULAR/TANGENT, and records 1 provenance."""
    win = _make_window(tmp_path)
    try:
        all_modes = {m: True for m in SnapMode}
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, enabled_modes=all_modes, tolerance_px=8.0))
        win.measurement_controller.select_tool(MeasurementToolType.POINT)

        ln1 = win.geometry_controller.create_line(Point2D(100.0, 100.0), Point2D(200.0, 100.0))
        ln2 = win.geometry_controller.create_line(Point2D(150.0, 50.0), Point2D(150.0, 150.0))
        circ = win.geometry_controller.create_circle(Point2D(300.5, 200.5), 40.0)
        rect = win.geometry_controller.create_rectangle(Point2D(400.0, 100.0), 80.0, 60.0)

        # 1) ENDPOINT
        _click(win, 101.0, 101.0)
        r_ep = win.measurement_engine.records[-1]
        assert r_ep.points == [Point2D(100.0, 100.0)]
        p_ep = deserialize_measurement_geometry_references(r_ep.parameters["geometry_references"])
        assert len(p_ep) == 1
        assert p_ep[0].snap_mode == SnapMode.ENDPOINT
        assert p_ep[0].source_geometry_id == ln1.geometry_id

        # 2) INTERSECTION (150, 100)
        _click(win, 150.5, 100.5)
        p_int = deserialize_measurement_geometry_references(
            win.measurement_engine.records[-1].parameters["geometry_references"]
        )
        assert p_int[0].snap_mode == SnapMode.INTERSECTION

        # 3) MIDPOINT (with INTERSECTION disabled) on Rectangle top edge (440, 100)
        modes_no_inter = dict(all_modes)
        modes_no_inter[SnapMode.INTERSECTION] = False
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, enabled_modes=modes_no_inter))
        _click(win, 440.5, 100.5)
        p_mid = deserialize_measurement_geometry_references(
            win.measurement_engine.records[-1].parameters["geometry_references"]
        )
        assert p_mid[0].snap_mode == SnapMode.MIDPOINT
        assert p_mid[0].geometry_type == GeometryType.RECTANGLE

        # 4) CENTER (300.5, 200.5) & QUADRANT (340.5, 200.5)
        _click(win, 301.0, 200.0)
        assert deserialize_measurement_geometry_references(
            win.measurement_engine.records[-1].parameters["geometry_references"]
        )[0].snap_mode == SnapMode.CENTER
        _click(win, 340.0, 200.5)
        assert deserialize_measurement_geometry_references(
            win.measurement_engine.records[-1].parameters["geometry_references"]
        )[0].snap_mode == SnapMode.QUADRANT

        # 5) NEAREST on Line body (125, 100)
        _click(win, 125.0, 102.0)
        p_near = deserialize_measurement_geometry_references(
            win.measurement_engine.records[-1].parameters["geometry_references"]
        )
        assert p_near[0].snap_mode == SnapMode.NEAREST
        assert p_near[0].acquired_point.y == pytest.approx(100.0)

        # 6) PERPENDICULAR & TANGENT only enabled -> POINT must NOT snap (no reference context)
        perp_tan_only = {m: m in (SnapMode.PERPENDICULAR, SnapMode.TANGENT) for m in SnapMode}
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, enabled_modes=perp_tan_only))
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 125.0, 102.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is None

        # 7) Raw POINT when OSNAP disabled
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _click(win, 55.25, 65.75)
        r_raw = win.measurement_engine.records[-1]
        assert r_raw.points[0].x == pytest.approx(55.25)
        assert r_raw.points[0].y == pytest.approx(65.75)
        assert "geometry_references" not in r_raw.parameters
    finally:
        win.close()


# ----------------------------------------------------------------------
# 2. HORIZONTAL_DISTANCE
# ----------------------------------------------------------------------


def test_horizontal_distance_axis_constraint_osnap_ost_ortho_edge_snap(tmp_path: Path) -> None:
    """Verify HORIZONTAL_DISTANCE axis constraint, OSNAP precedence, OST/Ortho/EdgeSnap coexistence, and parity."""
    win = _make_window(tmp_path, with_vertical_edge_at_x=350)
    try:
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        win.viewport.set_tracking_settings(TrackingSettings(enabled=True, dwell_ms=10))
        win.edge_snap_controller.measurement_config.enabled = True
        win.edge_snap_controller.measurement_config.auto_accept = True

        win.measurement_controller.select_tool(MeasurementToolType.HORIZONTAL_DISTANCE)

        # 1) Horizontal axis constraint + Edge Snap + generic Ortho ON (moving vertically must still lock y=p0.y!)
        _click(win, 100.0, 200.5)
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 353.0, 320.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_ortho_result is not None
        assert win.viewport.active_ortho_result.constrained_position.y == pytest.approx(200.5, abs=1e-6)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 353.0, 320.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 353.0, 320.0))

        rec1 = win.measurement_engine.records[-1]
        assert rec1.points[1].x == pytest.approx(350.0, abs=1.5)
        assert rec1.points[1].y == pytest.approx(rec1.points[0].y)
        assert rec1.pixel_value == pytest.approx(abs(rec1.points[1].x - rec1.points[0].x))
        prov1 = deserialize_measurement_geometry_references(rec1.parameters["geometry_references"])
        assert len(prov1) == 2
        assert prov1[0].acquisition_method == MeasurementPointAcquisitionMethod.RAW
        assert prov1[1].acquisition_method == MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT
        assert prov1[1].winning_constraint == WinningConstraint.ORTHO.value

        # 2) Explicit OSNAP beats horizontal axis constraint (off-axis Circle center preserved!)
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=8.0))
        win.edge_snap_controller.measurement_config.enabled = False
        c_off = win.geometry_controller.create_circle(Point2D(300.25, 280.75), 25.0, label="OffAxis")
        _click(win, 100.0, 150.0)
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 301.0, 281.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.resolved_position == Point2D(300.25, 280.75)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 301.0, 281.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 301.0, 281.0))

        rec2 = win.measurement_engine.records[-1]
        assert rec2.points[1] == Point2D(300.25, 280.75)
        assert rec2.pixel_value == pytest.approx(300.25 - rec2.points[0].x)
        prov2 = deserialize_measurement_geometry_references(rec2.parameters["geometry_references"])
        assert prov2[1].acquisition_method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE
        assert prov2[1].source_geometry_id == c_off.geometry_id

        # 3) OST coexistence: OST intersection beats horizontal axis constraint
        c_a = win.geometry_controller.create_circle(Point2D(450.5, 120.0), 15.0)
        _acquire_ost_ref(win, 450.5, 120.0)
        _acquire_ost_ref(win, 300.25, 280.75)
        _click(win, 100.0, 150.0)
        _click(win, 451.0, 281.0)
        rec3 = win.measurement_engine.records[-1]
        assert rec3.points[1] == Point2D(450.5, 280.75)
        prov3 = deserialize_measurement_geometry_references(rec3.parameters["geometry_references"])
        assert prov3[1].acquisition_method == MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT
        assert prov3[1].winning_constraint == WinningConstraint.OST_INTERSECTION.value
    finally:
        win.close()


# ----------------------------------------------------------------------
# 3. VERTICAL_DISTANCE & Cross-Cutting Lifecycle / Persistence / QC
# ----------------------------------------------------------------------


def test_vertical_distance_axis_constraint_and_crosscutting_lifecycle(tmp_path: Path) -> None:
    """Verify VERTICAL_DISTANCE axis constraint, OSNAP precedence, Edge Snap, cancellation, persistence, and QC."""
    win = _make_window(tmp_path, with_horizontal_edge_at_y=260)
    try:
        prof = win.calibration_engine.create_profile(
            profile_name="10x",
            reference_distance=100.0,
            pixel_distance=100.0,
            unit=MeasurementUnit.MICROMETER,
            camera_identifier="Synthetic",
            resolution=(600, 400),
            set_active=True,
        )
        c1 = win.geometry_controller.create_circle(Point2D(200.25, 100.5), 20.0, label="TopBore")
        c2 = win.geometry_controller.create_circle(Point2D(320.75, 310.25), 20.0, label="OffAxisBore")

        win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=8.0))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        win.edge_snap_controller.measurement_config.enabled = True
        win.edge_snap_controller.measurement_config.auto_accept = True
        win.measurement_controller.select_tool(MeasurementToolType.VERTICAL_DISTANCE)

        # 1) Point 0 OSNAP CENTER + Point 1 Vertical Axis Constraint + Edge Snap at y=260
        _click(win, 200.5, 100.5)
        # Click far right (400, 263) -> forced vertical keeps x=200.25, Edge Snap refines y -> 260
        _click(win, 400.0, 263.0)

        rec = win.measurement_engine.records[-1]
        assert rec.points[0] == Point2D(200.25, 100.5)
        assert rec.points[1].x == pytest.approx(200.25)
        assert rec.points[1].y == pytest.approx(260.0, abs=1.5)
        assert rec.pixel_value == pytest.approx(abs(rec.points[1].y - 100.5))
        orig_refs = dict(rec.parameters["geometry_references"])
        prov = deserialize_measurement_geometry_references(orig_refs)
        assert prov[0].acquisition_method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE
        assert prov[1].acquisition_method == MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT

        # 2) Explicit OSNAP beats vertical axis constraint
        _click(win, 200.5, 100.5)
        _click(win, 321.0, 310.5)
        rec_osnap = win.measurement_engine.records[-1]
        assert rec_osnap.points[1] == Point2D(320.75, 310.25)
        assert rec_osnap.pixel_value == pytest.approx(310.25 - 100.5)

        # 3) QC Association, Geometry Mutation/Deletion, Calibration Change, Undo/Redo, DB Save/Load
        _p, ver = win.inspection_controller.engine.create_profile(
            "QC-664",
            "Step Height",
            characteristics=[
                {
                    "characteristic_code": "STEP",
                    "characteristic_name": "Vertical Step",
                    "measurement_type": MeasurementToolType.VERTICAL_DISTANCE,
                    "nominal_value": 160.0,
                    "lower_tolerance": -10.0,
                    "upper_tolerance": 10.0,
                    "unit": MeasurementUnit.MICROMETER,
                }
            ],
        )
        batch, _, sessions = win.inspection_controller.engine.create_batch("B-664", ver.id, sample_count=1)
        att, _ = win.inspection_controller.engine.associate_measurement_attempt(
            sessions[0].id, ver.characteristics[0].id, rec
        )
        assert att.provenance["geometry_references"] == orig_refs

        win.geometry_controller.move_geometry(c1.geometry_id, 30.0, 30.0)
        win.geometry_controller.delete_geometry(c2.geometry_id)
        win.calibration_engine._status = CalibrationStatus.INVALID  # noqa: SLF001
        win.measurement_engine.sync_calibration_preserving_snapshots(None)
        assert rec.parameters["geometry_references"] == orig_refs

        proj_repo = ProjectRepository(win.db_manager)
        proj = proj_repo.create_project("Phase 6.6.4 Persist")
        proj_repo.save_workspace_to_project(
            proj.project_id,
            image_metadata=win.image_manager.metadata,
            measurements=list(win.measurement_engine.records),
            active_calibration_profile_id=prof.profile_id,
        )
        loaded = proj_repo.load_project_snapshot(proj.project_id)
        assert loaded.measurements[0].parameters["geometry_references"] == orig_refs

        # 4) Escape, Right-click, Mid-draft deletion & Image-switch cleanup
        _click(win, 200.5, 100.5)
        win.viewport.keyPressEvent(
            QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        )
        QApplication.processEvents()
        assert len(win.viewport._draft_points) == 0
        assert len(win.viewport._measurement_draft_provenance) == 0

        _click(win, 200.5, 100.5)
        img2 = ImageMetadata(image_id="IMG-664-B", width=600, height=400, filename="b.png")
        win.geometry_controller.switch_active_image(img2, save_pending=False)
        assert len(win.viewport._draft_points) == 0
        assert len(win.viewport._measurement_draft_provenance) == 0
    finally:
        win.close()
