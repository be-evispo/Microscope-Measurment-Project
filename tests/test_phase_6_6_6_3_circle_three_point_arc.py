"""Phase 6.6.6.3 tests: CIRCLE_THREE_POINT & ARC geometry-aware snapping."""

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
        image_id="IMG-6663-MAIN",
        width=600,
        height=400,
        filename="phase6663.png",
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
# 1. Shared Integration & Reference Mapping
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", [MeasurementToolType.CIRCLE_THREE_POINT, MeasurementToolType.ARC])
def test_shared_pipeline_participation_and_p0_excludes_perp_tan(
    tmp_path: Path, tool: MeasurementToolType
) -> None:
    win = _make_window(tmp_path)
    try:
        win.geometry_controller.create_circle(Point2D(250.0, 200.0), 40.0, label="C1")
        win.measurement_controller.select_tool(tool)
        assert win.viewport._is_measurement_snap_tool() is True  # noqa: SLF001

        # P0 must NOT allow PERPENDICULAR or TANGENT
        _set_only_snap_mode(win, SnapMode.PERPENDICULAR)
        _res_perp, prov_perp = win.viewport._resolve_measurement_constraints(Point2D(290.0, 200.0))  # noqa: SLF001
        assert prov_perp is None

        _set_only_snap_mode(win, SnapMode.TANGENT)
        _res_tan, prov_tan = win.viewport._resolve_measurement_constraints(Point2D(250.0, 160.0))  # noqa: SLF001
        assert prov_tan is None
    finally:
        win.close()


@pytest.mark.parametrize("tool", [MeasurementToolType.CIRCLE_THREE_POINT, MeasurementToolType.ARC])
def test_p2_uses_p1_as_construction_reference_for_perp_tan_and_ortho(
    tmp_path: Path, tool: MeasurementToolType
) -> None:
    win = _make_window(tmp_path)
    try:
        p0 = win.geometry_controller.create_point(Point2D(100.0, 100.0), label="P0")
        p1 = win.geometry_controller.create_point(Point2D(200.0, 200.0), label="P1")
        win.geometry_controller.create_line(Point2D(350.0, 50.0), Point2D(350.0, 350.0), label="L_vert")
        win.measurement_controller.select_tool(tool)

        _click(win, 100.0, 100.0)
        _click(win, 200.0, 200.0)

        ref_pt, ref_idx = win.viewport._measurement_reference_point_and_index()  # noqa: SLF001
        assert ref_pt == Point2D(200.0, 200.0)
        assert ref_idx == 1

        # PERPENDICULAR on P2 projects from P1 (200, 200) -> (350, 200)
        _set_only_snap_mode(win, SnapMode.PERPENDICULAR)
        _click(win, 351.0, 202.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.points == [Point2D(100.0, 100.0), Point2D(200.0, 200.0), Point2D(350.0, 200.0)]
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert [p.point_index for p in prov] == [0, 1, 2]
        assert prov[2].geometry_reference is not None
        snap_prov = prov[2].geometry_reference.snapshot.provenance
        assert snap_prov["construction_reference_geometry_id"] == p1.geometry_id
        assert snap_prov["construction_reference_geometry_id"] != p0.geometry_id
        assert snap_prov["construction_reference_point"] == {"x": 200.0, "y": 200.0}
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 2. CIRCLE_THREE_POINT
# ---------------------------------------------------------------------------


def test_circle_three_point_discrete_snaps_preview_parity_and_metrics(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        # Three points on circle centered at (200, 200), radius = 50 (diameter = 100)
        l_top = win.geometry_controller.create_line(Point2D(150.0, 150.0), Point2D(250.0, 150.0), label="L_top")
        c_left = win.geometry_controller.create_circle(Point2D(100.0, 200.0), 50.0, label="C_left")
        p_bot = win.geometry_controller.create_point(Point2D(200.0, 250.0), label="P_bot")
        # Hidden geometry must not snap
        hidden_pt = win.geometry_controller.create_point(Point2D(202.0, 152.0), label="HiddenPt")
        win.geometry_controller.set_visibility(hidden_pt.geometry_id, False)

        win.measurement_controller.select_tool(MeasurementToolType.CIRCLE_THREE_POINT)

        # P0: L_top MIDPOINT (200, 150) — hidden_pt at (202, 152) must be ignored
        _click(win, 201.0, 151.0)
        # P1: C_left right QUADRANT (150, 200)
        _click(win, 151.0, 201.0)
        # P2: P_bot ENDPOINT (200, 250) — check live preview matches snapped point
        _move(win, 201.0, 249.0)
        assert win.viewport._active_snap_result is not None  # noqa: SLF001
        assert win.viewport._active_snap_result.resolved_position == Point2D(200.0, 250.0)  # noqa: SLF001
        _click(win, 201.0, 249.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.measurement_type == MeasurementToolType.CIRCLE_THREE_POINT
        assert rec.points == [Point2D(200.0, 150.0), Point2D(150.0, 200.0), Point2D(200.0, 250.0)]
        assert rec.pixel_value == pytest.approx(100.0, abs=1e-4)
        assert rec.parameters["center_x"] == pytest.approx(200.0, abs=1e-4)
        assert rec.parameters["center_y"] == pytest.approx(200.0, abs=1e-4)

        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert [p.snap_mode for p in prov] == [SnapMode.MIDPOINT, SnapMode.QUADRANT, SnapMode.ENDPOINT]
        assert prov[0].source_geometry_id == l_top.geometry_id
        assert prov[1].source_geometry_id == c_left.geometry_id
        assert prov[2].source_geometry_id == p_bot.geometry_id
    finally:
        win.close()


def test_circle_three_point_tangent_ost_ortho_edge_snap_and_degeneracies(tmp_path: Path) -> None:
    win = _make_window(tmp_path, with_vertical_edge_at_x=255)
    try:
        c_tan = win.geometry_controller.create_circle(Point2D(300.0, 200.0), 40.0, label="C_tan")
        p_ost = win.geometry_controller.create_point(Point2D(400.0, 260.0), label="P_ost")
        win.measurement_controller.select_tool(MeasurementToolType.CIRCLE_THREE_POINT)

        # P0: raw at (150, 150); P1: TANGENT to c_tan; P2: OST horizontal from P_ost
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _click(win, 150.0, 150.0)
        _set_only_snap_mode(win, SnapMode.TANGENT)
        _click(win, 302.0, 160.0)
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
        _acquire_ost_ref(win, 400.0, 260.0)
        _click(win, 200.0, 261.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.points[2].y == pytest.approx(260.0, abs=1e-6)
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert prov[1].snap_mode == SnapMode.TANGENT
        assert prov[1].source_geometry_id == c_tan.geometry_id
        assert prov[2].acquisition_method == MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT

        # Raster Edge Snap coexistence on CIRCLE_THREE_POINT
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.viewport.set_tracking_settings(TrackingSettings(enabled=False))
        win.edge_snap_controller.measurement_config.enabled = True
        win.edge_snap_controller.measurement_config.auto_accept = True
        _click(win, 253.0, 150.0)  # snaps to x=255
        _click(win, 253.0, 250.0)  # snaps to x=255
        _click(win, 305.0, 200.0)  # non-collinear 3rd point
        assert len(win.measurement_engine.records) == 2
        assert win.measurement_engine.records[1].points[0].x == pytest.approx(255.0, abs=1.5)
        assert win.measurement_engine.records[1].points[1].x == pytest.approx(255.0, abs=1.5)
        win.edge_snap_controller.measurement_config.enabled = False

        # Duplicate-point rejection
        _click(win, 100.0, 100.0)
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 200.0)
        assert len(win.measurement_engine.records) == 2
        assert win.viewport._draft_points == []  # noqa: SLF001

        # Exact collinear rejection
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _click(win, 300.0, 100.0)
        assert len(win.measurement_engine.records) == 2
        assert win.viewport._draft_points == []  # noqa: SLF001

        # Near-collinear (above 1e-10 threshold) still yields finite result without crash
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _click(win, 300.0, 100.5)
        assert len(win.measurement_engine.records) == 3
        assert np.isfinite(win.measurement_engine.records[2].pixel_value)
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 3. ARC
# ---------------------------------------------------------------------------


def test_arc_ordered_sweep_major_minor_cw_ccw_and_snaps(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        # Circle centered at (200, 200), r = 50:
        # P0 = (250, 200) [0 deg], P2 = (200, 150) [90 deg]
        c = win.geometry_controller.create_circle(Point2D(200.0, 200.0), 50.0, label="C_arc")
        p_minor_mid = win.geometry_controller.create_point(
            Point2D(200.0 + 50.0 * np.cos(np.pi / 4), 200.0 - 50.0 * np.sin(np.pi / 4)),
            label="Mid45",
        )
        p_major_mid = win.geometry_controller.create_point(Point2D(150.0, 200.0), label="Mid180")
        win.measurement_controller.select_tool(MeasurementToolType.ARC)

        # 1) Minor CCW arc (90 deg): P0=(250,200) -> P1=Mid45 -> P2=(200,150)
        _click(win, 250.0, 200.0)
        _click(win, p_minor_mid.position.x, p_minor_mid.position.y)
        _click(win, 200.0, 150.0)
        assert len(win.measurement_engine.records) == 1
        rec_minor = win.measurement_engine.records[0]
        assert rec_minor.measurement_type == MeasurementToolType.ARC
        assert rec_minor.secondary_pixel_values["central_angle_deg"] == pytest.approx(90.0, abs=1e-3)
        assert rec_minor.parameters["span_angle_deg"] == pytest.approx(90.0, abs=1e-3)
        prov_minor = deserialize_measurement_geometry_references(rec_minor.parameters["geometry_references"])
        assert prov_minor[0].snap_mode == SnapMode.QUADRANT
        assert prov_minor[0].source_geometry_id == c.geometry_id
        assert prov_minor[1].source_geometry_id == p_minor_mid.geometry_id

        # 2) Major CW arc (270 deg): P0=(250,200) -> P1=(150,200) -> P2=(200,150)
        _click(win, 250.0, 200.0)
        _click(win, p_major_mid.position.x, p_major_mid.position.y)
        _click(win, 200.0, 150.0)
        assert len(win.measurement_engine.records) == 2
        rec_major = win.measurement_engine.records[1]
        assert rec_major.secondary_pixel_values["central_angle_deg"] == pytest.approx(270.0, abs=1e-3)
        assert rec_major.parameters["span_angle_deg"] == pytest.approx(-270.0, abs=1e-3)

        # 3) Collinear / duplicate ARC rejected cleanly
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _click(win, 300.0, 100.0)
        assert len(win.measurement_engine.records) == 2
        assert win.viewport._draft_points == []  # noqa: SLF001
    finally:
        win.close()


def test_arc_ortho_edge_snap_and_preview_parity(tmp_path: Path) -> None:
    win = _make_window(tmp_path, with_vertical_edge_at_x=255)
    try:
        win.measurement_controller.select_tool(MeasurementToolType.ARC)
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))

        # P0=(100,100), P1 via Ortho -> (200,100), P2 via Ortho from P1 -> (200,200)
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 112.0)
        _move(win, 212.0, 200.0)
        assert win.viewport._active_ortho_result is not None  # noqa: SLF001
        assert win.viewport._active_ortho_result.constrained_position.x == pytest.approx(200.0, abs=1e-6)  # noqa: SLF001
        _click(win, 212.0, 200.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.points[1].y == pytest.approx(100.0, abs=1e-6)
        assert rec.points[2].x == pytest.approx(200.0, abs=1e-6)
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert prov[1].acquisition_method == MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT
        assert prov[2].acquisition_method == MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT

        # Raster Edge Snap coexistence on ARC
        win.viewport.set_ortho_settings(OrthoSettings(enabled=False))
        win.edge_snap_controller.measurement_config.enabled = True
        win.edge_snap_controller.measurement_config.auto_accept = True
        _click(win, 253.0, 120.0)
        _click(win, 300.0, 170.0)
        _click(win, 253.0, 220.0)
        assert len(win.measurement_engine.records) == 2
        assert win.measurement_engine.records[1].points[0].x == pytest.approx(255.0, abs=1.5)
        assert win.measurement_engine.records[1].points[2].x == pytest.approx(255.0, abs=1.5)
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 4. Lifecycle, Historical Integrity, Persistence, Undo/Redo & QC
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", [MeasurementToolType.CIRCLE_THREE_POINT, MeasurementToolType.ARC])
def test_lifecycle_invalidation_persistence_undo_redo_and_qc(
    tmp_path: Path, tool: MeasurementToolType
) -> None:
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
        p0 = win.geometry_controller.create_point(Point2D(200.0, 150.0), label="P0")
        p1 = win.geometry_controller.create_point(Point2D(150.0, 200.0), label="P1")
        p2 = win.geometry_controller.create_point(Point2D(200.0, 250.0), label="P2")

        win.measurement_controller.select_tool(tool)
        # Escape cancellation
        _click(win, 200.0, 150.0)
        _press_key(win, Qt.Key.Key_Escape)
        assert win.viewport._draft_points == []  # noqa: SLF001

        # Mid-draft geometry deletion invalidation
        _click(win, 200.0, 150.0)
        _click(win, 150.0, 200.0)
        win.geometry_controller.delete_geometry(p1.geometry_id)
        _click(win, 200.0, 250.0)
        assert len(win.measurement_engine.records) == 0
        assert win.viewport._draft_points == []  # noqa: SLF001

        # Re-create p1 and commit valid measurement
        p1_new = win.geometry_controller.create_point(Point2D(150.0, 200.0), label="P1_new")
        _click(win, 200.0, 150.0)
        _click(win, 150.0, 200.0)
        _click(win, 200.0, 250.0)
        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        orig_refs = dict(rec.parameters["geometry_references"])

        # QC association
        _p, ver = win.inspection_controller.engine.create_profile(
            f"QC-{tool.value}",
            "Spec",
            characteristics=[
                {
                    "characteristic_code": "C1",
                    "characteristic_name": "Feature",
                    "measurement_type": tool,
                    "nominal_value": rec.physical_value,
                    "lower_tolerance": -10.0,
                    "upper_tolerance": 10.0,
                    "unit": MeasurementUnit.MICROMETER,
                }
            ],
        )
        _batch, _, sessions = win.inspection_controller.engine.create_batch(f"B-{tool.value}", ver.id, sample_count=1)
        att, _ev = win.inspection_controller.engine.associate_measurement_attempt(
            sessions[0].id, ver.characteristics[0].id, rec
        )
        assert att.provenance["geometry_references"] == orig_refs

        # Post-commit move & delete source geometries
        win.geometry_controller.move_geometry(p0.geometry_id, 25.0, 25.0)
        win.geometry_controller.delete_geometry(p1_new.geometry_id)
        win.geometry_controller.delete_geometry(p2.geometry_id)
        assert rec.parameters["geometry_references"] == orig_refs

        # Calibration invalidation & Undo/Redo
        win.calibration_engine._status = CalibrationStatus.INVALID  # noqa: SLF001
        win.measurement_engine.sync_calibration_preserving_snapshots(None)
        assert rec.parameters["geometry_references"] == orig_refs

        win.measurement_controller.undo()
        assert len(win.measurement_engine.records) == 0
        win.measurement_controller.redo()
        assert len(win.measurement_engine.records) == 1
        assert win.measurement_engine.records[0].parameters["geometry_references"] == orig_refs

        # Project save / load
        proj_repo = ProjectRepository(win.db_manager)
        proj = proj_repo.create_project(f"Phase 6.6.6.3 {tool.value}")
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
