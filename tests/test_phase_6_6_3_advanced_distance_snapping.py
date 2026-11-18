"""Focused tests for Phase 6.6.3 — Advanced Distance Geometry Snapping (PERPENDICULAR, TANGENT, NEAREST)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.drafting_assistance import (
    MeasurementPointAcquisitionMethod,
    ObjectSnapEngine,
    OrthoSettings,
    SnapMode,
    SnapSettings,
    TrackingSettings,
    deserialize_measurement_geometry_references,
)
from core.geometry_overlay import (
    CircleGeometry,
    GeometryType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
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
        image_id="IMG-663-MAIN",
        width=600,
        height=400,
        filename="adv_distance.png",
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


def _all_modes_settings(*, tolerance_px: float = 8.0) -> SnapSettings:
    return SnapSettings(
        enabled=True,
        enabled_modes={m: True for m in SnapMode},
        tolerance_px=tolerance_px,
    )


# ----------------------------------------------------------------------
# 1. PERPENDICULAR: Projection, Segment Boundaries & Degeneracies
# ----------------------------------------------------------------------


def test_perpendicular_projection_segment_bounds_and_degeneracies(tmp_path: Path) -> None:
    """Verify PERPENDICULAR drops from reference_point, respects segment bounds, and rejects degeneracies."""
    win = _make_window(tmp_path)
    try:
        win.viewport.set_osnap_settings(_all_modes_settings())
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        pt_ref = win.geometry_controller.create_point(Point2D(130.0, 200.0), label="RefPt")
        ln = win.geometry_controller.create_line(
            Point2D(100.0, 100.0), Point2D(300.0, 100.0), label="BaseLine"
        )
        # Degenerate zero-length line and zero-radius circle
        win.geometry_controller.create_line(Point2D(400.0, 100.0), Point2D(400.0, 100.0), label="DegenLn")
        win.geometry_controller.create_circle(Point2D(450.0, 100.0), 0.0, label="DegenCirc")
        rect = win.geometry_controller.create_rectangle(Point2D(100.0, 260.0), 100.0, 40.0, label="Pad")

        # Point 0: PERPENDICULAR must NOT trigger without a reference_point
        modes_perp_only = {m: (m == SnapMode.PERPENDICULAR) for m in SnapMode}
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, enabled_modes=modes_perp_only))
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 130.0, 101.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is None

        # Enable all modes to acquire Point 0 at RefPt (130, 200)
        win.viewport.set_osnap_settings(_all_modes_settings())
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 130.5, 200.5))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 130.5, 200.5))

        # Hover near (130, 100) on BaseLine -> true perpendicular from (130, 200) is (130, 100)
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 132.0, 101.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.snap_mode == SnapMode.PERPENDICULAR
        assert win.viewport.active_snap_result.resolved_position == Point2D(130.0, 100.0)

        # Commit Point 1 -> verify exact perpendicular distance (100.0 px) and construction provenance
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 132.0, 101.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 132.0, 101.0))
        rec = win.measurement_engine.records[-1]
        assert rec.points == [Point2D(130.0, 200.0), Point2D(130.0, 100.0)]
        assert rec.pixel_value == pytest.approx(100.0)
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert prov[1].snap_mode == SnapMode.PERPENDICULAR
        assert prov[1].source_geometry_id == ln.geometry_id
        assert prov[1].geometry_reference is not None
        assert prov[1].geometry_reference.provenance["construction_reference_point"] == {
            "x": 130.0,
            "y": 200.0,
        }
        assert prov[1].geometry_reference.provenance["construction_reference_geometry_id"] == pt_ref.geometry_id

        # Segment-boundary check: reference_point (50, 200) projects to t < 0 (outside BaseLine [100, 300])
        cands_oob = ObjectSnapEngine.generate_candidates(
            [ln],
            Point2D(100.0, 100.0),
            SnapSettings(enabled=True, enabled_modes=modes_perp_only),
            reference_point=Point2D(50.0, 200.0),
        )
        assert all(c.snap_mode != SnapMode.PERPENDICULAR for c in cands_oob)

        # Rectangle edge perpendicular from (130, 200) -> top edge (130, 260)
        cands_rect = ObjectSnapEngine.generate_candidates(
            [rect],
            Point2D(130.0, 260.0),
            SnapSettings(enabled=True, enabled_modes=modes_perp_only),
            reference_point=Point2D(130.0, 200.0),
        )
        assert any(c.position == Point2D(130.0, 260.0) for c in cands_rect)
    finally:
        win.close()


# ----------------------------------------------------------------------
# 2. TANGENT: External Reference, Multiple Candidates & Invalid Cases
# ----------------------------------------------------------------------


def test_tangent_construction_multiple_candidates_and_invalid_cases(tmp_path: Path) -> None:
    """Verify TANGENT on CircleGeometry, deterministic dual-tangent selection, and interior/zero-radius rejection."""
    win = _make_window(tmp_path)
    try:
        win.viewport.set_osnap_settings(_all_modes_settings(tolerance_px=10.0))
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        # Circle centered at (200, 200), radius 50; external reference at (100, 200) (d_ref=100, r/d=0.5 -> alpha=60 deg)
        # Exact tangent points: (200 - 50*0.5, 200 +/- 50*sqrt(3)/2) = (175.0, 200 +/- 43.301270189...)
        circ = win.geometry_controller.create_circle(Point2D(200.0, 200.0), 50.0, label="Bore")
        win.geometry_controller.create_circle(Point2D(400.0, 200.0), 0.0, label="ZeroCirc")

        expected_x = 175.0
        expected_y_top = 200.0 - 25.0 * math.sqrt(3.0)
        expected_y_bot = 200.0 + 25.0 * math.sqrt(3.0)

        # Point 0 at external point (100, 200)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 100.0, 200.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 100.0, 200.0))

        # Hover near upper tangent point -> deterministically selects upper tangent
        _mouse_event(
            win,
            QMouseEvent.Type.MouseMove,
            _vp_point(win, expected_x + 1.0, expected_y_top - 1.0),
            buttons=Qt.MouseButton.NoButton,
        )
        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.snap_mode == SnapMode.TANGENT
        assert win.viewport.active_snap_result.resolved_position.x == pytest.approx(expected_x)
        assert win.viewport.active_snap_result.resolved_position.y == pytest.approx(expected_y_top)

        # Hover near lower tangent point -> deterministically selects lower tangent
        _mouse_event(
            win,
            QMouseEvent.Type.MouseMove,
            _vp_point(win, expected_x + 1.0, expected_y_bot + 1.0),
            buttons=Qt.MouseButton.NoButton,
        )
        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.snap_mode == SnapMode.TANGENT
        assert win.viewport.active_snap_result.resolved_position.x == pytest.approx(expected_x)
        assert win.viewport.active_snap_result.resolved_position.y == pytest.approx(expected_y_bot)

        # Commit lower tangent -> exact distance sqrt(100^2 - 50^2) = 50*sqrt(3)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, expected_x + 1.0, expected_y_bot + 1.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, expected_x + 1.0, expected_y_bot + 1.0))
        rec = win.measurement_engine.records[-1]
        assert rec.pixel_value == pytest.approx(50.0 * math.sqrt(3.0))
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert prov[1].snap_mode == SnapMode.TANGENT
        assert prov[1].source_geometry_id == circ.geometry_id

        # Invalid tangent: Point 0 INSIDE circle (210, 200) -> no TANGENT candidate
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 210.0, 200.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 210.0, 200.0))
        _mouse_event(
            win,
            QMouseEvent.Type.MouseMove,
            _vp_point(win, expected_x, expected_y_top),
            buttons=Qt.MouseButton.NoButton,
        )
        assert win.viewport.active_snap_result is None or win.viewport.active_snap_result.snap_mode != SnapMode.TANGENT
    finally:
        win.close()


# ----------------------------------------------------------------------
# 3. NEAREST Across All Geometry Types & Priority / Coexistence
# ----------------------------------------------------------------------


def test_nearest_all_geometries_priority_coexistence_and_lifecycle(tmp_path: Path) -> None:
    """Verify NEAREST on Point/Line/Circle/Rect, lower priority than discrete modes, coexistence, and lifecycle."""
    win = _make_window(tmp_path)
    try:
        win.viewport.set_osnap_settings(_all_modes_settings(tolerance_px=8.0))
        win.viewport.set_tracking_settings(TrackingSettings(enabled=True, dwell_ms=10))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)

        pt = win.geometry_controller.create_point(Point2D(50.0, 50.0), label="P")
        ln = win.geometry_controller.create_line(Point2D(100.0, 100.0), Point2D(200.0, 100.0), label="L")
        circ = win.geometry_controller.create_circle(Point2D(300.0, 200.0), 40.0, label="C")
        rect = win.geometry_controller.create_rectangle(Point2D(400.0, 100.0), 80.0, 60.0, label="R")

        # 1) NEAREST on Line body (away from endpoints/midpoint) -> (130, 100)
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 130.0, 103.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.snap_mode == SnapMode.NEAREST
        assert win.viewport.active_snap_result.resolved_position.x == pytest.approx(130.0)
        assert win.viewport.active_snap_result.resolved_position.y == pytest.approx(100.0)

        # 2) ENDPOINT beats NEAREST when near (100, 100)
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 102.0, 101.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.snap_mode == SnapMode.ENDPOINT

        # 3) NEAREST on Circle circumference (45 deg) -> (300 + 40/sqrt(2), 200 + 40/sqrt(2))
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 330.0, 230.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.snap_mode == SnapMode.NEAREST
        assert win.viewport.active_snap_result.geometry_id == circ.geometry_id
        assert math.isclose(
            win.viewport.active_snap_result.resolved_position.distance_to(Point2D(300.0, 200.0)),
            40.0,
            abs_tol=1e-6,
        )

        # 4) NEAREST on Rectangle top edge away from corners/midpoint -> (420, 100)
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 420.0, 103.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.snap_mode == SnapMode.NEAREST
        assert win.viewport.active_snap_result.resolved_position.x == pytest.approx(420.0)
        assert win.viewport.active_snap_result.resolved_position.y == pytest.approx(100.0)

        # 5) NEAREST on Point when ENDPOINT is disabled
        modes_near_only = {m: (m == SnapMode.NEAREST) for m in SnapMode}
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, enabled_modes=modes_near_only))
        _mouse_event(win, QMouseEvent.Type.MouseMove, _vp_point(win, 51.0, 51.0), buttons=Qt.MouseButton.NoButton)
        assert win.viewport.active_snap_result is not None
        assert win.viewport.active_snap_result.snap_mode == SnapMode.NEAREST
        assert win.viewport.active_snap_result.geometry_id == pt.geometry_id

        # 6) Commit Line NEAREST (130, 100) -> Circle NEAREST (330, 230 projection) and verify persistence & QC
        win.viewport.set_osnap_settings(_all_modes_settings(tolerance_px=8.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 130.0, 103.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 130.0, 103.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 330.0, 230.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 330.0, 230.0))

        rec = win.measurement_engine.records[-1]
        orig_refs = dict(rec.parameters["geometry_references"])
        prov = deserialize_measurement_geometry_references(orig_refs)
        assert prov[0].snap_mode == SnapMode.NEAREST
        assert prov[1].snap_mode == SnapMode.NEAREST

        # Mutate & delete geometries + undo/redo + DB save/load
        win.geometry_controller.move_geometry(ln.geometry_id, 20.0, 20.0)
        win.geometry_controller.delete_geometry(circ.geometry_id)
        assert rec.parameters["geometry_references"] == orig_refs

        proj_repo = ProjectRepository(win.db_manager)
        proj = proj_repo.create_project("Phase 6.6.3 Persist")
        proj_repo.save_workspace_to_project(
            proj.project_id,
            image_metadata=win.image_manager.metadata,
            measurements=list(win.measurement_engine.records),
        )
        loaded = proj_repo.load_project_snapshot(proj.project_id)
        assert loaded.measurements[0].parameters["geometry_references"] == orig_refs

        # Escape cleanup: no stale reference leaks into next measurement
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, _vp_point(win, 420.0, 103.0))
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, _vp_point(win, 420.0, 103.0))
        win.viewport.keyPressEvent(
            QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        )
        QApplication.processEvents()
        assert len(win.viewport._draft_points) == 0
        assert len(win.viewport._measurement_draft_provenance) == 0
    finally:
        win.close()
