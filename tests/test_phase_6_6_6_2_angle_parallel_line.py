"""Phase 6.6.6.2 tests: Three-Point Foundation, ANGLE & PARALLEL_LINE geometry-aware snapping."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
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
        image_id="IMG-6662-MAIN",
        width=600,
        height=400,
        filename="phase6662.png",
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
    elif etype == QEvent.Type.MouseButtonRelease:
        win.viewport.mouseReleaseEvent(ev)
    QApplication.processEvents()


def _move(win: MainWindow, img_x: float, img_y: float) -> None:
    _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, img_x, img_y), buttons=Qt.MouseButton.NoButton)


def _click(
    win: MainWindow,
    img_x: float,
    img_y: float,
    *,
    button: Qt.MouseButton = Qt.MouseButton.LeftButton,
) -> None:
    pt = _vp_point(win, img_x, img_y)
    _mouse_event(win, QMouseEvent.Type.MouseMove, pt, buttons=Qt.MouseButton.NoButton)
    _mouse_event(win, QMouseEvent.Type.MouseButtonPress, pt, button=button, buttons=button)
    _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, pt, button=button, buttons=Qt.MouseButton.NoButton)


def _press_key(win: MainWindow, key: Qt.Key) -> None:
    ev = QKeyEvent(QKeyEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
    win.viewport.keyPressEvent(ev)
    QApplication.processEvents()


def _acquire_ost_ref(win: MainWindow, img_x: float, img_y: float) -> None:
    win.viewport.set_tracking_settings(TrackingSettings(enabled=True, dwell_ms=0))
    _move(win, img_x, img_y)
    _move(win, img_x, img_y)
    QApplication.processEvents()


def _set_only_snap_mode(win: MainWindow, mode: SnapMode) -> None:
    modes = {m: (m == mode) for m in SnapMode}
    win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0, enabled_modes=modes))


# ---------------------------------------------------------------------------
# 1. Explicit Exclusions (CIRCLE_THREE_POINT and ARC remain disabled)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("excluded_tool", [MeasurementToolType.CIRCLE_THREE_POINT, MeasurementToolType.ARC])
def test_circle_three_point_and_arc_remain_excluded(
    tmp_path: Path, excluded_tool: MeasurementToolType
) -> None:
    win = _make_window(tmp_path)
    try:
        win.measurement_controller.select_tool(excluded_tool)
        assert win.viewport._is_measurement_snap_tool() is False  # noqa: SLF001
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 2. ANGLE: Discrete OSNAP, Vertex Reference, PERP/TAN, Ortho, EdgeSnap Excl.
# ---------------------------------------------------------------------------


def test_angle_discrete_snaps_preview_parity_and_ordered_provenance(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        l1 = win.geometry_controller.create_line(Point2D(100.0, 200.0), Point2D(200.0, 200.0), label="L1")
        l2 = win.geometry_controller.create_line(Point2D(200.0, 100.0), Point2D(200.0, 200.0), label="L2")
        circ = win.geometry_controller.create_circle(Point2D(300.0, 100.0), 40.0, label="C1")
        win.measurement_controller.select_tool(MeasurementToolType.ANGLE)

        # pt 0 (arm1): ENDPOINT of L1 (100, 200)
        _click(win, 101.0, 201.0)
        # pt 1 (vertex): INTERSECTION of L1/L2 (200, 200)
        _click(win, 200.5, 199.5)
        # pt 2 (arm2): CENTER of C1 (300, 100) -> 135 deg angle
        _move(win, 299.0, 101.0)
        assert len(win.viewport._draft_points) == 2  # noqa: SLF001
        assert win.viewport._active_snap_result is not None  # noqa: SLF001
        assert win.viewport._active_snap_result.resolved_position == Point2D(300.0, 100.0)  # noqa: SLF001

        _click(win, 299.0, 101.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.measurement_type == MeasurementToolType.ANGLE
        assert rec.points == [Point2D(100.0, 200.0), Point2D(200.0, 200.0), Point2D(300.0, 100.0)]
        assert rec.pixel_value == pytest.approx(135.0, abs=1e-4)

        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert len(prov) == 3
        assert [p.point_index for p in prov] == [0, 1, 2]
        assert prov[0].snap_mode == SnapMode.ENDPOINT
        assert prov[0].source_geometry_id == l1.geometry_id
        assert prov[1].snap_mode == SnapMode.INTERSECTION
        assert prov[2].snap_mode == SnapMode.CENTER
        assert prov[2].source_geometry_id == circ.geometry_id
    finally:
        win.close()


def test_angle_pt2_uses_vertex_pt1_as_reference_for_perp_tan_and_ortho(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        p_arm1 = win.geometry_controller.create_point(Point2D(100.0, 100.0), label="Arm1")
        p_vtx = win.geometry_controller.create_point(Point2D(200.0, 200.0), label="Vtx")
        # Vertical line at x=350; perpendicular from Vtx(200,200) is (350,200), NOT (350,100) from Arm1!
        l_vert = win.geometry_controller.create_line(Point2D(350.0, 50.0), Point2D(350.0, 350.0), label="L_vert")
        win.measurement_controller.select_tool(MeasurementToolType.ANGLE)

        # Acquire pt 0 = Arm1 (100, 100), pt 1 = Vtx (200, 200)
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 200.0)

        # Verify _measurement_reference_point_and_index returns (pt1, 1)
        ref_pt, ref_idx = win.viewport._measurement_reference_point_and_index()  # noqa: SLF001
        assert ref_pt == Point2D(200.0, 200.0)
        assert ref_idx == 1

        # PERPENDICULAR on pt 2 must project from Vtx (200, 200) -> (350, 200)
        _set_only_snap_mode(win, SnapMode.PERPENDICULAR)
        _click(win, 351.0, 202.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.points[2] == Point2D(350.0, 200.0)
        # Check construction_reference_geometry_id on pt 2 came from p_vtx (pt 1), not p_arm1 (pt 0)
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert prov[2].geometry_reference is not None
        snap_prov = prov[2].geometry_reference.snapshot.provenance
        assert snap_prov["construction_reference_geometry_id"] == p_vtx.geometry_id
        assert snap_prov["construction_reference_geometry_id"] != p_arm1.geometry_id
        assert snap_prov["construction_reference_point"] == {"x": 200.0, "y": 200.0}

        # Verify Ortho on pt 2 constrains relative to Vtx (200, 200)
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 200.0)
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        _click(win, 320.0, 215.0)
        assert len(win.measurement_engine.records) == 2
        rec2 = win.measurement_engine.records[1]
        assert rec2.points[2].x == pytest.approx(320.0, abs=1e-6)
        assert rec2.points[2].y == pytest.approx(200.0, abs=1e-6)
    finally:
        win.close()


def test_angle_pt1_and_pt2_tangent_edge_snap_excluded_and_degenerate_rejected(tmp_path: Path) -> None:
    win = _make_window(tmp_path, with_vertical_edge_at_x=255)
    try:
        circ = win.geometry_controller.create_circle(Point2D(300.0, 200.0), 40.0, label="C1")
        win.measurement_controller.select_tool(MeasurementToolType.ANGLE)
        win.edge_snap_controller.measurement_config.enabled = True
        win.edge_snap_controller.measurement_config.auto_accept = True

        # pt 0 raw at (253, 150) — Raster Edge Snap must NOT fire for ANGLE
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _click(win, 253.0, 150.0)

        # pt 1 TANGENT to C1 using pt 0 as reference (upper tangent at ~(307.8, 160.8))
        _set_only_snap_mode(win, SnapMode.TANGENT)
        _click(win, 307.0, 161.0)

        # pt 2 raw at (253, 250) — Raster Edge Snap must NOT fire
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _click(win, 253.0, 250.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.points[0].x == pytest.approx(253.0, abs=1e-6)
        assert rec.points[2].x == pytest.approx(253.0, abs=1e-6)
        assert all(p["status"] == "NOT_APPLICABLE" for p in rec.parameters["edge_snapping"]["points"])
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert prov[1].snap_mode == SnapMode.TANGENT
        assert prov[1].source_geometry_id == circ.geometry_id

        # Degenerate ANGLE: pt 1 == pt 2 rejected cleanly
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 200.0)
        _click(win, 200.0, 200.0)
        assert len(win.measurement_engine.records) == 1
        assert win.viewport._draft_points == []  # noqa: SLF001
        assert win.viewport._measurement_draft_provenance == []  # noqa: SLF001
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 3. PARALLEL_LINE: Discrete OSNAP, Ortho, OST, EdgeSnap, Degeneracies
# ---------------------------------------------------------------------------


def test_parallel_line_snaps_ost_ortho_edge_snap_and_zero_distance_valid(tmp_path: Path) -> None:
    win = _make_window(tmp_path, with_vertical_edge_at_x=255)
    try:
        l1 = win.geometry_controller.create_line(Point2D(100.0, 100.0), Point2D(200.0, 100.0), label="L1")
        p_off = win.geometry_controller.create_point(Point2D(150.0, 180.0), label="P_off")
        win.measurement_controller.select_tool(MeasurementToolType.PARALLEL_LINE)

        # pt 0: L1 start (100, 100); pt 1: L1 end (200, 100); pt 2: P_off (150, 180)
        _click(win, 101.0, 101.0)
        _click(win, 199.0, 99.0)
        _move(win, 151.0, 179.0)
        assert win.viewport._active_snap_result is not None  # noqa: SLF001
        assert win.viewport._active_snap_result.resolved_position == Point2D(150.0, 180.0)  # noqa: SLF001
        _click(win, 151.0, 179.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.measurement_type == MeasurementToolType.PARALLEL_LINE
        assert rec.points == [Point2D(100.0, 100.0), Point2D(200.0, 100.0), Point2D(150.0, 180.0)]
        assert rec.pixel_value == pytest.approx(80.0)

        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert [p.point_index for p in prov] == [0, 1, 2]
        assert prov[0].snap_mode == SnapMode.ENDPOINT
        assert prov[1].snap_mode == SnapMode.ENDPOINT
        assert prov[2].source_geometry_id == p_off.geometry_id

        # Raster Edge Snap coexistence on PARALLEL_LINE
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.edge_snap_controller.measurement_config.enabled = True
        win.edge_snap_controller.measurement_config.auto_accept = True
        _click(win, 253.0, 100.0)  # snaps to x=255
        _click(win, 253.0, 200.0)  # snaps to x=255
        _click(win, 300.0, 150.0)  # offset = 45 px
        assert len(win.measurement_engine.records) == 2
        rec_edge = win.measurement_engine.records[1]
        assert rec_edge.points[0].x == pytest.approx(255.0, abs=1.5)
        assert rec_edge.points[1].x == pytest.approx(255.0, abs=1.5)
        assert rec_edge.pixel_value == pytest.approx(45.0, abs=1.5)
        win.edge_snap_controller.measurement_config.enabled = False

        # Zero-length reference line rejected
        _click(win, 120.0, 120.0)
        _click(win, 120.0, 120.0)
        _click(win, 180.0, 180.0)
        assert len(win.measurement_engine.records) == 2
        assert win.viewport._draft_points == []  # noqa: SLF001

        # Zero-distance parallel line (pt 2 on reference line) is valid (0.0)
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _click(win, 150.0, 100.0)
        assert len(win.measurement_engine.records) == 3
        assert win.measurement_engine.records[2].pixel_value == pytest.approx(0.0, abs=1e-6)
    finally:
        win.close()


def test_parallel_line_ost_and_ortho_coexistence(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        win.geometry_controller.create_point(Point2D(100.0, 100.0), label="P0")
        win.geometry_controller.create_point(Point2D(300.0, 260.0), label="P_ost")
        win.measurement_controller.select_tool(MeasurementToolType.PARALLEL_LINE)

        # pt 0 = P0 (100, 100), pt 1 via Ortho -> (220, 100), pt 2 via OST from P_ost -> (220, 260)
        _click(win, 100.0, 100.0)
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        _click(win, 220.0, 112.0)

        win.viewport.set_ortho_settings(OrthoSettings(enabled=False))
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
        _acquire_ost_ref(win, 300.0, 260.0)
        _click(win, 220.0, 262.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.points[1].y == pytest.approx(100.0, abs=1e-6)
        assert rec.points[2].y == pytest.approx(260.0, abs=1e-6)
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert prov[1].acquisition_method == MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT
        assert prov[2].acquisition_method == MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 4. Lifecycle, Historical Integrity, Persistence, Undo/Redo & QC
# ---------------------------------------------------------------------------


def test_three_point_lifecycle_invalidation_and_persistence(tmp_path: Path) -> None:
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
        l1 = win.geometry_controller.create_line(Point2D(100.0, 100.0), Point2D(200.0, 100.0), label="L1")
        p2 = win.geometry_controller.create_point(Point2D(150.0, 200.0), label="P2")

        # Cancel paths on 3-point draft (Escape & mid-draft deletion invalidation)
        win.measurement_controller.select_tool(MeasurementToolType.ANGLE)
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        assert len(win.viewport._draft_points) == 2  # noqa: SLF001
        _press_key(win, Qt.Key.Key_Escape)
        assert win.viewport._draft_points == []  # noqa: SLF001
        assert win.viewport._measurement_draft_provenance == []  # noqa: SLF001

        # Mid-draft deletion of p2 invalidates pending draft on next click
        _click(win, 100.0, 100.0)
        _click(win, 150.0, 200.0)
        win.geometry_controller.delete_geometry(p2.geometry_id)
        _click(win, 250.0, 250.0)
        assert len(win.measurement_engine.records) == 0
        assert win.viewport._draft_points == []  # noqa: SLF001

        # Commit valid PARALLEL_LINE and verify immutability, undo/redo, DB save/load, QC
        p3 = win.geometry_controller.create_point(Point2D(150.0, 220.0), label="P3")
        win.measurement_controller.select_tool(MeasurementToolType.PARALLEL_LINE)
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _click(win, 150.0, 220.0)
        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        orig_refs = dict(rec.parameters["geometry_references"])

        # QC association
        _p, ver = win.inspection_controller.engine.create_profile(
            "QC-6662",
            "Parallel Spec",
            characteristics=[
                {
                    "characteristic_code": "PL1",
                    "characteristic_name": "Parallel Gap",
                    "measurement_type": MeasurementToolType.PARALLEL_LINE,
                    "nominal_value": 120.0,
                    "lower_tolerance": -10.0,
                    "upper_tolerance": 10.0,
                    "unit": MeasurementUnit.MICROMETER,
                }
            ],
        )
        _batch, _, sessions = win.inspection_controller.engine.create_batch("B-6662", ver.id, sample_count=1)
        att, _ev = win.inspection_controller.engine.associate_measurement_attempt(
            sessions[0].id, ver.characteristics[0].id, rec
        )
        assert att.provenance["geometry_references"] == orig_refs

        # Mutate & delete source geometries
        win.geometry_controller.move_geometry(l1.geometry_id, 40.0, 40.0)
        win.geometry_controller.delete_geometry(p3.geometry_id)
        assert rec.parameters["geometry_references"] == orig_refs

        # Calibration invalidation + Undo/Redo
        win.calibration_engine._status = CalibrationStatus.INVALID  # noqa: SLF001
        win.measurement_engine.sync_calibration_preserving_snapshots(None)
        assert rec.parameters["geometry_references"] == orig_refs

        win.measurement_controller.undo()
        assert len(win.measurement_engine.records) == 0
        win.measurement_controller.redo()
        assert len(win.measurement_engine.records) == 1
        assert win.measurement_engine.records[0].parameters["geometry_references"] == orig_refs

        # Save & reload project
        proj_repo = ProjectRepository(win.db_manager)
        proj = proj_repo.create_project("Phase 6.6.6.2 Persist")
        proj_repo.save_workspace_to_project(
            proj.project_id,
            image_metadata=win.image_manager.metadata,
            measurements=list(win.measurement_engine.records),
            active_calibration_profile_id=prof.profile_id,
        )
        loaded = proj_repo.load_project_snapshot(proj.project_id)
        assert len(loaded.measurements) == 1
        assert loaded.measurements[0].parameters["geometry_references"] == orig_refs
    finally:
        win.close()
