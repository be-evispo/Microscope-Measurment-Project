"""Phase 6.10.3 tests: Exact Geometry Construction Engine."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from app.constants import MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.geometry_overlay import (
    CircleGeometry,
    ConstructionStatus,
    GeometryConstructionEngine,
    GeometryConstructionError,
    GeometryInputMode,
    LineGeometry,
    RectangleGeometry,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_models import MeasurementRecord
from database.database import DatabaseSessionManager
from database.geometry_repository import GeometryRepository
from database.repositories import ImageRecordRepository, ProjectRepository
from features.geometry.geometry_controller import GeometryController


def _iso_cal(um_per_px: float = 0.5, *, status: str = CalibrationStatus.VALID.value) -> CalibrationSnapshot:
    return CalibrationSnapshot(
        calibration_id="CAL-ISO-1",
        version=2,
        scale_x_um_per_pixel=um_per_px,
        scale_y_um_per_pixel=um_per_px,
        calibration_status=status,
    )


def _aniso_cal(sx: float = 0.5, sy: float = 1.0) -> CalibrationSnapshot:
    return CalibrationSnapshot(
        calibration_id="CAL-ANISO-1",
        version=3,
        scale_x_um_per_pixel=sx,
        scale_y_um_per_pixel=sy,
        calibration_status=CalibrationStatus.VALID.value,
    )


# ---------------------------------------------------------------------------
# A. Line Construction & Refinement
# ---------------------------------------------------------------------------


def test_numeric_line_construction_and_screen_clockwise_convention() -> None:
    engine = GeometryConstructionEngine()
    res = engine.construct_line(
        Point2D(10.25, 20.5),
        length=100.125,
        angle_deg=30.0,
        unit=MeasurementUnit.PIXEL,
    )
    assert res.status == ConstructionStatus.VALID
    line = res.geometry
    assert isinstance(line, LineGeometry)
    assert line.start == Point2D(10.25, 20.5)

    # Independent expected values: +X right, +Y down => +30 deg moves right & down (clockwise)
    expected_x1 = 10.25 + 100.125 * math.cos(math.radians(30.0))
    expected_y1 = 20.5 + 100.125 * math.sin(math.radians(30.0))
    assert math.isclose(line.end.x, expected_x1, rel_tol=1e-12, abs_tol=1e-12)
    assert math.isclose(line.end.y, expected_y1, rel_tol=1e-12, abs_tol=1e-12)
    assert line.end.y > line.start.y
    assert line.definition_spec is not None
    assert line.definition_spec.input_mode == GeometryInputMode.NUMERIC
    assert line.definition_spec.parameters == {"length": 100.125, "angle_deg": 30.0}


def test_interactive_to_numeric_line_refinement_preserves_start_and_provenance() -> None:
    engine = GeometryConstructionEngine()
    interactive_line = LineGeometry(
        geometry_id="GEO-LINE-REF",
        start=Point2D(50.0, 60.0),
        end=Point2D(81.4, 72.9),
        label="Trace A",
        snap_provenance={"start": {"snapped": True, "source": "endpoint"}, "end": {"snapped": False}},
    )
    res = engine.refine_line(
        interactive_line,
        length=40.0,
        angle_deg=90.0,
        unit=MeasurementUnit.PIXEL,
    )
    refined = res.geometry
    assert isinstance(refined, LineGeometry)
    assert refined.geometry_id == "GEO-LINE-REF"
    assert refined.label == "Trace A"
    assert refined.start == Point2D(50.0, 60.0)
    assert math.isclose(refined.end.x, 50.0, abs_tol=1e-12)
    assert math.isclose(refined.end.y, 100.0, abs_tol=1e-12)
    assert refined.snap_provenance["start"] == {"snapped": True, "source": "endpoint"}
    assert refined.definition_spec is not None
    assert refined.definition_spec.input_mode == GeometryInputMode.HYBRID


# ---------------------------------------------------------------------------
# B. Circle Construction & Consistency
# ---------------------------------------------------------------------------


def test_circle_radius_diameter_consistency() -> None:
    engine = GeometryConstructionEngine()
    res_r = engine.construct_circle(Point2D(10.0, 20.0), radius=12.5)
    assert isinstance(res_r.geometry, CircleGeometry)
    assert res_r.geometry.radius == 12.5

    res_d = engine.construct_circle(Point2D(10.0, 20.0), diameter=25.0)
    assert isinstance(res_d.geometry, CircleGeometry)
    assert res_d.geometry.radius == 12.5

    res_both = engine.construct_circle(Point2D(10.0, 20.0), radius=12.5, diameter=25.0)
    assert isinstance(res_both.geometry, CircleGeometry)
    assert res_both.geometry.radius == 12.5

    with pytest.raises(GeometryConstructionError) as exc_info:
        engine.construct_circle(Point2D(10.0, 20.0), radius=12.5, diameter=25.1)
    assert exc_info.value.status == ConstructionStatus.INVALID_PARAMETER


# ---------------------------------------------------------------------------
# C. Rectangle Construction (Axis-Aligned Only)
# ---------------------------------------------------------------------------


def test_rectangle_construction_and_refinement_axis_aligned() -> None:
    engine = GeometryConstructionEngine()
    res = engine.construct_rectangle(Point2D(15.5, 25.25), width=80.0, height=45.0)
    rect = res.geometry
    assert isinstance(rect, RectangleGeometry)
    assert rect.origin == Point2D(15.5, 25.25)
    assert rect.width == 80.0
    assert rect.height == 45.0
    assert rect.bottom_right == Point2D(95.5, 70.25)
    assert res.metadata["rotation_deg"] == 0.0

    refined = engine.refine_rectangle(rect, width=100.0).geometry
    assert isinstance(refined, RectangleGeometry)
    assert refined.origin == Point2D(15.5, 25.25)
    assert refined.width == 100.0
    assert refined.height == 45.0


# ---------------------------------------------------------------------------
# D. Physical Unit Conversion & Calibration Behavior
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("unit", "value", "expected_um"),
    [
        (MeasurementUnit.MICROMETER, 50.0, 50.0),
        (MeasurementUnit.MILLIMETER, 0.25, 250.0),
        (MeasurementUnit.CENTIMETER, 0.01, 100.0),
    ],
)
def test_isotropic_physical_conversion_all_supported_units(
    unit: MeasurementUnit, value: float, expected_um: float
) -> None:
    engine = GeometryConstructionEngine()
    cal = _iso_cal(um_per_px=0.5)  # 0.5 um/px => 2 px per um

    line_res = engine.construct_line(Point2D(0.0, 0.0), length=value, angle_deg=0.0, unit=unit, calibration=cal)
    assert math.isclose(line_res.pixel_metrics["length_px"], expected_um / 0.5, rel_tol=1e-12)
    assert math.isclose(
        cal.distance_between_points(line_res.geometry.start, line_res.geometry.end, unit),
        value,
        rel_tol=1e-12,
    )

    circle_res = engine.construct_circle(Point2D(10.0, 10.0), radius=value, unit=unit, calibration=cal)
    assert math.isclose(circle_res.geometry.radius, expected_um / 0.5, rel_tol=1e-12)

    rect_res = engine.construct_rectangle(Point2D(0.0, 0.0), width=value, height=value * 2.0, unit=unit, calibration=cal)
    assert math.isclose(rect_res.geometry.width, expected_um / 0.5, rel_tol=1e-12)
    assert math.isclose(rect_res.geometry.height, (expected_um * 2.0) / 0.5, rel_tol=1e-12)


def test_anisotropic_line_conversion_distinguishes_image_and_physical_angles() -> None:
    engine = GeometryConstructionEngine()
    cal = _aniso_cal(sx=0.5, sy=1.0)

    # Case 1: Image-space angle = 45 deg, physical length = 50 um
    res_img = engine.construct_line(
        Point2D(0.0, 0.0),
        length=50.0,
        angle_deg=45.0,
        unit=MeasurementUnit.MICROMETER,
        calibration=cal,
        angle_in_physical_space=False,
    )
    line_img = res_img.geometry
    assert isinstance(line_img, LineGeometry)
    # Physical length must equal 50 um exactly
    assert math.isclose(
        cal.distance_between_points(line_img.start, line_img.end, MeasurementUnit.MICROMETER),
        50.0,
        rel_tol=1e-12,
    )
    # Image angle is 45 deg, physical angle is atan2(1.0 * sin45, 0.5 * cos45) = atan2(1.0, 0.5)
    assert math.isclose(res_img.metadata["image_angle_deg"], 45.0, rel_tol=1e-12)
    expected_phys_angle = math.degrees(math.atan2(1.0, 0.5))
    assert math.isclose(res_img.metadata["physical_angle_deg"], expected_phys_angle, rel_tol=1e-12)

    # Case 2: Physical-space angle = 45 deg, physical length = 50 um
    res_phys = engine.construct_line(
        Point2D(0.0, 0.0),
        length=50.0,
        angle_deg=45.0,
        unit=MeasurementUnit.MICROMETER,
        calibration=cal,
        angle_in_physical_space=True,
    )
    line_phys = res_phys.geometry
    assert isinstance(line_phys, LineGeometry)
    assert math.isclose(
        cal.distance_between_points(line_phys.start, line_phys.end, MeasurementUnit.MICROMETER),
        50.0,
        rel_tol=1e-12,
    )
    expected_img_angle = math.degrees(math.atan2(1.0 / 1.0, 1.0 / 0.5))
    assert math.isclose(res_phys.metadata["image_angle_deg"], expected_img_angle, rel_tol=1e-12)
    assert math.isclose(res_phys.metadata["physical_angle_deg"], 45.0, rel_tol=1e-12)


def test_anisotropic_rectangle_and_circle_rejection() -> None:
    engine = GeometryConstructionEngine()
    cal = _aniso_cal(sx=0.5, sy=2.0)

    rect_res = engine.construct_rectangle(
        Point2D(10.0, 20.0),
        width=50.0,
        height=100.0,
        unit=MeasurementUnit.MICROMETER,
        calibration=cal,
    )
    rect = rect_res.geometry
    assert isinstance(rect, RectangleGeometry)
    assert math.isclose(rect.width, 100.0, rel_tol=1e-12)  # 50 / 0.5
    assert math.isclose(rect.height, 50.0, rel_tol=1e-12)  # 100 / 2.0

    # Physical circle rejected under anisotropic calibration
    with pytest.raises(GeometryConstructionError) as exc_info:
        engine.construct_circle(
            Point2D(10.0, 20.0),
            radius=25.0,
            unit=MeasurementUnit.MICROMETER,
            calibration=cal,
        )
    assert exc_info.value.status == ConstructionStatus.ANISOTROPIC_CALIBRATION_UNSUPPORTED

    # Pixel circle remains available under anisotropic calibration
    px_circle = engine.construct_circle(
        Point2D(10.0, 20.0),
        radius=25.0,
        unit=MeasurementUnit.PIXEL,
        calibration=cal,
    )
    assert px_circle.status == ConstructionStatus.VALID
    assert px_circle.geometry.radius == 25.0


def test_invalid_calibration_rejects_physical_but_allows_pixel() -> None:
    engine = GeometryConstructionEngine()
    invalid_cal = _iso_cal(status=CalibrationStatus.INVALID.value)

    for cal in (None, invalid_cal):
        with pytest.raises(GeometryConstructionError) as exc_info:
            engine.construct_line(Point2D(0.0, 0.0), 10.0, 0.0, unit=MeasurementUnit.MICROMETER, calibration=cal)
        assert exc_info.value.status == ConstructionStatus.CALIBRATION_REQUIRED

        px_res = engine.construct_line(Point2D(0.0, 0.0), 10.0, 0.0, unit=MeasurementUnit.PIXEL, calibration=cal)
        assert px_res.status == ConstructionStatus.VALID


# ---------------------------------------------------------------------------
# E. Validation Rejections (NaN, Inf, Zero, Negative)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_val", [0.0, -5.0, math.nan, math.inf, -math.inf])
def test_rejects_nonpositive_and_nonfinite_dimensions(bad_val: float) -> None:
    engine = GeometryConstructionEngine()
    with pytest.raises(GeometryConstructionError) as e_line:
        engine.construct_line(Point2D(0.0, 0.0), bad_val, 0.0)
    assert e_line.value.status == ConstructionStatus.INVALID_PARAMETER

    with pytest.raises(GeometryConstructionError) as e_circ:
        engine.construct_circle(Point2D(0.0, 0.0), radius=bad_val)
    assert e_circ.value.status == ConstructionStatus.INVALID_PARAMETER

    with pytest.raises(GeometryConstructionError) as e_rect:
        engine.construct_rectangle(Point2D(0.0, 0.0), width=bad_val, height=10.0)
    assert e_rect.value.status == ConstructionStatus.INVALID_PARAMETER


@pytest.mark.parametrize("bad_angle", [math.nan, math.inf, -math.inf])
def test_rejects_nonfinite_angle(bad_angle: float) -> None:
    engine = GeometryConstructionEngine()
    with pytest.raises(GeometryConstructionError) as exc_info:
        engine.construct_line(Point2D(0.0, 0.0), 10.0, bad_angle)
    assert exc_info.value.status == ConstructionStatus.INVALID_PARAMETER


# ---------------------------------------------------------------------------
# F. GeometryController Integration, Preview/Commit Parity, Undo/Redo, Persistence
# ---------------------------------------------------------------------------


def test_controller_preview_commit_parity_undo_redo_and_existing_compatibility(tmp_path: Path) -> None:
    db = DatabaseSessionManager(tmp_path / "phase_6_10_3.db")
    try:
        db.create_tables()
        proj = ProjectRepository(db).create_project("Phase 6.10.3")
        img_path = tmp_path / "sample.png"
        img_path.write_bytes(b"img-bytes")
        meta = ImageMetadata(
            image_id="IMG-6-10-3",
            filename="sample.png",
            file_path=img_path,
            width=1920,
            height=1080,
            extra_attributes={"content_hash": "hash-6-10-3"},
        )
        ImageRecordRepository(db).upsert(meta, project_id=proj.project_id)

        ctrl = GeometryController(db_manager=db)
        ctrl.switch_active_image(meta, save_pending=False)

        # Existing interactive creation still works
        legacy_line = ctrl.create_line(Point2D(0.0, 0.0), Point2D(30.0, 40.0), label="Interactive")
        assert len(ctrl.manager.list_geometries()) == 1

        # Preview does NOT mutate GeometryManager
        cal = _iso_cal(um_per_px=0.5)
        preview = ctrl.preview_numeric_line(
            Point2D(10.0, 20.0),
            length=25.0,
            angle_deg=0.0,
            unit=MeasurementUnit.MICROMETER,
            calibration=cal,
            label="Numeric",
        )
        assert len(ctrl.manager.list_geometries()) == 1

        # Commit adds in 1 undoable operation with exact parity
        committed = ctrl.commit_construction(preview)
        assert committed.geometry_id == preview.geometry.geometry_id
        assert isinstance(committed, LineGeometry)
        assert math.isclose(committed.start.distance_to(committed.end), 50.0, rel_tol=1e-12)
        assert len(ctrl.manager.list_geometries()) == 2

        # 1 Undo removes committed numeric line; 1 Redo restores it
        assert ctrl.undo() is True
        assert len(ctrl.manager.list_geometries()) == 1
        assert ctrl.redo() is True
        assert len(ctrl.manager.list_geometries()) == 2

        # Refine interactive line in 1 undoable operation
        refined = ctrl.refine_geometry(legacy_line.geometry_id, length=100.0, angle_deg=0.0)
        assert isinstance(refined, LineGeometry)
        assert refined.geometry_id == legacy_line.geometry_id
        assert math.isclose(refined.start.distance_to(refined.end), 100.0, rel_tol=1e-12)
        assert ctrl.undo() is True
        reverted = ctrl.manager.get_geometry(legacy_line.geometry_id)
        assert isinstance(reverted, LineGeometry)
        assert math.isclose(reverted.start.distance_to(reverted.end), 50.0, rel_tol=1e-12)
        assert ctrl.redo() is True

        # Save and reload from SQLite
        assert ctrl.save_active_geometry() is True
        loaded = GeometryRepository(db).load_for_image_verified(meta)
        assert len(loaded.geometries) == 2

        # Historical measurement record integrity check: unaffected by geometry construction/refinement
        hist_cal = _iso_cal(um_per_px=1.0)
        from app.constants import MeasurementToolType

        hist_rec = MeasurementRecord(
            measurement_id="MEAS-HIST-1",
            measurement_type=MeasurementToolType.DISTANCE,
            points=[Point2D(0.0, 0.0), Point2D(10.0, 0.0)],
            pixel_value=10.0,
            physical_value=10.0,
            unit=MeasurementUnit.MICROMETER,
            associated_image_id=meta.image_id,
            calibration_snapshot=hist_cal,
        )
        ctrl.commit_numeric_rectangle(Point2D(5.0, 5.0), width=10.0, height=20.0, unit=MeasurementUnit.MICROMETER, calibration=cal)
        assert hist_rec.pixel_value == 10.0
        assert hist_rec.physical_value == 10.0
        assert hist_rec.calibration_snapshot == hist_cal
    finally:
        db.close()
