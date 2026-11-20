"""Phase 6.10.5E.1 tests: Refinement Metadata & Provenance Integrity Audit."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication

from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.geometry_overlay import (
    CircleGeometry,
    GeometryAppearance,
    GeometryConstructionEngine,
    GeometryInputMode,
    GeometryLinePattern,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    ReferenceDimensionAssignment,
)
from core.imaging.image_metadata import ImageMetadata
from core.inspection.inspection_models import (
    CharacteristicEvaluation,
    EvaluationResult,
    MeasurementAttempt,
)
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_models import MeasurementRecord
from database.database import DatabaseSessionManager
from database.repositories import ImageRecordRepository, ProjectRepository
from features.geometry.geometry_controller import GeometryController


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_point_line_circle_rectangle_provenance_and_noop_refinement() -> None:
    engine = GeometryConstructionEngine()

    # 1. Point: no-op preserves provenance; movement invalidates previous position provenance
    pt = PointGeometry(
        geometry_id="P1",
        position=Point2D(10.0, 20.0),
        snap_provenance={"snapped": True, "source": "vertex"},
    )
    pt_noop = engine.refine_point(pt, x=10.0, y=20.0).geometry
    assert pt_noop.snap_provenance == {"snapped": True, "source": "vertex"}
    pt_moved = engine.refine_point(pt, x=15.0, y=25.0).geometry
    assert pt_moved.snap_provenance == {"refined_numerically": True}

    # 2. Line: start preserved, end invalidated when moved, end preserved on no-op
    line = LineGeometry(
        geometry_id="L1",
        start=Point2D(0.0, 0.0),
        end=Point2D(50.0, 0.0),
        snap_provenance={
            "start": {"snapped": True, "source": "endpoint"},
            "end": {"snapped": True, "source": "midpoint"},
        },
    )
    line_noop = engine.refine_line(line, length=50.0, angle_deg=0.0).geometry
    assert line_noop.snap_provenance["end"] == {"snapped": True, "source": "midpoint"}
    line_ref = engine.refine_line(line, length=80.0, angle_deg=0.0).geometry
    assert line_ref.snap_provenance["start"] == {"snapped": True, "source": "endpoint"}
    assert line_ref.snap_provenance["end"] == {"refined_numerically": True, "anchor": "start"}

    # 3. Circle: center preserved, edge/radius_point invalidated when radius changes
    circle = CircleGeometry(
        geometry_id="C1",
        center=Point2D(50.0, 50.0),
        radius=20.0,
        snap_provenance={
            "center": {"snapped": True, "source": "center"},
            "edge": {"snapped": True, "source": "edge"},
        },
    )
    c_noop = engine.refine_circle(circle, radius=20.0).geometry
    assert c_noop.snap_provenance["edge"] == {"snapped": True, "source": "edge"}
    c_ref = engine.refine_circle(circle, diameter=60.0).geometry
    assert c_ref.snap_provenance["center"] == {"snapped": True, "source": "center"}
    assert c_ref.snap_provenance["edge"] == {"refined_numerically": True, "anchor": "center"}
    assert c_ref.definition_spec is not None
    assert c_ref.definition_spec.parameters == {"diameter": 60.0}

    # 4. Rectangle: origin preserved, opposite_corner/width/height invalidated when resized
    rect = RectangleGeometry(
        geometry_id="R1",
        origin=Point2D(10.0, 10.0),
        width=30.0,
        height=20.0,
        snap_provenance={
            "snapped": True,
            "opposite_corner": {"snapped": True},
        },
    )
    r_ref = engine.refine_rectangle(rect, width=45.0, height=20.0).geometry
    assert r_ref.snap_provenance["snapped"] is True
    assert r_ref.snap_provenance["opposite_corner"] == {"refined_numerically": True, "anchor": "origin"}
    assert r_ref.definition_spec is not None
    assert r_ref.definition_spec.parameters == {"width": 45.0, "height": 20.0, "rotation_deg": 0.0}


def test_persistence_undo_redo_definition_spec_and_historical_integrity(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseSessionManager(tmp_path / "phase_6_10_5e_1.db")
    db.create_tables()
    proj = ProjectRepository(db).create_project("Phase 6.10.5E.1")
    img_path = tmp_path / "sample.png"
    img_path.write_bytes(b"img-bytes")
    meta = ImageMetadata(
        image_id="IMG-6-10-5E-1",
        filename="sample.png",
        file_path=img_path,
        width=1024,
        height=768,
        extra_attributes={"content_hash": "hash-5e1"},
    )
    ImageRecordRepository(db).upsert(meta, project_id=proj.project_id)

    cal = CalibrationSnapshot(
        calibration_id="CAL-5E1",
        version=4,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.VALID.value,
    )
    ctrl = GeometryController(db_manager=db)
    ctrl.switch_active_image(meta, save_pending=False)

    orig = LineGeometry(
        geometry_id="GEO-5E1-L",
        start=Point2D(10.0, 20.0),
        end=Point2D(60.0, 20.0),
        label="Trace",
        color="#FF5500",
        appearance=GeometryAppearance(line_width_px=2.5, line_pattern=GeometryLinePattern.DASHED, opacity=0.8),
        reference_dimension=ReferenceDimensionAssignment(assigned_value=25.0, unit=MeasurementUnit.MICROMETER),
        snap_provenance={
            "start": {"snapped": True, "source": "endpoint"},
            "end": {"snapped": True, "source": "endpoint"},
        },
    )
    ctrl.manager.add_geometry(orig)

    # Historical MeasurementRecord & Inspection records
    meas = MeasurementRecord(
        measurement_id="M-5E1",
        measurement_type=MeasurementToolType.DISTANCE,
        points=[Point2D(10.0, 20.0), Point2D(60.0, 20.0)],
        pixel_value=50.0,
        physical_value=25.0,
        unit=MeasurementUnit.MICROMETER,
        associated_image_id=meta.image_id,
        calibration_snapshot=cal,
    )
    attempt = MeasurementAttempt(
        inspection_session_id="S-1",
        characteristic_id="C-1",
        measurement_record_id=meas.measurement_id,
        attempt_number=1,
        actual_value=25.0,
        unit="µm",
    )
    eval_rec = CharacteristicEvaluation(
        inspection_session_id="S-1",
        characteristic_id="C-1",
        selected_attempt_id=attempt.id,
        nominal_value_snapshot=25.0,
        lower_tolerance_snapshot=-1.0,
        upper_tolerance_snapshot=1.0,
        lower_limit_snapshot=24.0,
        upper_limit_snapshot=26.0,
        actual_value_snapshot=25.0,
        deviation_snapshot=0.0,
        unit_snapshot="µm",
        result=EvaluationResult.PASS,
    )

    # Refine in physical units
    refined = ctrl.refine_geometry(
        orig.geometry_id,
        length=40.0,
        angle_deg=0.0,
        unit=MeasurementUnit.MICROMETER,
        calibration=cal,
        input_mode=GeometryInputMode.HYBRID,
    )
    assert isinstance(refined, LineGeometry)
    assert refined.end == Point2D(90.0, 20.0)
    assert refined.definition_spec is not None
    assert refined.definition_spec.parameters == {"length": 40.0, "angle_deg": 0.0}
    assert refined.definition_spec.calibration_id == "CAL-5E1"
    assert refined.definition_spec.calibration_version == 4
    assert refined.snap_provenance["start"] == {"snapped": True, "source": "endpoint"}
    assert refined.snap_provenance["end"] == {"refined_numerically": True, "anchor": "start"}

    # Undo/Redo restores exact metadata & provenance
    assert ctrl.undo() is True
    undone = ctrl.get_geometry(orig.geometry_id)
    assert undone.snap_provenance["end"] == {"snapped": True, "source": "endpoint"}
    assert ctrl.redo() is True

    # Save & Reload from SQLite
    assert ctrl.save_active_geometry() is True
    ctrl_reloaded = GeometryController(db_manager=db)
    ctrl_reloaded.switch_active_image(meta, save_pending=False)
    reloaded = ctrl_reloaded.get_geometry(orig.geometry_id)
    assert isinstance(reloaded, LineGeometry)
    assert reloaded.end == Point2D(90.0, 20.0)
    assert reloaded.appearance == orig.appearance
    assert reloaded.reference_dimension is not None
    assert reloaded.reference_dimension.assigned_value == 25.0
    assert reloaded.definition_spec is not None
    assert reloaded.definition_spec.parameters == {"length": 40.0, "angle_deg": 0.0}
    assert reloaded.snap_provenance["start"] == {"snapped": True, "source": "endpoint"}
    assert reloaded.snap_provenance["end"] == {"refined_numerically": True, "anchor": "start"}

    # Historical Measurement & Inspection records remain untouched
    assert meas.pixel_value == 50.0
    assert meas.calibration_snapshot == cal
    assert attempt.actual_value == 25.0
    assert eval_rec.result == EvaluationResult.PASS
    db.close()
