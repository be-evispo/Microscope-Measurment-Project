"""Phase 6.6.6.4 tests: Cross-tool provenance & construction integrity for 3-point tools."""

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
    GeometryReferenceError,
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

THREE_POINT_MEASUREMENT_TOOLS = (
    MeasurementToolType.ANGLE,
    MeasurementToolType.PARALLEL_LINE,
    MeasurementToolType.CIRCLE_THREE_POINT,
    MeasurementToolType.ARC,
)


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
        image_id="IMG-6664-MAIN",
        width=600,
        height=400,
        filename="phase6664.png",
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
# 1. Ordered Construction, Reference-Point Mapping & P2 Provenance
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", THREE_POINT_MEASUREMENT_TOOLS)
def test_cross_tool_ordered_points_reference_mapping_and_p2_provenance(
    tmp_path: Path, tool: MeasurementToolType
) -> None:
    win = _make_window(tmp_path)
    try:
        p0 = win.geometry_controller.create_point(Point2D(100.25, 100.5), label="P0")
        p1 = win.geometry_controller.create_point(Point2D(200.5, 200.25), label="P1")
        l_vert = win.geometry_controller.create_line(Point2D(350.75, 50.0), Point2D(350.75, 350.0), label="L_vert")
        win.measurement_controller.select_tool(tool)

        # Before P0: ref is None
        assert win.viewport._measurement_reference_point_and_index() == (None, None)  # noqa: SLF001

        _click(win, 100.25, 100.5)
        # Before P1: ref is P0 (index 0)
        ref1, idx1 = win.viewport._measurement_reference_point_and_index()  # noqa: SLF001
        assert ref1 == Point2D(100.25, 100.5)
        assert idx1 == 0

        _click(win, 200.5, 200.25)
        # Before P2: ref is P1 (index 1)
        ref2, idx2 = win.viewport._measurement_reference_point_and_index()  # noqa: SLF001
        assert ref2 == Point2D(200.5, 200.25)
        assert idx2 == 1

        # P2 via PERPENDICULAR to l_vert from P1 -> (350.75, 200.25)
        _set_only_snap_mode(win, SnapMode.PERPENDICULAR)
        _move(win, 351.0, 201.0)
        assert win.viewport._active_snap_result is not None  # noqa: SLF001
        assert win.viewport._active_snap_result.resolved_position == Point2D(350.75, 200.25)  # noqa: SLF001
        _click(win, 351.0, 201.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.measurement_type == tool
        # Ordered floating-point coordinates preserved without integer truncation
        assert rec.points == [Point2D(100.25, 100.5), Point2D(200.5, 200.25), Point2D(350.75, 200.25)]

        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert len(prov) == 3
        assert [p.point_index for p in prov] == [0, 1, 2]
        assert all(p.source_image_id_override == "IMG-6664-MAIN" for p in prov)
        assert all(p.acquired_at is not None for p in prov)
        assert prov[0].source_geometry_id == p0.geometry_id
        assert prov[1].source_geometry_id == p1.geometry_id
        assert prov[2].source_geometry_id == l_vert.geometry_id
        assert prov[2].snap_mode == SnapMode.PERPENDICULAR
        assert prov[2].geometry_reference is not None
        snap_prov = prov[2].geometry_reference.snapshot.provenance
        assert snap_prov["construction_reference_geometry_id"] == p1.geometry_id
        assert snap_prov["construction_reference_geometry_id"] != p0.geometry_id
        assert snap_prov["construction_reference_point"] == {"x": 200.5, "y": 200.25}

        # Commit cleanup verified
        assert win.viewport._draft_points == []  # noqa: SLF001
        assert win.viewport._measurement_draft_provenance == []  # noqa: SLF001
        assert win.viewport.tracking_manager.references == ()
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 2. Global Constraint Precedence & Preview/Commit Parity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", THREE_POINT_MEASUREMENT_TOOLS)
def test_cross_tool_constraint_precedence_and_preview_parity(
    tmp_path: Path, tool: MeasurementToolType
) -> None:
    win = _make_window(tmp_path, with_vertical_edge_at_x=255)
    try:
        # Place OSNAP point at (250, 150) near vertical edge at x=255
        p_osnap = win.geometry_controller.create_point(Point2D(250.0, 150.0), label="P_osnap")
        p_ost = win.geometry_controller.create_point(Point2D(400.0, 240.0), label="P_ost")
        win.edge_snap_controller.measurement_config.enabled = True
        win.edge_snap_controller.measurement_config.auto_accept = True
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        win.measurement_controller.select_tool(tool)

        # P0: Explicit OSNAP at (250, 150) must beat Raster Edge Snap (x=255)
        _click(win, 252.0, 151.0)

        # P1: OST horizontal alignment from P_ost (y=240) must beat Ortho & Edge Snap
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _acquire_ost_ref(win, 400.0, 240.0)
        _move(win, 310.0, 241.0)
        assert win.viewport._active_tracking_result is not None  # noqa: SLF001
        assert win.viewport._active_tracking_result.resolved_position.y == pytest.approx(240.0, abs=1e-6)  # noqa: SLF001
        _click(win, 310.0, 241.0)

        # P2: Ortho horizontal from P1 (y=240) beats Raw & Edge Snap when OST cleared
        win.viewport.set_tracking_settings(TrackingSettings(enabled=False))
        _click(win, 253.0, 248.0)

        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.points[0] == Point2D(250.0, 150.0)
        assert rec.points[1].y == pytest.approx(240.0, abs=1e-6)
        assert rec.points[2].y == pytest.approx(240.0, abs=1e-6)

        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert prov[0].acquisition_method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE
        assert prov[0].source_geometry_id == p_osnap.geometry_id
        assert prov[1].acquisition_method == MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT
        assert prov[1].geometry_reference is None
        assert prov[2].acquisition_method == MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT
        assert prov[2].geometry_reference is None
        assert p_ost is not None
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 3. Draft Lifecycle, Cancellation & Cross-Tool State Isolation
# ---------------------------------------------------------------------------


def test_cross_tool_switching_isolation_and_cancellations(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        p0 = win.geometry_controller.create_point(Point2D(100.0, 100.0), label="P0")
        win.geometry_controller.create_point(Point2D(200.0, 100.0), label="P1")

        sequence = [
            MeasurementToolType.ANGLE,
            MeasurementToolType.ARC,
            MeasurementToolType.CIRCLE_THREE_POINT,
            MeasurementToolType.PARALLEL_LINE,
            MeasurementToolType.ANGLE,
            MeasurementToolType.DISTANCE,
        ]
        for prev_tool, next_tool in zip(sequence[:-1], sequence[1:]):
            win.measurement_controller.select_tool(prev_tool)
            _acquire_ost_ref(win, 100.0, 100.0)
            _click(win, 100.0, 100.0)
            assert len(win.viewport._draft_points) == 1  # noqa: SLF001
            assert len(win.viewport._measurement_draft_provenance) == 1  # noqa: SLF001

            # Switch tool -> complete isolation
            win.measurement_controller.select_tool(next_tool)
            assert win.viewport._draft_points == []  # noqa: SLF001
            assert win.viewport._measurement_draft_provenance == []  # noqa: SLF001
            assert win.viewport._measurement_ref_context is None  # noqa: SLF001
            assert win.viewport.tracking_manager.references == ()
            assert len(win.measurement_engine.records) == 0

        # Right-click & Escape & Image switch cancellation
        win.measurement_controller.select_tool(MeasurementToolType.ARC)
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0, button=Qt.MouseButton.RightButton)
        assert win.viewport._draft_points == []  # noqa: SLF001

        _click(win, 100.0, 100.0)
        _press_key(win, Qt.Key.Key_Escape)
        assert win.viewport._draft_points == []  # noqa: SLF001

        _click(win, 100.0, 100.0)
        win.viewport.set_active_tracking_image_id("IMG-FOREIGN")
        assert win.viewport._draft_points == []  # noqa: SLF001
        assert win.viewport._measurement_draft_provenance == []  # noqa: SLF001
        assert p0 is not None
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 4. Historical Integrity, Persistence, Undo/Redo, QC & Legacy/Malformed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", THREE_POINT_MEASUREMENT_TOOLS)
def test_cross_tool_historical_integrity_persistence_qc_and_legacy(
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
        p0 = win.geometry_controller.create_point(Point2D(100.0, 100.0), label="P0")
        p1 = win.geometry_controller.create_point(Point2D(200.0, 100.0), label="P1")
        p2 = win.geometry_controller.create_point(Point2D(200.0, 200.0), label="P2")

        win.measurement_controller.select_tool(tool)
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _click(win, 200.0, 200.0)
        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        orig_pts = list(rec.points)
        orig_px = rec.pixel_value
        orig_refs = dict(rec.parameters["geometry_references"])

        # QC association
        _p, ver = win.inspection_controller.engine.create_profile(
            f"QC-{tool.value}",
            "CrossTool",
            characteristics=[
                {
                    "characteristic_code": "X1",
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

        # Mutate, hide, and delete source geometries -> committed measurement immutable
        win.geometry_controller.move_geometry(p0.geometry_id, 50.0, 50.0)
        win.geometry_controller.set_visibility(p1.geometry_id, False)
        win.geometry_controller.delete_geometry(p2.geometry_id)
        assert rec.points == orig_pts
        assert rec.pixel_value == pytest.approx(orig_px)
        assert rec.parameters["geometry_references"] == orig_refs

        # Calibration recomputation & invalidation preserve provenance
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

        # Undo / Redo
        win.measurement_controller.undo()
        assert len(win.measurement_engine.records) == 0
        win.measurement_controller.redo()
        assert len(win.measurement_engine.records) == 1
        assert win.measurement_engine.records[0].parameters["geometry_references"] == orig_refs

        # Project save / load
        proj_repo = ProjectRepository(win.db_manager)
        proj = proj_repo.create_project(f"Phase 6.6.6.4 {tool.value}")
        proj_repo.save_workspace_to_project(
            proj.project_id,
            image_metadata=win.image_manager.metadata,
            measurements=list(win.measurement_engine.records),
            active_calibration_profile_id=prof.profile_id,
        )
        loaded = proj_repo.load_project_snapshot(proj.project_id)
        assert len(loaded.measurements) == 1
        assert loaded.measurements[0].points == orig_pts
        assert loaded.measurements[0].parameters["geometry_references"] == orig_refs

        # Malformed provenance raises GeometryReferenceError cleanly without corrupting state,
        # and legacy records without geometry_references hydrate cleanly via ProjectRepository
        for bad_payload in (None, "malformed", {"points": "not-a-list"}):
            with pytest.raises(GeometryReferenceError):
                deserialize_measurement_geometry_references(bad_payload)  # type: ignore[arg-type]

        legacy_rec = win.measurement_engine.create_and_add(
            measurement_type=tool,
            points=[Point2D(10.0, 10.0), Point2D(50.0, 10.0), Point2D(50.0, 50.0)],
            calibration_profile=prof,
            associated_image_id="IMG-6664-MAIN",
        )
        assert "geometry_references" not in legacy_rec.parameters
        proj_legacy = proj_repo.create_project(f"Legacy {tool.value}")
        proj_repo.save_workspace_to_project(
            proj_legacy.project_id,
            image_metadata=win.image_manager.metadata,
            measurements=[legacy_rec],
            active_calibration_profile_id=prof.profile_id,
        )
        loaded_legacy = proj_repo.load_project_snapshot(proj_legacy.project_id)
        assert len(loaded_legacy.measurements) == 1
        assert "geometry_references" not in loaded_legacy.measurements[0].parameters
    finally:
        win.close()
