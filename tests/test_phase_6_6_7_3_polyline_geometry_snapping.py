"""Phase 6.6.7.3 tests: POLYLINE geometry-aware snapping."""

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
        image_id="IMG-6673-MAIN",
        width=600,
        height=400,
        filename="phase6673.png",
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
    elif etype == QEvent.Type.MouseButtonDblClick:
        win.viewport.mouseDoubleClickEvent(ev)
    QApplication.processEvents()


def _move(win: MainWindow, img_x: float, img_y: float) -> None:
    _mouse_event(win, QEvent.Type.MouseMove, _vp_point(win, img_x, img_y), buttons=Qt.MouseButton.NoButton)


def _click(
    win: MainWindow,
    img_x: float,
    img_y: float,
    *,
    button: Qt.MouseButton = Qt.MouseButton.LeftButton,
) -> None:
    pt = _vp_point(win, img_x, img_y)
    _mouse_event(win, QEvent.Type.MouseMove, pt, buttons=Qt.MouseButton.NoButton)
    _mouse_event(win, QEvent.Type.MouseButtonPress, pt, button=button, buttons=button)
    _mouse_event(win, QEvent.Type.MouseButtonRelease, pt, button=button, buttons=Qt.MouseButton.NoButton)


def _dblclick(win: MainWindow, img_x: float, img_y: float) -> None:
    pt = _vp_point(win, img_x, img_y)
    _mouse_event(win, QEvent.Type.MouseButtonPress, pt)
    _mouse_event(win, QEvent.Type.MouseButtonRelease, pt, buttons=Qt.MouseButton.NoButton)
    _mouse_event(win, QEvent.Type.MouseButtonDblClick, pt)
    _mouse_event(win, QEvent.Type.MouseButtonRelease, pt, buttons=Qt.MouseButton.NoButton)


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
# A. Snap Eligibility & Scope Guard
# ---------------------------------------------------------------------------


def test_polyline_all_eight_snap_modes_and_polygon_remains_excluded(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        # FREEHAND_AREA remains excluded
        win.measurement_controller.select_tool(MeasurementToolType.FREEHAND_AREA)
        assert win.viewport._is_measurement_snap_tool() is False  # noqa: SLF001

        win.measurement_controller.select_tool(MeasurementToolType.POLYLINE)
        assert win.viewport._is_measurement_snap_tool() is True  # noqa: SLF001

        l1 = win.geometry_controller.create_line(Point2D(100.0, 100.0), Point2D(200.0, 100.0), label="L1")
        l2 = win.geometry_controller.create_line(Point2D(150.0, 50.0), Point2D(150.0, 150.0), label="L2")
        c1 = win.geometry_controller.create_circle(Point2D(300.0, 200.0), 40.0, label="C1")
        l_vert = win.geometry_controller.create_line(Point2D(400.0, 50.0), Point2D(400.0, 350.0), label="L_vert")
        hidden_pt = win.geometry_controller.create_point(Point2D(101.0, 101.0), label="Hidden")
        win.geometry_controller.set_visibility(hidden_pt.geometry_id, False)

        # V0 must NOT allow PERPENDICULAR or TANGENT
        _set_only_snap_mode(win, SnapMode.PERPENDICULAR)
        _r, prov_perp0 = win.viewport._resolve_measurement_constraints(Point2D(400.0, 100.0))  # noqa: SLF001
        assert prov_perp0 is None
        _set_only_snap_mode(win, SnapMode.TANGENT)
        _r, prov_tan0 = win.viewport._resolve_measurement_constraints(Point2D(300.0, 160.0))  # noqa: SLF001
        assert prov_tan0 is None

        # V0: ENDPOINT of L1 (100, 100) — hidden_pt ignored
        _set_only_snap_mode(win, SnapMode.ENDPOINT)
        _click(win, 101.0, 101.0)
        # V1: INTERSECTION of L1/L2 (150, 100)
        _set_only_snap_mode(win, SnapMode.INTERSECTION)
        _click(win, 150.5, 100.5)
        # V2: MIDPOINT of L1 (150, 100) -> let's use MIDPOINT of L2? No, L2 midpoint is also (150, 100)!
        # Let's use CENTER of c1 (300, 200)
        _set_only_snap_mode(win, SnapMode.CENTER)
        _click(win, 301.0, 199.0)
        # V3: QUADRANT of c1 (340, 200)
        _set_only_snap_mode(win, SnapMode.QUADRANT)
        _click(win, 339.0, 201.0)
        # V4: TANGENT to c1 from V3? V3 is on c1, so use NEAREST on l_vert (400, 220)
        _set_only_snap_mode(win, SnapMode.NEAREST)
        _click(win, 401.0, 220.0)
        # V5: PERPENDICULAR to l_vert from V4 (400, 220)? Use L1 horizontal at y=100 -> (400, 100) or L1 segment (150, 100)
        # Let's add a horizontal line at y=300 for PERPENDICULAR from V4 (400, 220) -> (400, 300)
        l_bot = win.geometry_controller.create_line(Point2D(300.0, 300.0), Point2D(500.0, 300.0), label="L_bot")
        _set_only_snap_mode(win, SnapMode.PERPENDICULAR)
        _click(win, 401.0, 299.0)
        # V6: TANGENT to c1 from V5 (400, 300) -> ~(280.9, 235.1)
        _set_only_snap_mode(win, SnapMode.TANGENT)
        _click(win, 281.0, 235.0)
        # V7: MIDPOINT of L_bot (400, 300)
        _set_only_snap_mode(win, SnapMode.MIDPOINT)
        _click(win, 401.0, 301.0)

        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert len(rec.points) == 8
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert [p.point_index for p in prov] == list(range(8))
        assert [p.snap_mode for p in prov] == [
            SnapMode.ENDPOINT,
            SnapMode.INTERSECTION,
            SnapMode.CENTER,
            SnapMode.QUADRANT,
            SnapMode.NEAREST,
            SnapMode.PERPENDICULAR,
            SnapMode.TANGENT,
            SnapMode.MIDPOINT,
        ]
        assert prov[0].source_geometry_id == l1.geometry_id
        assert prov[5].geometry_reference is not None
        assert prov[5].geometry_reference.snapshot.provenance["construction_reference_geometry_id"] == l_vert.geometry_id
        assert prov[6].geometry_reference is not None
        assert prov[6].geometry_reference.snapshot.provenance["construction_reference_geometry_id"] == l_bot.geometry_id
    finally:
        win.close()


# ---------------------------------------------------------------------------
# B & D & E. Constraint Priority, Mixed Provenance & Preview/Commit Parity
# ---------------------------------------------------------------------------


def test_polyline_constraint_priority_mixed_provenance_and_preview_parity(tmp_path: Path) -> None:
    win = _make_window(tmp_path, with_vertical_edge_at_x=255)
    try:
        p_osnap = win.geometry_controller.create_point(Point2D(250.0, 150.0), label="P_osnap")
        p_ost_h = win.geometry_controller.create_point(Point2D(400.0, 220.0), label="P_ost_h")
        p_ost_v = win.geometry_controller.create_point(Point2D(320.0, 320.0), label="P_ost_v")
        win.edge_snap_controller.measurement_config.enabled = True
        win.edge_snap_controller.measurement_config.auto_accept = True
        win.measurement_controller.select_tool(MeasurementToolType.POLYLINE)

        # V0: RAW (disable OSNAP & edge snap briefly)
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.edge_snap_controller.measurement_config.enabled = False
        _click(win, 100.25, 100.5)

        # V1: Explicit OSNAP at (250, 150) beats OST, Ortho & Edge Snap (at x=255)
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        win.edge_snap_controller.measurement_config.enabled = True
        _move(win, 252.0, 151.0)
        assert win.viewport._active_snap_result is not None  # noqa: SLF001
        assert win.viewport._active_snap_result.resolved_position == Point2D(250.0, 150.0)  # noqa: SLF001
        _click(win, 252.0, 151.0)

        # V2: Ortho horizontal from V1 (y=150) beats Edge Snap & Raw
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _move(win, 290.0, 158.0)
        assert win.viewport._active_ortho_result is not None  # noqa: SLF001
        assert win.viewport._active_ortho_result.constrained_position.y == pytest.approx(150.0, abs=1e-6)  # noqa: SLF001
        _click(win, 290.0, 158.0)

        # V3: OST intersection of p_ost_h (y=220) and p_ost_v (x=320) beats OST guide & Ortho
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
        _acquire_ost_ref(win, 400.0, 220.0)
        _acquire_ost_ref(win, 320.0, 320.0)
        _move(win, 321.0, 221.0)
        assert win.viewport._active_tracking_result is not None  # noqa: SLF001
        assert win.viewport._active_tracking_result.resolved_position.x == pytest.approx(320.0, abs=1e-6)  # noqa: SLF001
        assert win.viewport._active_tracking_result.resolved_position.y == pytest.approx(220.0, abs=1e-6)  # noqa: SLF001
        _click(win, 321.0, 221.0)

        # V4: Raster Edge Snap (OSNAP disabled, Ortho disabled, OST disabled) -> snaps to x=255
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=False))
        win.viewport.set_tracking_settings(TrackingSettings(enabled=False))
        _click(win, 253.0, 260.0)

        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert len(rec.points) == 5
        assert rec.points[0].x == pytest.approx(100.25, abs=1e-6)
        assert rec.points[0].y == pytest.approx(100.5, abs=1e-6)
        assert rec.points[1] == Point2D(250.0, 150.0)
        assert rec.points[2].y == pytest.approx(150.0, abs=1e-6)
        assert rec.points[3].x == pytest.approx(320.0, abs=1e-6)
        assert rec.points[3].y == pytest.approx(220.0, abs=1e-6)
        assert rec.points[4].x == pytest.approx(255.0, abs=1.5)

        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert [p.point_index for p in prov] == [0, 1, 2, 3, 4]
        assert [p.acquisition_method for p in prov] == [
            MeasurementPointAcquisitionMethod.RAW,
            MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE,
            MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT,
            MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT,
            MeasurementPointAcquisitionMethod.EDGE_SNAP,
        ]
        assert prov[1].source_geometry_id == p_osnap.geometry_id
        assert prov[2].geometry_reference is None
        assert prov[3].geometry_reference is None
        assert len(prov[3].tracking_reference_ids) >= 2
        assert prov[4].geometry_reference is None
        assert p_ost_h is not None and p_ost_v is not None
    finally:
        win.close()


# ---------------------------------------------------------------------------
# F & G. Lifecycle, Completion Modes, Persistence, Undo/Redo & QC
# ---------------------------------------------------------------------------


def test_polyline_completion_modes_lifecycle_persistence_and_qc(tmp_path: Path) -> None:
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
        p0 = win.geometry_controller.create_point(Point2D(100.0, 100.0), label="P0")
        p1 = win.geometry_controller.create_point(Point2D(200.0, 100.0), label="P1")
        p2 = win.geometry_controller.create_point(Point2D(200.0, 200.0), label="P2")

        win.measurement_controller.select_tool(MeasurementToolType.POLYLINE)

        # 1) Double-click completion (2 vertices)
        _click(win, 100.0, 100.0)
        _dblclick(win, 200.0, 100.0)
        assert len(win.measurement_engine.records) == 1
        assert len(win.measurement_engine.records[0].points) == 2

        # 2) Right-click completion with active OST reference
        _acquire_ost_ref(win, 100.0, 100.0)
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _click(win, 200.0, 200.0)
        _click(win, 250.0, 250.0, button=Qt.MouseButton.RightButton)
        assert len(win.measurement_engine.records) == 2
        rec = win.measurement_engine.records[1]
        assert rec.points == [Point2D(100.0, 100.0), Point2D(200.0, 100.0), Point2D(200.0, 200.0)]
        orig_refs = dict(rec.parameters["geometry_references"])

        # 3) QC association
        _p, ver = win.inspection_controller.engine.create_profile(
            "QC-6673",
            "Polyline Spec",
            characteristics=[
                {
                    "characteristic_code": "PL1",
                    "characteristic_name": "Path Length",
                    "measurement_type": MeasurementToolType.POLYLINE,
                    "nominal_value": rec.physical_value,
                    "lower_tolerance": -10.0,
                    "upper_tolerance": 10.0,
                    "unit": MeasurementUnit.MICROMETER,
                }
            ],
        )
        _batch, _, sessions = win.inspection_controller.engine.create_batch("B-6673", ver.id, sample_count=1)
        att, _ev = win.inspection_controller.engine.associate_measurement_attempt(
            sessions[0].id, ver.characteristics[0].id, rec
        )
        assert att.provenance["geometry_references"] == orig_refs

        # 4) Geometry move/hide/delete after commit -> immutable
        win.geometry_controller.move_geometry(p0.geometry_id, 20.0, 20.0)
        win.geometry_controller.set_visibility(p1.geometry_id, False)
        win.geometry_controller.delete_geometry(p2.geometry_id)
        assert rec.parameters["geometry_references"] == orig_refs

        # 5) Calibration recomputation, unit conversion & invalidation preserve provenance
        prof2 = win.calibration_engine.create_profile(
            profile_name="20x Cal",
            reference_distance=50.0,
            pixel_distance=100.0,
            unit=MeasurementUnit.MILLIMETER,
            camera_identifier="Synthetic",
            resolution=(600, 400),
            set_active=True,
        )
        win.measurement_engine.sync_calibration_preserving_snapshots(prof2)
        assert rec.parameters["geometry_references"] == orig_refs
        win.calibration_engine._status = CalibrationStatus.INVALID  # noqa: SLF001
        win.measurement_engine.sync_calibration_preserving_snapshots(None)
        assert rec.parameters["geometry_references"] == orig_refs

        # 6) Undo / Redo
        win.measurement_controller.undo()
        assert len(win.measurement_engine.records) == 1
        win.measurement_controller.redo()
        assert len(win.measurement_engine.records) == 2
        assert win.measurement_engine.records[1].parameters["geometry_references"] == orig_refs

        # 7) Project save / load
        proj_repo = ProjectRepository(win.db_manager)
        proj = proj_repo.create_project("Phase 6.6.7.3 Polyline")
        proj_repo.save_workspace_to_project(
            proj.project_id,
            image_metadata=win.image_manager.metadata,
            measurements=list(win.measurement_engine.records),
            active_calibration_profile_id=prof.profile_id,
        )
        loaded = proj_repo.load_project_snapshot(proj.project_id)
        assert len(loaded.measurements) == 2
        assert loaded.measurements[1].parameters["geometry_references"] == orig_refs
    finally:
        win.close()
