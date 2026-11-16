"""Unit and integration tests for MeasurementEngine, all 16 tools, and UI interaction."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_profile import CalibrationProfile
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_engine import MeasurementEngine
from core.measurement.measurement_models import MeasurementRecord


def test_measurement_engine_add_remove_undo_redo() -> None:
    engine = MeasurementEngine()
    rec = MeasurementRecord(
        measurement_type=MeasurementToolType.DISTANCE,
        points=[Point2D(0.0, 0.0), Point2D(30.0, 40.0)],
        pixel_value=50.0,
        label="D1",
    )
    engine.add_measurement(rec)
    assert len(engine.records) == 1
    assert not engine.records[0].is_calibrated
    assert engine.records[0].formatted_primary_value(2) == "50.00 px"

    assert engine.undo()
    assert len(engine.records) == 0

    assert engine.redo()
    assert len(engine.records) == 1

    assert engine.remove_measurement(rec.measurement_id)
    assert len(engine.records) == 0


@pytest.mark.parametrize(
    ("tool", "points", "expected_px"),
    [
        (MeasurementToolType.POINT, [Point2D(30.0, 40.0)], 50.0),
        (MeasurementToolType.DISTANCE, [Point2D(0.0, 0.0), Point2D(30.0, 40.0)], 50.0),
        (MeasurementToolType.HORIZONTAL_DISTANCE, [Point2D(10.0, 20.0), Point2D(85.0, 90.0)], 75.0),
        (MeasurementToolType.VERTICAL_DISTANCE, [Point2D(10.0, 20.0), Point2D(85.0, 90.0)], 70.0),
        (
            MeasurementToolType.PARALLEL_LINE,
            [Point2D(0.0, 0.0), Point2D(100.0, 0.0), Point2D(50.0, 40.0)],
            40.0,
        ),
        (
            MeasurementToolType.POLYLINE,
            [Point2D(0.0, 0.0), Point2D(30.0, 40.0), Point2D(30.0, 90.0)],
            100.0,
        ),
        (
            MeasurementToolType.ANGLE,
            [Point2D(100.0, 0.0), Point2D(0.0, 0.0), Point2D(0.0, 100.0)],
            90.0,
        ),
        (
            MeasurementToolType.RECTANGLE,
            [Point2D(0.0, 0.0), Point2D(40.0, 25.0)],
            1000.0,
        ),
        (
            MeasurementToolType.CIRCLE_CENTER,
            [Point2D(50.0, 50.0), Point2D(100.0, 50.0)],
            100.0,  # Diameter = 2 * 50
        ),
        (
            MeasurementToolType.RADIUS,
            [Point2D(50.0, 50.0), Point2D(100.0, 50.0)],
            50.0,   # Radius = 50
        ),
        (
            MeasurementToolType.DIAMETER,
            [Point2D(0.0, 50.0), Point2D(100.0, 50.0)],
            100.0,  # Diameter = 100
        ),
        (
            MeasurementToolType.CIRCLE_THREE_POINT,
            [Point2D(100.0, 50.0), Point2D(50.0, 100.0), Point2D(150.0, 100.0)],
            100.0,  # Diameter = 100
        ),
        (
            MeasurementToolType.ELLIPSE,
            [Point2D(0.0, 0.0), Point2D(100.0, 60.0)],
            math.pi * 50.0 * 30.0,
        ),
        (
            MeasurementToolType.POLYGON,
            [Point2D(0.0, 0.0), Point2D(60.0, 0.0), Point2D(60.0, 40.0), Point2D(0.0, 40.0)],
            2400.0,
        ),
        (
            MeasurementToolType.ARC,
            [Point2D(100.0, 0.0), Point2D(0.0, -100.0), Point2D(-100.0, 0.0)],
            math.pi * 100.0,  # Semicircle of radius 100
        ),
        (
            MeasurementToolType.FREEHAND_AREA,
            [Point2D(0.0, 0.0), Point2D(50.0, 0.0), Point2D(50.0, 50.0), Point2D(0.0, 50.0)],
            2500.0,
        ),
    ],
)
def test_compute_all_16_measurement_tools_and_calibration(
    tool: MeasurementToolType,
    points: list[Point2D],
    expected_px: float,
) -> None:
    cal = CalibrationProfile(
        profile_name="2 mm / 100 px",
        reference_distance=2.0,
        pixel_distance=100.0,  # scale = 0.02 mm/px
        unit=MeasurementUnit.MILLIMETER,
    )
    engine = MeasurementEngine()
    rec = engine.create_and_add(tool, points, calibration_profile=cal)
    assert math.isclose(rec.pixel_value, expected_px, rel_tol=1e-5)
    assert rec.is_calibrated
    assert rec.formatted_overlay_summary(2) != ""


def test_hit_testing_vertex_move_translation_and_metadata_editing() -> None:
    engine = MeasurementEngine()
    rec = engine.create_and_add(
        MeasurementToolType.DISTANCE,
        [Point2D(100.0, 100.0), Point2D(200.0, 100.0)],
        label="Shaft Width",
    )
    assert math.isclose(rec.pixel_value, 100.0)

    # Hit test vertex #1 at (200, 100)
    vhit = engine.hit_test_vertex(Point2D(202.0, 99.0), tolerance_image_px=5.0)
    assert vhit is not None
    assert vhit[0].measurement_id == rec.measurement_id
    assert vhit[1] == 1

    # Hit test segment midpoint at (150, 102)
    mhit = engine.hit_test_measurement(Point2D(150.0, 102.0), tolerance_image_px=5.0)
    assert mhit is not None
    assert mhit.measurement_id == rec.measurement_id

    # Move vertex #1 to (250, 100) -> new length = 150 px
    engine.move_vertex(rec.measurement_id, 1, Point2D(250.0, 100.0))
    assert math.isclose(rec.pixel_value, 150.0)

    # Translate measurement by (+20, +30) -> length remains 150 px, points shift
    engine.translate_measurement(rec.measurement_id, 20.0, 30.0)
    assert math.isclose(rec.pixel_value, 150.0)
    assert rec.points[0] == Point2D(120.0, 130.0)

    # Edit label, notes, color, visibility
    assert engine.update_label_and_notes(rec.measurement_id, label="Pin Pitch", notes="OK")
    assert rec.label == "Pin Pitch"
    assert rec.notes == "OK"
    assert engine.update_color(rec.measurement_id, "#FF0055")
    assert rec.color == "#FF0055"
    assert engine.set_visibility(rec.measurement_id, False)
    assert not rec.visible
    assert engine.hit_test_measurement(Point2D(150.0, 130.0), tolerance_image_px=5.0) is None


def test_configuration_persistence(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.json"
    mgr = ConfigurationManager(config_path=cfg_file)
    cfg = mgr.load()
    cfg.operator_name = "QA Engineer"
    cfg.default_unit = MeasurementUnit.MICROMETER.value
    cfg.add_recent_image(tmp_path / "sample.png")
    assert mgr.save()

    mgr2 = ConfigurationManager(config_path=cfg_file)
    loaded = mgr2.load()
    assert loaded.operator_name == "QA Engineer"
    assert loaded.default_unit == MeasurementUnit.MICROMETER.value
    assert len(loaded.recent_images) == 1


def test_main_window_and_measurement_controller_integration() -> None:
    from app.application import MicroMeasureApplication

    app = MicroMeasureApplication(["micromeasure"])
    win = app.main_window

    assert win.viewport.has_image
    assert win.viewport.image_dimensions == (1280, 800)

    # Select Distance tool and complete a measurement via MeasurementController
    win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)
    rec = win.measurement_controller._on_viewport_points_completed(
        MeasurementToolType.DISTANCE,
        [Point2D(100.0, 100.0), Point2D(500.0, 400.0)],
    )
    assert rec is not None
    assert math.isclose(rec.pixel_value, 500.0)
    assert win.results_panel.table.rowCount() == 1

    # Undo and Redo via controller
    assert win.measurement_controller.undo()
    assert win.results_panel.table.rowCount() == 0
    assert win.measurement_controller.redo()
    assert win.results_panel.table.rowCount() == 1

    # Delete selected measurement via controller
    assert win.measurement_controller.delete_selected_measurement()
    assert win.results_panel.table.rowCount() == 0
