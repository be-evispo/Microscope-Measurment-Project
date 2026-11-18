"""Comprehensive tests for GeometryDimensionDefinition, Manager, Persistence, and Controller (Phase 5C.2)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from app.constants import MeasurementUnit
from core.calibration.calibration_engine import CalibrationEngine
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.calibration.calibration_profile import CalibrationProfile
from core.geometry_overlay import (
    CircleGeometry,
    DimensionStatus,
    GeometryDimensionDefinition,
    GeometryDimensionType,
    GeometryManager,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    compatible_dimension_types,
    validate_dimension_compatibility,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from database.database import DatabaseSessionManager
from database.geometry_repository import GeometryRepository
from database.repositories import ImageRecordRepository
from features.geometry import GeometryController


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_image(image_id: str, width: int = 800, height: int = 600, h: str = "h1") -> ImageMetadata:
    return ImageMetadata(
        image_id=image_id,
        filename=f"{image_id}.png",
        width=width,
        height=height,
        extra_attributes={"content_hash": h},
    )


# ---------------------------------------------------------------------------
# 1. Domain & Compatibility Tests
# ---------------------------------------------------------------------------


def test_dimension_definition_validation_and_compatibility() -> None:
    p1 = PointGeometry(geometry_id="P1", position=Point2D(0.0, 0.0))
    p2 = PointGeometry(geometry_id="P2", position=Point2D(3.0, 4.0))
    l1 = LineGeometry(geometry_id="L1", start=Point2D(0.0, 0.0), end=Point2D(10.0, 0.0))
    l2 = LineGeometry(geometry_id="L2", start=Point2D(0.0, 5.0), end=Point2D(10.0, 5.0))
    c1 = CircleGeometry(geometry_id="C1", center=Point2D(0.0, 0.0), radius=5.0)
    c2 = CircleGeometry(geometry_id="C2", center=Point2D(20.0, 0.0), radius=3.0)
    r1 = RectangleGeometry(geometry_id="R1", origin=Point2D(0.0, 0.0), width=10.0, height=5.0)

    # All 14 types validate cleanly against their matching geometries
    valid_cases = [
        (GeometryDimensionType.POINT_TO_POINT_DISTANCE, (p1, p2)),
        (GeometryDimensionType.LINE_LENGTH, (l1,)),
        (GeometryDimensionType.LINE_ORIENTATION, (l1,)),
        (GeometryDimensionType.CIRCLE_RADIUS, (c1,)),
        (GeometryDimensionType.CIRCLE_DIAMETER, (c1,)),
        (GeometryDimensionType.CIRCLE_CENTER_DISTANCE, (c1, c2)),
        (GeometryDimensionType.CIRCLE_EDGE_CLEARANCE, (c1, c2)),
        (GeometryDimensionType.POINT_TO_LINE_DISTANCE, (p1, l1)),
        (GeometryDimensionType.PARALLEL_LINE_SEPARATION, (l1, l2)),
        (GeometryDimensionType.LINE_TO_LINE_ANGLE, (l1, l2)),
        (GeometryDimensionType.RECTANGLE_WIDTH, (r1,)),
        (GeometryDimensionType.RECTANGLE_HEIGHT, (r1,)),
        (GeometryDimensionType.RECTANGLE_AREA, (r1,)),
        (GeometryDimensionType.RECTANGLE_PERIMETER, (r1,)),
    ]
    for dtype, geoms in valid_cases:
        ok, reason = validate_dimension_compatibility(dtype, geoms)
        assert ok, f"{dtype} failed unexpectedly: {reason}"

    # Two circles expose BOTH explicit types, never auto-chosen
    circle_pair_types = compatible_dimension_types((c1, c2))
    assert GeometryDimensionType.CIRCLE_CENTER_DISTANCE in circle_pair_types
    assert GeometryDimensionType.CIRCLE_EDGE_CLEARANCE in circle_pair_types

    # Self-reference or wrong count/type rejected
    with pytest.raises(ValueError):
        GeometryDimensionDefinition(
            dimension_type=GeometryDimensionType.CIRCLE_EDGE_CLEARANCE,
            source_geometry_ids=("C1", "C1"),
        )
    with pytest.raises(ValueError):
        GeometryDimensionDefinition(
            dimension_type=GeometryDimensionType.LINE_LENGTH,
            source_geometry_ids=("L1", "L2"),
        )
    ok_bad, _ = validate_dimension_compatibility(GeometryDimensionType.CIRCLE_CENTER_DISTANCE, (p1, p2))
    assert ok_bad is False


# ---------------------------------------------------------------------------
# 2. GeometryManager Undo/Redo & Broken Reference Handling
# ---------------------------------------------------------------------------


def test_manager_dimension_crud_undo_redo_and_broken_reference() -> None:
    mgr = GeometryManager()
    c1 = mgr.add_geometry(CircleGeometry(geometry_id="C1", center=Point2D(0.0, 0.0), radius=5.0))
    c2 = mgr.add_geometry(CircleGeometry(geometry_id="C2", center=Point2D(20.0, 0.0), radius=3.0))

    defn = GeometryDimensionDefinition(
        definition_id="GDEF-CL1",
        dimension_type=GeometryDimensionType.CIRCLE_EDGE_CLEARANCE,
        source_geometry_ids=(c1.geometry_id, c2.geometry_id),
        label="Gap",
    )
    mgr.add_dimension_definition(defn)
    assert mgr.get_dimension_definition("GDEF-CL1").label == "Gap"
    assert len(mgr.get_dimensions_for_geometry("C1")) == 1

    # Update label & visibility -> Undo restores
    mgr.update_dimension_definition("GDEF-CL1", label="Renamed", visible=False)
    assert mgr.get_dimension_definition("GDEF-CL1").label == "Renamed"
    assert mgr.get_dimension_definition("GDEF-CL1").visible is False
    assert mgr.undo() is True
    assert mgr.get_dimension_definition("GDEF-CL1").label == "Gap"
    assert mgr.get_dimension_definition("GDEF-CL1").visible is True

    # Delete referenced geometry C2 -> definition preserved, reference validation fails
    mgr.delete_geometry("C2")
    assert mgr.get_dimension_definition("GDEF-CL1").definition_id == "GDEF-CL1"
    valid_map = mgr.validate_dimension_references("GDEF-CL1")
    assert valid_map["GDEF-CL1"][0] is False

    # Undo geometry deletion -> C2 & valid reference restored
    assert mgr.undo() is True
    assert mgr.validate_dimension_references("GDEF-CL1")["GDEF-CL1"][0] is True

    # Delete definition -> Undo restores same ID -> Redo removes -> Undo restores
    mgr.delete_dimension_definition("GDEF-CL1")
    assert mgr.get_all_dimension_definitions() == []
    assert mgr.undo() is True
    assert mgr.get_dimension_definition("GDEF-CL1").definition_id == "GDEF-CL1"
    assert mgr.redo() is True
    assert mgr.get_all_dimension_definitions() == []


# ---------------------------------------------------------------------------
# 3. Persistence, Atomic Rollback & Image Identity Guard
# ---------------------------------------------------------------------------


def test_dimension_definition_persistence_roundtrip_and_atomic_rollback(tmp_path: Path) -> None:
    db_file = tmp_path / "dim_persist.db"
    db = DatabaseSessionManager(db_file)
    img_a = _make_image("IMG-A", h="ha")
    img_b = _make_image("IMG-B", h="hb")
    ImageRecordRepository(db).upsert(img_a)
    ImageRecordRepository(db).upsert(img_b)

    repo = GeometryRepository(db)
    c1 = CircleGeometry(geometry_id="C1", center=Point2D(0.0, 0.0), radius=5.0)
    c2 = CircleGeometry(geometry_id="C2", center=Point2D(20.0, 0.0), radius=3.0)
    d_center = GeometryDimensionDefinition(
        definition_id="GDEF-CC",
        dimension_type=GeometryDimensionType.CIRCLE_CENTER_DISTANCE,
        source_geometry_ids=("C1", "C2"),
        label="Center Dist",
    )
    d_clear = GeometryDimensionDefinition(
        definition_id="GDEF-EC",
        dimension_type=GeometryDimensionType.CIRCLE_EDGE_CLEARANCE,
        source_geometry_ids=("C1", "C2"),
        label="Edge Clear",
        visible=False,
    )

    repo.replace_image_geometry_state("IMG-A", [c1, c2], [d_center, d_clear], image_metadata=img_a)
    db.close()

    # Reopen in fresh session -> verify definitions & isolation
    db2 = DatabaseSessionManager(db_file)
    repo2 = GeometryRepository(db2)
    loaded_a = repo2.load_for_image_verified(img_a)
    assert loaded_a.validation.is_valid is True
    assert [d.definition_id for d in loaded_a.dimension_definitions] == ["GDEF-CC", "GDEF-EC"]
    assert loaded_a.dimension_definitions[1].visible is False

    loaded_b = repo2.load_for_image_verified(img_b)
    assert loaded_b.dimension_definitions == []

    # Atomic rollback: duplicate definition_id in batch fails -> neither geometries nor definitions overwritten
    with pytest.raises(ValueError):
        repo2.replace_image_geometry_state(
            "IMG-A",
            [PointGeometry(geometry_id="P-ONLY", position=Point2D(1.0, 1.0))],
            [d_center, d_center],
            image_metadata=img_a,
        )
    after_fail = repo2.load_for_image_verified(img_a)
    assert len(after_fail.geometries) == 2
    assert [d.definition_id for d in after_fail.dimension_definitions] == ["GDEF-CC", "GDEF-EC"]

    # Identity mismatch refuses to load definitions & preserves DB
    img_a_bad = _make_image("IMG-A", width=320, height=240, h="ha")
    bad_load = repo2.load_for_image_verified(img_a_bad)
    assert bad_load.validation.is_valid is False
    assert bad_load.dimension_definitions == []
    assert len(repo2.list_dimension_definitions_by_image("IMG-A")) == 2
    db2.close()


# ---------------------------------------------------------------------------
# 4. Controller Lifecycle, Recalculation, Dirty State & Calibration
# ---------------------------------------------------------------------------


def test_controller_dimension_lifecycle_dirty_state_and_calibration(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseSessionManager(tmp_path / "ctrl_dims.db")
    cal_engine = CalibrationEngine()
    ctrl = GeometryController(db_manager=db, calibration_engine=cal_engine)
    img = _make_image("IMG-CTRL-DIM")
    ctrl.switch_active_image(img)

    c1 = ctrl.create_circle(Point2D(0.0, 0.0), 10.0, label="C1")
    c2 = ctrl.create_circle(Point2D(30.0, 0.0), 5.0, label="C2")
    ctrl.save_active_geometry()
    assert ctrl.has_unsaved_changes() is False

    # Create explicit center-distance AND edge-clearance definitions
    d_cc = ctrl.create_dimension_definition(
        GeometryDimensionType.CIRCLE_CENTER_DISTANCE,
        (c1.geometry_id, c2.geometry_id),
        label="Centers",
    )
    d_ec = ctrl.create_dimension_definition(
        GeometryDimensionType.CIRCLE_EDGE_CLEARANCE,
        (c1.geometry_id, c2.geometry_id),
        label="Clearance",
    )
    assert ctrl.has_unsaved_changes() is True

    res_map = {r.definition_id: r for r in ctrl.list_defined_dimension_results()}
    assert res_map[d_cc.definition_id].pixel_value == pytest.approx(30.0)
    assert res_map[d_ec.definition_id].pixel_value == pytest.approx(15.0)
    assert res_map[d_cc.definition_id].physical_value is None  # uncalibrated

    # Move C2 by (+10, 0) -> definitions recalculate with stable definition_ids
    ctrl.move_geometry(c2.geometry_id, 10.0, 0.0)
    res_moved = {r.definition_id: r for r in ctrl.list_defined_dimension_results()}
    assert res_moved[d_cc.definition_id].pixel_value == pytest.approx(40.0)
    assert res_moved[d_ec.definition_id].pixel_value == pytest.approx(25.0)

    # Apply calibration (2 um/px) -> physical values update, definition_ids preserved
    prof = CalibrationProfile(
        profile_id="CAL-DIM",
        profile_name="2um",
        reference_distance=20.0,
        pixel_distance=10.0,
        unit=MeasurementUnit.MICROMETER,
    )
    cal_engine.register_profile(prof, set_active=True, save=False)
    ctrl.on_calibration_changed()
    res_cal = {r.definition_id: r for r in ctrl.list_defined_dimension_results()}
    assert res_cal[d_cc.definition_id].physical_value == pytest.approx(80.0)
    assert res_cal[d_ec.definition_id].physical_value == pytest.approx(50.0)

    # Anisotropic calibration -> center distance works, edge clearance flags ANISOTROPIC_AMBIGUOUS
    aniso = CalibrationSnapshot(
        calibration_id="CSNAP-A",
        scale_x_um_per_pixel=2.0,
        scale_y_um_per_pixel=4.0,
        calibration_status=CalibrationStatus.VALID.value,
    )
    ctrl.on_calibration_changed(aniso, MeasurementUnit.MICROMETER)
    res_aniso = {r.definition_id: r for r in ctrl.list_defined_dimension_results()}
    assert res_aniso[d_cc.definition_id].physical_value == pytest.approx(80.0)
    assert res_aniso[d_ec.definition_id].status == DimensionStatus.ANISOTROPIC_AMBIGUOUS
    assert res_aniso[d_ec.definition_id].physical_value is None

    # Invalid calibration -> physical values unavailable
    cal_engine.invalidate_calibration("Zoom changed")
    ctrl.on_calibration_changed()
    res_inv = {r.definition_id: r for r in ctrl.list_defined_dimension_results()}
    assert res_inv[d_cc.definition_id].physical_value is None

    # Save -> clean -> edit label -> dirty -> undo -> clean
    assert ctrl.save_active_geometry() is True
    assert ctrl.has_unsaved_changes() is False
    ctrl.update_dimension_definition(d_cc.definition_id, label="Updated")
    assert ctrl.has_unsaved_changes() is True
    assert ctrl.undo() is True
    assert ctrl.has_unsaved_changes() is False

    # Delete C2 -> INVALID_REFERENCE -> undo -> VALID
    ctrl.delete_geometry(c2.geometry_id)
    res_broken = {r.definition_id: r for r in ctrl.list_defined_dimension_results()}
    assert res_broken[d_cc.definition_id].status == DimensionStatus.INVALID_REFERENCE
    assert res_broken[d_ec.definition_id].status == DimensionStatus.INVALID_REFERENCE
    assert ctrl.undo() is True
    res_restored = {r.definition_id: r for r in ctrl.list_defined_dimension_results()}
    assert res_restored[d_cc.definition_id].status == DimensionStatus.VALID
    db.close()
