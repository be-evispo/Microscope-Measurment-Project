"""Phase 6.6.7.4 tests: Cross-tool isolation, persistence & QC for variable-length tools."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationStatus
from core.drafting_assistance import (
    OrthoSettings,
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


def _make_window(tmp_path: Path) -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "settings.json")
    win = MainWindow(config_manager=cfg)
    win.resize(1200, 800)
    win.viewport.resize(600, 400)
    win.show()

    img = np.zeros((400, 600, 3), dtype=np.uint8)
    meta = ImageMetadata(
        image_id="IMG-6674-XTOOL",
        width=600,
        height=400,
        filename="phase6674_xtool.png",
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


def _click(win: MainWindow, img_x: float, img_y: float) -> None:
    pt = _vp_point(win, img_x, img_y)
    _mouse_event(win, QEvent.Type.MouseMove, pt, buttons=Qt.MouseButton.NoButton)
    _mouse_event(win, QEvent.Type.MouseButtonPress, pt)
    _mouse_event(win, QEvent.Type.MouseButtonRelease, pt, buttons=Qt.MouseButton.NoButton)


def test_cross_tool_transitions_clear_draft_provenance_and_tracking_state(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        win.geometry_controller.create_point(Point2D(100.0, 100.0), label="P0")
        win.geometry_controller.create_point(Point2D(200.0, 100.0), label="P1")
        win.geometry_controller.create_point(Point2D(200.0, 200.0), label="P2")

        transitions = [
            (MeasurementToolType.POLYLINE, MeasurementToolType.POLYGON),
            (MeasurementToolType.POLYGON, MeasurementToolType.DISTANCE),
            (MeasurementToolType.POLYGON, MeasurementToolType.POLYLINE),
            (MeasurementToolType.POLYLINE, MeasurementToolType.ANGLE),
            (MeasurementToolType.ANGLE, MeasurementToolType.POLYGON),
            (MeasurementToolType.POLYGON, MeasurementToolType.ARC),
            (MeasurementToolType.POLYGON, MeasurementToolType.CIRCLE_THREE_POINT),
            (MeasurementToolType.CIRCLE_THREE_POINT, MeasurementToolType.POLYLINE),
            (MeasurementToolType.POLYLINE, MeasurementToolType.PARALLEL_LINE),
            (MeasurementToolType.PARALLEL_LINE, MeasurementToolType.POLYGON),
        ]
        for prev_tool, next_tool in transitions:
            win.measurement_controller.select_tool(prev_tool)
            win.viewport.set_tracking_settings(TrackingSettings(enabled=True, dwell_ms=0))
            _mouse_event(win, QEvent.Type.MouseMove, _vp_point(win, 100.0, 100.0), buttons=Qt.MouseButton.NoButton)
            _mouse_event(win, QEvent.Type.MouseMove, _vp_point(win, 100.0, 100.0), buttons=Qt.MouseButton.NoButton)
            _click(win, 100.0, 100.0)
            assert len(win.viewport._draft_points) == 1  # noqa: SLF001
            assert len(win.viewport._measurement_draft_provenance) == 1  # noqa: SLF001

            win.measurement_controller.select_tool(next_tool)
            assert win.viewport._draft_points == []  # noqa: SLF001
            assert win.viewport._measurement_draft_provenance == []  # noqa: SLF001
            assert win.viewport._measurement_ref_context is None  # noqa: SLF001
            assert win.viewport.tracking_manager.references == ()
            assert len(win.measurement_engine.records) == 0
    finally:
        win.close()


@pytest.mark.parametrize("tool", [MeasurementToolType.POLYLINE, MeasurementToolType.POLYGON])
def test_variable_length_historical_integrity_persistence_undo_redo_and_qc(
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
        p3 = win.geometry_controller.create_point(Point2D(100.0, 200.0), label="P3")

        win.measurement_controller.select_tool(tool)
        for p in (p0, p1, p2, p3):
            _click(win, p.position.x, p.position.y)
        win.viewport._finish_multi_point_draft()  # noqa: SLF001
        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        orig_pts = list(rec.points)
        orig_px = rec.pixel_value
        orig_refs = dict(rec.parameters["geometry_references"])

        # QC association
        _p, ver = win.inspection_controller.engine.create_profile(
            f"QC-{tool.value}",
            "VarLenSpec",
            characteristics=[
                {
                    "characteristic_code": "V1",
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

        # Post-commit geometry mutation, hide, delete -> immutable
        win.geometry_controller.move_geometry(p0.geometry_id, 50.0, 50.0)
        win.geometry_controller.set_visibility(p1.geometry_id, False)
        win.geometry_controller.delete_geometry(p2.geometry_id)
        assert rec.points == orig_pts
        assert rec.pixel_value == pytest.approx(orig_px)
        assert rec.parameters["geometry_references"] == orig_refs

        # Calibration recomputation & invalidation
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
        proj = proj_repo.create_project(f"Phase 6.6.7.4 {tool.value}")
        proj_repo.save_workspace_to_project(
            proj.project_id,
            image_metadata=win.image_manager.metadata,
            measurements=list(win.measurement_engine.records),
            active_calibration_profile_id=prof.profile_id,
        )
        loaded = proj_repo.load_project_snapshot(proj.project_id)
        assert len(loaded.measurements) == 1
        assert loaded.measurements[0].parameters["geometry_references"] == orig_refs
        assert len(deserialize_measurement_geometry_references(loaded.measurements[0].parameters["geometry_references"])) == 4
    finally:
        win.close()
