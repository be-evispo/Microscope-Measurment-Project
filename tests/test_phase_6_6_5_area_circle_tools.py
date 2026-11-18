"""Phase 6.6.5 tests: Geometry-aware snapping for RECTANGLE, ELLIPSE, CIRCLE_CENTER, RADIUS, and DIAMETER."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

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
    deserialize_measurement_geometry_references,
)
from core.edge_detection.edge_snap_models import EdgeSnapResult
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
        image_id="IMG-665-MAIN",
        width=600,
        height=400,
        filename="phase665.png",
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
    elif etype == QMouseEvent.Type.MouseButtonRelease:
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
# 1. RECTANGLE
# ---------------------------------------------------------------------------


def test_rectangle_snaps_corners_and_preserves_provenance(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        line = win.geometry_controller.create_line(Point2D(100.0, 120.0), Point2D(200.0, 120.0), label="L1")
        circle = win.geometry_controller.create_circle(Point2D(300.0, 220.0), 40.0, label="C1")
        win.measurement_controller.select_tool(MeasurementToolType.RECTANGLE)

        # pt 0: ENDPOINT of line (100, 120); pt 1: CENTER of circle (300, 220)
        _click(win, 102.0, 121.0)
        _move(win, 298.0, 222.0)

        assert len(win.viewport._draft_points) == 1  # noqa: SLF001
        assert win.viewport._active_snap_result is not None  # noqa: SLF001
        assert win.viewport._active_snap_result.resolved_position == Point2D(300.0, 220.0)  # noqa: SLF001

        _click(win, 298.0, 222.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.measurement_type == MeasurementToolType.RECTANGLE
        assert rec.points == [Point2D(100.0, 120.0), Point2D(300.0, 220.0)]
        # width=200px, height=100px -> pixel_value (area in px^2) = 20000
        assert rec.pixel_value == pytest.approx(20000.0)

        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert len(prov) == 2
        assert prov[0].point_index == 0
        assert prov[0].acquisition_method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE
        assert prov[0].snap_mode == SnapMode.ENDPOINT
        assert prov[0].source_geometry_id == line.geometry_id
        assert prov[1].point_index == 1
        assert prov[1].acquisition_method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE
        assert prov[1].snap_mode == SnapMode.CENTER
        assert prov[1].source_geometry_id == circle.geometry_id
    finally:
        win.close()


def test_rectangle_excludes_tangent_and_ortho_allows_perpendicular_and_rejects_degenerate(
    tmp_path: Path,
) -> None:
    win = _make_window(tmp_path)
    try:
        # Sloped line x + y = 400 from (100, 300) to (300, 100), plus circle
        sloped = win.geometry_controller.create_line(Point2D(100.0, 300.0), Point2D(300.0, 100.0), label="Sloped")
        win.geometry_controller.create_circle(Point2D(400.0, 250.0), 40.0, label="Circle")
        win.measurement_controller.select_tool(MeasurementToolType.RECTANGLE)
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))

        # pt 0: raw cursor at (100, 100)
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _click(win, 100.0, 100.0)

        # Ortho must NOT collapse diagonal pt 1 to axis-aligned for RECTANGLE
        res_ortho, _prov_ortho = win.viewport._resolve_measurement_constraints(Point2D(240.0, 180.0))  # noqa: SLF001
        assert res_ortho.resolved_position == Point2D(240.0, 180.0)

        # TANGENT must be excluded for RECTANGLE
        _set_only_snap_mode(win, SnapMode.TANGENT)
        _res_tan, prov_tan = win.viewport._resolve_measurement_constraints(Point2D(400.0, 210.0))  # noqa: SLF001
        assert prov_tan is None or prov_tan.snap_mode != SnapMode.TANGENT

        # PERPENDICULAR on pt 1 to sloped line from (100, 100) -> (200, 200)
        _set_only_snap_mode(win, SnapMode.PERPENDICULAR)
        _click(win, 198.0, 202.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.points[1].x == pytest.approx(200.0, abs=1e-6)
        assert rec.points[1].y == pytest.approx(200.0, abs=1e-6)
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert prov[1].snap_mode == SnapMode.PERPENDICULAR
        assert prov[1].source_geometry_id == sloped.geometry_id

        # Zero-width rectangle rejected
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _click(win, 150.0, 100.0)
        _click(win, 150.0, 220.0)
        assert len(win.measurement_engine.records) == 1
        assert win.viewport._draft_points == []  # noqa: SLF001
        assert win.viewport._measurement_draft_provenance == []  # noqa: SLF001

        # Zero-height rectangle rejected
        _click(win, 150.0, 100.0)
        _click(win, 250.0, 100.0)
        assert len(win.measurement_engine.records) == 1
        assert win.viewport._draft_points == []  # noqa: SLF001
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 2. ELLIPSE
# ---------------------------------------------------------------------------


def test_ellipse_snaps_corners_excludes_tangent_ortho_and_rejects_degenerate(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        rect = win.geometry_controller.create_rectangle(Point2D(100.0, 100.0), 200.0, 100.0, label="R1")
        win.geometry_controller.create_circle(Point2D(400.0, 250.0), 30.0, label="C1")
        win.measurement_controller.select_tool(MeasurementToolType.ELLIPSE)
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))

        # pt 0: ENDPOINT of rect (100, 100)
        _click(win, 102.0, 99.0)

        # TANGENT excluded for ELLIPSE
        _set_only_snap_mode(win, SnapMode.TANGENT)
        _res_tan, prov_tan = win.viewport._resolve_measurement_constraints(Point2D(400.0, 220.0))  # noqa: SLF001
        assert prov_tan is None or prov_tan.snap_mode != SnapMode.TANGENT

        # Ortho disabled for ELLIPSE
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        res_ortho, _prov_ortho = win.viewport._resolve_measurement_constraints(Point2D(260.0, 180.0))  # noqa: SLF001
        assert res_ortho.resolved_position == Point2D(260.0, 180.0)

        # pt 1: ENDPOINT of rect (300, 200)
        _set_only_snap_mode(win, SnapMode.ENDPOINT)
        _click(win, 298.0, 199.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.measurement_type == MeasurementToolType.ELLIPSE
        assert rec.points == [Point2D(100.0, 100.0), Point2D(300.0, 200.0)]

        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert len(prov) == 2
        assert prov[0].snap_mode == SnapMode.ENDPOINT
        assert prov[0].source_geometry_id == rect.geometry_id
        assert prov[1].snap_mode == SnapMode.ENDPOINT
        assert prov[1].source_geometry_id == rect.geometry_id

        # Zero-width ellipse rejected
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _click(win, 150.0, 100.0)
        _click(win, 150.0, 200.0)
        assert len(win.measurement_engine.records) == 1
        assert win.viewport._draft_points == []  # noqa: SLF001
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 3. CIRCLE_CENTER & RADIUS
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tool,expected_pixel_val",
    [
        (MeasurementToolType.CIRCLE_CENTER, 220.0),  # diameter = 2 * 110
        (MeasurementToolType.RADIUS, 110.0),  # radius = 110
    ],
)
def test_circle_center_and_radius_snap_center_and_rim_modes(
    tmp_path: Path,
    tool: MeasurementToolType,
    expected_pixel_val: float,
) -> None:
    win = _make_window(tmp_path)
    try:
        c1 = win.geometry_controller.create_circle(Point2D(200.0, 200.0), 50.0, label="C_ref")
        c2 = win.geometry_controller.create_circle(Point2D(350.0, 200.0), 40.0, label="C_rim")
        win.measurement_controller.select_tool(tool)

        # pt 0: CENTER of c1 (200, 200)
        _click(win, 202.0, 198.0)
        # pt 1: QUADRANT of c2 at (310, 200)
        _click(win, 312.0, 201.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.measurement_type == tool
        assert rec.points == [Point2D(200.0, 200.0), Point2D(310.0, 200.0)]
        assert rec.pixel_value == pytest.approx(expected_pixel_val)

        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert len(prov) == 2
        assert prov[0].snap_mode == SnapMode.CENTER
        assert prov[0].source_geometry_id == c1.geometry_id
        assert prov[1].snap_mode == SnapMode.QUADRANT
        assert prov[1].source_geometry_id == c2.geometry_id
    finally:
        win.close()


@pytest.mark.parametrize("tool", [MeasurementToolType.CIRCLE_CENTER, MeasurementToolType.RADIUS])
def test_circle_center_and_radius_tangent_and_zero_radius_rejection(
    tmp_path: Path,
    tool: MeasurementToolType,
) -> None:
    win = _make_window(tmp_path)
    try:
        c_tan = win.geometry_controller.create_circle(Point2D(300.0, 200.0), 40.0, label="C_tan")
        win.measurement_controller.select_tool(tool)

        # pt 0: raw center at (200, 200)
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _click(win, 200.0, 200.0)

        # pt 1: TANGENT to c_tan
        _set_only_snap_mode(win, SnapMode.TANGENT)
        _click(win, 284.0, 163.0)

        assert len(win.measurement_engine.records) == 1
        prov = deserialize_measurement_geometry_references(
            win.measurement_engine.records[0].parameters["geometry_references"]
        )
        assert prov[1].snap_mode == SnapMode.TANGENT
        assert prov[1].source_geometry_id == c_tan.geometry_id

        # Zero-radius rejected
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _click(win, 150.0, 150.0)
        _click(win, 150.0, 150.0)
        assert len(win.measurement_engine.records) == 1
        assert win.viewport._draft_points == []  # noqa: SLF001
    finally:
        win.close()


def test_circle_center_edge_snap_inapplicable_on_pt0_applicable_on_pt1(tmp_path: Path) -> None:
    win = _make_window(tmp_path, with_vertical_edge_at_x=255)
    try:
        win.measurement_controller.select_tool(MeasurementToolType.CIRCLE_CENTER)
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.edge_snap_controller.measurement_config.enabled = True
        win.edge_snap_controller.measurement_config.auto_accept = True

        # pt 0 (center) near an edge at x=255 -> edge snap must NOT be applied to center
        _click(win, 253.0, 200.0)
        # pt 1 (rim) near the edge at x=255 -> edge snap IS applied to rim
        _click(win, 253.0, 240.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.points[0] == Point2D(253.0, 200.0)
        assert rec.points[1].x == pytest.approx(255.0, abs=1.5)
        edge_pts = rec.parameters["edge_snapping"]["points"]
        assert edge_pts[0]["status"] == "NOT_APPLICABLE"
        assert edge_pts[1]["status"] == "SUCCESS"
        commit_prov = win.viewport.last_measurement_commit_provenance
        assert len(commit_prov) == 2
        assert commit_prov[0].acquisition_method == MeasurementPointAcquisitionMethod.RAW
        assert commit_prov[1].acquisition_method == MeasurementPointAcquisitionMethod.EDGE_SNAP
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 4. DIAMETER
# ---------------------------------------------------------------------------


def test_diameter_snaps_two_rim_points_ortho_and_rejects_zero_diameter(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        c_left = win.geometry_controller.create_circle(Point2D(200.0, 200.0), 40.0, label="C_L")
        c_right = win.geometry_controller.create_circle(Point2D(360.0, 200.0), 40.0, label="C_R")
        win.measurement_controller.select_tool(MeasurementToolType.DIAMETER)

        # pt 0: left quadrant of c_left (160, 200); pt 1: right quadrant of c_right (400, 200)
        _click(win, 161.0, 199.0)
        _click(win, 399.0, 201.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.measurement_type == MeasurementToolType.DIAMETER
        assert rec.points == [Point2D(160.0, 200.0), Point2D(400.0, 200.0)]
        assert rec.pixel_value == pytest.approx(240.0)

        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert prov[0].snap_mode == SnapMode.QUADRANT
        assert prov[0].source_geometry_id == c_left.geometry_id
        assert prov[1].snap_mode == SnapMode.QUADRANT
        assert prov[1].source_geometry_id == c_right.geometry_id

        # Ortho coexistence on DIAMETER pt 1
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        _click(win, 100.0, 100.0)
        _click(win, 220.0, 115.0)
        assert len(win.measurement_engine.records) == 2
        rec2 = win.measurement_engine.records[1]
        assert rec2.points[0].x == pytest.approx(100.0, abs=1e-6)
        assert rec2.points[0].y == pytest.approx(100.0, abs=1e-6)
        assert rec2.points[1].x == pytest.approx(220.0, abs=1e-6)
        assert rec2.points[1].y == pytest.approx(100.0, abs=1e-6)
        prov2 = deserialize_measurement_geometry_references(rec2.parameters["geometry_references"])
        assert prov2[1].acquisition_method == MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT

        # Zero-diameter rejected
        win.viewport.set_ortho_settings(OrthoSettings(enabled=False))
        _click(win, 150.0, 150.0)
        _click(win, 150.0, 150.0)
        assert len(win.measurement_engine.records) == 2
        assert win.viewport._draft_points == []  # noqa: SLF001
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 5. Cross-Cutting: OST, Lifecycle, Historical Integrity, Persistence, Undo, QC
# ---------------------------------------------------------------------------


def test_ost_tracking_coexistence_for_rectangle(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        win.geometry_controller.create_point(Point2D(100.0, 100.0), label="PA")
        win.geometry_controller.create_point(Point2D(300.0, 260.0), label="PB")
        win.viewport.set_tracking_settings(TrackingSettings(enabled=True))
        win.measurement_controller.select_tool(MeasurementToolType.RECTANGLE)

        # pt 0 at PA (100, 100)
        _click(win, 100.0, 100.0)

        # Acquire OST reference on PB (300, 260), then move horizontally from PB to (220, 262)
        _acquire_ost_ref(win, 300.0, 260.0)
        _click(win, 220.0, 262.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.points == [Point2D(100.0, 100.0), Point2D(220.0, 260.0)]
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert prov[1].acquisition_method == MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT
    finally:
        win.close()


def test_cancel_paths_and_mid_draft_geometry_deletion_invalidation(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        c1 = win.geometry_controller.create_circle(Point2D(200.0, 200.0), 30.0, label="C1")
        win.measurement_controller.select_tool(MeasurementToolType.RADIUS)

        # Escape cancel
        _click(win, 201.0, 199.0)
        assert len(win.viewport._draft_points) == 1  # noqa: SLF001
        _press_key(win, Qt.Key.Key_Escape)
        assert win.viewport._draft_points == []  # noqa: SLF001
        assert win.viewport._measurement_draft_provenance == []  # noqa: SLF001

        # Right-click cancel
        _click(win, 201.0, 199.0)
        assert len(win.viewport._draft_points) == 1  # noqa: SLF001
        _click(win, 250.0, 200.0, button=Qt.MouseButton.RightButton)
        assert win.viewport._draft_points == []  # noqa: SLF001

        # Tool switch cancel
        _click(win, 201.0, 199.0)
        assert len(win.viewport._draft_points) == 1  # noqa: SLF001
        win.measurement_controller.select_tool(MeasurementToolType.DIAMETER)
        assert win.viewport._draft_points == []  # noqa: SLF001

        # Image switch cancel
        _click(win, 201.0, 199.0)
        assert len(win.viewport._draft_points) == 1  # noqa: SLF001
        img2 = np.zeros((400, 600, 3), dtype=np.uint8)
        win.viewport.set_image(img2, fit=True)
        win.viewport.set_active_tracking_image_id("IMG-665-OTHER")
        assert win.viewport._draft_points == []  # noqa: SLF001
        win.viewport.set_active_tracking_image_id("IMG-665-MAIN")

        # Mid-draft geometry deletion removes source geometry & invalidates tracking while preserving pt 0 snapshot
        win.measurement_controller.select_tool(MeasurementToolType.RECTANGLE)
        _acquire_ost_ref(win, 201.0, 199.0)
        _click(win, 201.0, 199.0)
        assert win.viewport._measurement_draft_provenance[0].geometry_reference is not None  # noqa: SLF001
        win.geometry_controller.delete_geometry(c1.geometry_id)
        _move(win, 250.0, 250.0)
        assert win.viewport._measurement_draft_provenance[0].geometry_reference.snapshot.geometry_id == c1.geometry_id  # noqa: SLF001
        assert win.viewport.tracking_manager.references == ()
    finally:
        win.close()


def test_historical_integrity_persistence_undo_redo_and_qc_inspection(tmp_path: Path) -> None:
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
        line = win.geometry_controller.create_line(Point2D(100.0, 100.0), Point2D(200.0, 100.0), label="L1")
        circle = win.geometry_controller.create_circle(Point2D(300.0, 220.0), 40.0, label="C1")

        win.measurement_controller.select_tool(MeasurementToolType.RECTANGLE)
        _click(win, 100.0, 100.0)
        _click(win, 300.0, 220.0)

        rec = win.measurement_engine.records[0]
        assert rec.points == [Point2D(100.0, 100.0), Point2D(300.0, 220.0)]
        orig_geom_refs = dict(rec.parameters["geometry_references"])

        # Associate with QC Inspection
        _p, ver = win.inspection_controller.engine.create_profile(
            "QC-665",
            "Rect Area Spec",
            characteristics=[
                {
                    "characteristic_code": "A1",
                    "characteristic_name": "Rect Area",
                    "measurement_type": MeasurementToolType.RECTANGLE,
                    "nominal_value": 24000.0,
                    "lower_tolerance": -1000.0,
                    "upper_tolerance": 1000.0,
                    "unit": MeasurementUnit.MICROMETER,
                }
            ],
        )
        _batch, _, sessions = win.inspection_controller.engine.create_batch("B-665", ver.id, sample_count=1)
        att, _ev = win.inspection_controller.engine.associate_measurement_attempt(
            sessions[0].id, ver.characteristics[0].id, rec
        )
        assert att.provenance["geometry_references"] == orig_geom_refs

        # Mutate & delete source geometries
        win.geometry_controller.move_geometry(line.geometry_id, 50.0, 50.0)
        win.geometry_controller.delete_geometry(circle.geometry_id)
        assert rec.points == [Point2D(100.0, 100.0), Point2D(300.0, 220.0)]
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
        proj = proj_repo.create_project("Phase 6.6.5 Persist")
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
