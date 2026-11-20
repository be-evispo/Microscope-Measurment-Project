"""Phase 6.6.9 tests: Unified SNAP_ENABLED_MEASUREMENT_TOOLS capability & provenance guard."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import SNAP_ENABLED_MEASUREMENT_TOOLS, MeasurementToolType
from core.drafting_assistance import (
    MeasurementPointProvenance,
    OrthoSettings,
    SnapSettings,
    TrackingSettings,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from ui.main_window import MainWindow

EXPECTED_SNAPPED_TOOLS = frozenset(
    {
        MeasurementToolType.POINT,
        MeasurementToolType.DISTANCE,
        MeasurementToolType.HORIZONTAL_DISTANCE,
        MeasurementToolType.VERTICAL_DISTANCE,
        MeasurementToolType.RECTANGLE,
        MeasurementToolType.ELLIPSE,
        MeasurementToolType.CIRCLE_CENTER,
        MeasurementToolType.RADIUS,
        MeasurementToolType.DIAMETER,
        MeasurementToolType.ANGLE,
        MeasurementToolType.PARALLEL_LINE,
        MeasurementToolType.CIRCLE_THREE_POINT,
        MeasurementToolType.ARC,
        MeasurementToolType.POLYLINE,
        MeasurementToolType.POLYGON,
        MeasurementToolType.CALIBRATE,
    }
)

EXPECTED_EXCLUDED_TOOLS = frozenset(
    {
        MeasurementToolType.SELECT,
        MeasurementToolType.PAN,
        MeasurementToolType.FREEHAND_AREA,
    }
)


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
        image_id="IMG-6691-MAIN",
        width=600,
        height=400,
        filename="phase6691.png",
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


def test_capability_set_exact_membership_and_viewport_agreement(tmp_path: Path) -> None:
    assert SNAP_ENABLED_MEASUREMENT_TOOLS == EXPECTED_SNAPPED_TOOLS
    assert SNAP_ENABLED_MEASUREMENT_TOOLS.isdisjoint(EXPECTED_EXCLUDED_TOOLS)
    assert SNAP_ENABLED_MEASUREMENT_TOOLS | EXPECTED_EXCLUDED_TOOLS == frozenset(MeasurementToolType)

    win = _make_window(tmp_path)
    try:
        for tool in MeasurementToolType:
            win.measurement_controller.select_tool(tool)
            assert win.viewport._is_measurement_snap_tool() is (tool in SNAP_ENABLED_MEASUREMENT_TOOLS)  # noqa: SLF001
    finally:
        win.close()


def test_controller_rejects_missing_mismatched_and_malformed_provenance(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        pts = [Point2D(100.0, 100.0), Point2D(200.0, 100.0)]

        # 1) Missing/empty provenance -> omitted cleanly
        win.viewport._last_measurement_commit_provenance = ()  # noqa: SLF001
        rec1 = win.measurement_controller._on_viewport_points_completed(MeasurementToolType.DISTANCE, pts)  # noqa: SLF001
        assert rec1 is not None
        assert "geometry_references" not in rec1.parameters

        # 2) Mismatched provenance count (1 entry for 2 points) -> rejected/omitted
        win.viewport._last_measurement_commit_provenance = (  # noqa: SLF001
            MeasurementPointProvenance.from_ortho_constraint(
                point_index=0,
                raw_cursor_point=pts[0],
                acquired_point=pts[0],
                source_image_id="IMG-6691-MAIN",
            ),
        )
        rec2 = win.measurement_controller._on_viewport_points_completed(MeasurementToolType.DISTANCE, pts)  # noqa: SLF001
        assert rec2 is not None
        assert "geometry_references" not in rec2.parameters

        # 3) Malformed provenance entry -> rejected/omitted
        win.viewport._last_measurement_commit_provenance = ("bad", "entry")  # type: ignore[assignment]  # noqa: SLF001
        rec3 = win.measurement_controller._on_viewport_points_completed(MeasurementToolType.DISTANCE, pts)  # noqa: SLF001
        assert rec3 is not None
        assert "geometry_references" not in rec3.parameters

        # 4) Valid 2-entry provenance -> attached
        win.viewport._last_measurement_commit_provenance = (  # noqa: SLF001
            MeasurementPointProvenance.from_raw(
                point_index=0,
                raw_cursor_point=pts[0],
                acquired_point=pts[0],
                source_image_id="IMG-6691-MAIN",
            ),
            MeasurementPointProvenance.from_ortho_constraint(
                point_index=1,
                raw_cursor_point=Point2D(200.0, 108.0),
                acquired_point=pts[1],
                source_image_id="IMG-6691-MAIN",
            ),
        )
        rec4 = win.measurement_controller._on_viewport_points_completed(MeasurementToolType.DISTANCE, pts)  # noqa: SLF001
        assert rec4 is not None
        assert "geometry_references" in rec4.parameters
        assert len(rec4.parameters["geometry_references"]["points"]) == 2
    finally:
        win.close()
