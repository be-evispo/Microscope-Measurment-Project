"""Phase 6.10.5B tests: Geometry Appearance Update Pipeline."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.geometry_overlay import (
    CircleGeometry,
    GeometryAppearance,
    GeometryDefinitionSpec,
    GeometryInputMode,
    GeometryLinePattern,
    GeometryLockedError,
    GeometryManager,
    LineGeometry,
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
from database.geometry_repository import GeometryRepository, deserialize_geometry_object
from database.repositories import ImageRecordRepository, ProjectRepository
from features.geometry.geometry_controller import GeometryController


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_db_and_image(tmp_path: Path) -> tuple[DatabaseSessionManager, ImageMetadata, str]:
    db = DatabaseSessionManager(tmp_path / "phase_6_10_5b.db")
    db.create_tables()
    proj = ProjectRepository(db).create_project("Phase 6.10.5B")
    img_path = tmp_path / "sample.png"
    img_path.write_bytes(b"img-6-10-5b")
    meta = ImageMetadata(
        image_id="IMG-6-10-5B",
        filename="sample.png",
        file_path=img_path,
        width=1920,
        height=1080,
        extra_attributes={"content_hash": "hash-6-10-5b"},
    )
    ImageRecordRepository(db).upsert(meta, project_id=proj.project_id)
    return db, meta, proj.project_id


# ---------------------------------------------------------------------------
# A. GeometryManager Appearance Update, Partial, Invalid, Locked, Undo/Redo, No-Op
# ---------------------------------------------------------------------------


def test_manager_full_and_partial_appearance_update_preserves_other_fields() -> None:
    mgr = GeometryManager()
    spec = GeometryDefinitionSpec(
        input_mode=GeometryInputMode.NUMERIC,
        unit=MeasurementUnit.MICROMETER,
        parameters={"length": 50.0, "angle_deg": 0.0},
    )
    ref = ReferenceDimensionAssignment(assigned_value=50.0, unit=MeasurementUnit.MICROMETER)
    line = LineGeometry(
        geometry_id="GEO-L1",
        start=Point2D(10.0, 20.0),
        end=Point2D(60.0, 20.0),
        label="Trace",
        color="#38BDF8",
        snap_provenance={"start": {"snapped": True}},
        definition_spec=spec,
        reference_dimension=ref,
    )
    mgr.add_geometry(line)

    # Full appearance update
    app1 = GeometryAppearance(line_width_px=3.0, line_pattern=GeometryLinePattern.DASHED, opacity=0.75)
    updated1 = mgr.update_properties("GEO-L1", appearance=app1)
    assert updated1.appearance == app1
    assert updated1.start == Point2D(10.0, 20.0)
    assert updated1.end == Point2D(60.0, 20.0)
    assert updated1.definition_spec == spec
    assert updated1.reference_dimension == ref
    assert updated1.snap_provenance == {"start": {"snapped": True}}

    # Partial update: only opacity changes; width & pattern preserved
    updated2 = mgr.update_properties("GEO-L1", opacity=0.4)
    assert updated2.appearance == GeometryAppearance(
        line_width_px=3.0,
        line_pattern=GeometryLinePattern.DASHED,
        opacity=0.4,
    )

    # Partial update: only line_pattern changes
    updated3 = mgr.update_properties("GEO-L1", line_pattern=GeometryLinePattern.DOTTED)
    assert updated3.appearance == GeometryAppearance(
        line_width_px=3.0,
        line_pattern=GeometryLinePattern.DOTTED,
        opacity=0.4,
    )


@pytest.mark.parametrize(
    "bad_kwargs",
    [
        {"line_width_px": 0.2},
        {"line_width_px": 6.0},
        {"line_width_px": math.nan},
        {"opacity": -0.1},
        {"opacity": 1.2},
        {"line_pattern": "invalid"},
        {"appearance": "not-an-appearance"},
    ],
)
def test_manager_rejects_invalid_appearance_without_undo_or_mutation(
    bad_kwargs: dict[str, object],
) -> None:
    mgr = GeometryManager()
    mgr.add_geometry(CircleGeometry(geometry_id="C1", center=Point2D(10.0, 10.0), radius=5.0))
    assert mgr.can_undo is True
    mgr.undo()
    mgr.redo()  # reset stack to 1 add operation

    with pytest.raises(ValueError):
        mgr.update_properties("C1", **bad_kwargs)  # type: ignore[arg-type]

    assert mgr.get_geometry("C1").appearance == GeometryAppearance()
    # Undo stack must only contain the initial add_geometry snapshot (1 undo -> empty)
    assert mgr.undo() is True
    assert mgr.list_geometries() == []


def test_manager_locked_rejection_noop_and_undo_redo() -> None:
    mgr = GeometryManager()
    mgr.add_geometry(CircleGeometry(geometry_id="C1", center=Point2D(10.0, 10.0), radius=5.0))
    mgr.set_locked("C1", True)

    with pytest.raises(GeometryLockedError):
        mgr.update_properties("C1", opacity=0.5)

    mgr.set_locked("C1", False)
    new_app = GeometryAppearance(line_width_px=4.0, line_pattern=GeometryLinePattern.DOTTED, opacity=0.6)
    mgr.update_properties("C1", appearance=new_app)
    assert mgr.get_geometry("C1").appearance == new_app

    # Repeated identical update is a no-op (no new undo step)
    mgr.update_properties("C1", appearance=new_app)

    # 1 Undo restores default appearance
    assert mgr.undo() is True
    assert mgr.get_geometry("C1").appearance == GeometryAppearance()

    # 1 Redo restores updated appearance
    assert mgr.redo() is True
    assert mgr.get_geometry("C1").appearance == new_app


# ---------------------------------------------------------------------------
# B. GeometryController Signals, Dirty State, Persistence & Legacy Compatibility
# ---------------------------------------------------------------------------


def test_controller_appearance_signals_dirty_state_persistence_and_legacy(tmp_path: Path) -> None:
    _ensure_qapp()
    db, meta, _proj_id = _make_db_and_image(tmp_path)
    ctrl = GeometryController(db_manager=db)
    ctrl.switch_active_image(meta, save_pending=False)

    c1 = ctrl.create_circle(Point2D(50.0, 50.0), 20.0, label="Pad")
    assert ctrl.save_active_geometry() is True
    assert ctrl.has_unsaved_changes() is False

    changes_emitted = 0

    def _on_changed() -> None:
        nonlocal changes_emitted
        changes_emitted += 1

    ctrl.geometries_changed.connect(_on_changed)

    # No-op update must NOT emit signals or mark dirty
    ctrl.update_properties(c1.geometry_id, appearance=GeometryAppearance())
    assert changes_emitted == 0
    assert ctrl.has_unsaved_changes() is False

    # Actual appearance update emits exactly once and marks dirty
    custom_app = GeometryAppearance(line_width_px=2.5, line_pattern=GeometryLinePattern.DASHED, opacity=0.7)
    ctrl.update_properties(c1.geometry_id, appearance=custom_app)
    assert changes_emitted == 1
    assert ctrl.has_unsaved_changes() is True

    # Undo restores saved state -> dirty becomes False
    assert ctrl.undo() is True
    assert ctrl.get_geometry(c1.geometry_id).appearance == GeometryAppearance()
    assert ctrl.has_unsaved_changes() is False

    # Redo + Save -> persists across fresh controller ("restart")
    assert ctrl.redo() is True
    assert ctrl.save_active_geometry() is True
    assert ctrl.has_unsaved_changes() is False

    ctrl_restarted = GeometryController(db_manager=db)
    ctrl_restarted.switch_active_image(meta, save_pending=False)
    reloaded = ctrl_restarted.get_geometry(c1.geometry_id)
    assert reloaded.appearance == custom_app

    # Legacy record without appearance metadata deserializes with defaults and can be updated
    legacy = deserialize_geometry_object(
        geometry_id="GEO-LEGACY-1",
        geometry_type="circle",
        geometry_data={"center": {"x": 10.0, "y": 10.0}, "radius": 5.0},
    )
    assert legacy.appearance == GeometryAppearance()
    GeometryRepository(db).save_geometry(meta.image_id, legacy, image_metadata=meta)
    ctrl_restarted.switch_active_image(
        ImageMetadata(image_id="OTHER", filename="o.png", width=100, height=100),
        save_pending=False,
    )
    ctrl_restarted.switch_active_image(meta, save_pending=False)
    ctrl_restarted.update_properties("GEO-LEGACY-1", opacity=0.35)
    assert ctrl_restarted.get_geometry("GEO-LEGACY-1").appearance.opacity == 0.35
    db.close()


# ---------------------------------------------------------------------------
# C. Measurement Provenance & Inspection History Integrity
# ---------------------------------------------------------------------------


def test_appearance_updates_do_not_mutate_measurement_or_inspection_history(tmp_path: Path) -> None:
    _ensure_qapp()
    db, meta, _proj_id = _make_db_and_image(tmp_path)
    ctrl = GeometryController(db_manager=db)
    ctrl.switch_active_image(meta, save_pending=False)

    line = ctrl.create_line(Point2D(0.0, 0.0), Point2D(100.0, 0.0), label="RefLine")
    cal_snap = CalibrationSnapshot(
        calibration_id="CAL-HIST",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.VALID.value,
    )
    meas = MeasurementRecord(
        measurement_id="M-HIST-APP",
        measurement_type=MeasurementToolType.DISTANCE,
        points=[Point2D(0.0, 0.0), Point2D(100.0, 0.0)],
        pixel_value=100.0,
        physical_value=50.0,
        unit=MeasurementUnit.MICROMETER,
        associated_image_id=meta.image_id,
        calibration_snapshot=cal_snap,
    )
    attempt = MeasurementAttempt(
        inspection_session_id="INSP-1",
        characteristic_id="CHAR-1",
        measurement_record_id=meas.measurement_id,
        attempt_number=1,
        actual_value=50.0,
        unit="µm",
    )
    evaluation = CharacteristicEvaluation(
        inspection_session_id="INSP-1",
        characteristic_id="CHAR-1",
        selected_attempt_id=attempt.id,
        nominal_value_snapshot=50.0,
        lower_tolerance_snapshot=-1.0,
        upper_tolerance_snapshot=1.0,
        lower_limit_snapshot=49.0,
        upper_limit_snapshot=51.0,
        actual_value_snapshot=50.0,
        deviation_snapshot=0.0,
        unit_snapshot="µm",
        result=EvaluationResult.PASS,
    )

    ctrl.update_properties(
        line.geometry_id,
        appearance=GeometryAppearance(line_width_px=4.5, line_pattern=GeometryLinePattern.DOTTED, opacity=0.25),
    )

    assert meas.points == [Point2D(0.0, 0.0), Point2D(100.0, 0.0)]
    assert meas.pixel_value == 100.0
    assert meas.physical_value == 50.0
    assert meas.calibration_snapshot == cal_snap
    assert attempt.actual_value == 50.0
    assert evaluation.result == EvaluationResult.PASS
    db.close()
