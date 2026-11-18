"""Comprehensive tests for Phase 6.5.5 — Measurement Provenance Integrity."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_profile import CalibrationProfile
from core.drafting_assistance import (
    AcquiredGeometryReference,
    GeometryReferenceError,
    MeasurementPointAcquisitionMethod,
    MeasurementPointProvenance,
    OrthoSettings,
    SnapCandidate,
    SnapMode,
    SnapSettings,
    TrackingSettings,
    WinningConstraint,
    acquire_geometry_reference,
    deserialize_measurement_geometry_references,
    serialize_measurement_geometry_references,
)
from core.geometry_overlay import CircleGeometry, GeometryType
from core.imaging.image_metadata import ImageMetadata
from core.inspection.inspection_engine import InspectionEngine
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_engine import MeasurementEngine
from core.measurement.measurement_models import MeasurementRecord
from database.database import DatabaseSessionManager
from database.inspection_repository import InspectionRepository
from database.models import MeasurementRecordModel
from database.repositories import MeasurementRepository, ProjectRepository
from exports.excel_exporter import ExcelExporter, ReportMetadata
from exports.pdf_exporter import PdfExporter
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_circle_ref(gid: str, cx: float, cy: float, r: float, image_id: str) -> AcquiredGeometryReference:
    circ = CircleGeometry(geometry_id=gid, center=Point2D(cx, cy), radius=r, label=f"Label-{gid}")
    cand = SnapCandidate(
        position=Point2D(cx, cy),
        snap_mode=SnapMode.CENTER,
        geometry_id=gid,
        distance_px=1.0,
        source_geometry_type=GeometryType.CIRCLE,
    )
    return acquire_geometry_reference(cand, [circ], active_image_id=image_id)


def _sample_provenance_by_method(image_id: str = "IMG-655") -> dict[MeasurementPointAcquisitionMethod, MeasurementPointProvenance]:
    ref = _make_circle_ref("CIR-A", 120.25, 200.5, 30.0, image_id)
    return {
        MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE: MeasurementPointProvenance.from_geometry_reference(
            point_index=0,
            raw_cursor_point=Point2D(121.0, 201.0),
            reference=ref,
        ),
        MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT: MeasurementPointProvenance.from_tracking_constraint(
            point_index=1,
            raw_cursor_point=Point2D(301.2, 201.4),
            acquired_point=Point2D(300.75, 200.5),
            winning_constraint=WinningConstraint.OST_INTERSECTION.value,
            tracking_reference_ids=("TRK-1", "TRK-2"),
            reference_geometry_ids=("CIR-A", "CIR-B"),
            source_image_id=image_id,
            metadata={"axis": "intersection"},
        ),
        MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT: MeasurementPointProvenance.from_ortho_constraint(
            point_index=1,
            raw_cursor_point=Point2D(350.0, 208.0),
            acquired_point=Point2D(350.0, 200.5),
            source_image_id=image_id,
            metadata={"axis": "horizontal", "reference_point": {"x": 120.25, "y": 200.5}},
        ),
        MeasurementPointAcquisitionMethod.EDGE_SNAP: MeasurementPointProvenance.from_edge_snap(
            point_index=1,
            raw_cursor_point=Point2D(402.0, 200.5),
            acquired_point=Point2D(400.125, 200.5),
            source_image_id=image_id,
            metadata={"confidence": 0.94},
        ),
        MeasurementPointAcquisitionMethod.RAW: MeasurementPointProvenance.from_raw(
            point_index=0,
            raw_cursor_point=Point2D(50.5, 60.25),
            acquired_point=Point2D(50.5, 60.25),
            source_image_id=image_id,
        ),
    }


# ----------------------------------------------------------------------
# 1. All Five Acquisition Methods & All 10 Mixed Two-Point Combinations
# ----------------------------------------------------------------------


def test_all_five_acquisition_methods_and_ten_mixed_combinations_roundtrip() -> None:
    """Validate all 5 acquisition methods and all 10 two-point combinations retain independent provenance."""
    samples = _sample_provenance_by_method("IMG-655-MIX")

    # Verify each individual method's fields & serialization
    for method, prov in samples.items():
        payload = json.dumps(prov.to_dict())
        restored = MeasurementPointProvenance.from_dict(json.loads(payload))
        assert restored.acquisition_method == method
        assert restored.raw_cursor_point == prov.raw_cursor_point
        assert restored.acquired_point == prov.acquired_point
        assert restored.source_image_id == "IMG-655-MIX"
        assert restored.winning_constraint == prov.winning_constraint
        assert restored.acquired_at == prov.acquired_at

        if method == MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE:
            assert restored.source_geometry_id == "CIR-A"
            assert restored.snap_mode == SnapMode.CENTER
            assert restored.tracking_reference_ids == ()
        elif method == MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT:
            assert restored.source_geometry_id is None
            assert restored.geometry_reference is None
            assert restored.tracking_reference_ids == ("TRK-1", "TRK-2")
            assert restored.reference_geometry_ids == ("CIR-A", "CIR-B")
        else:
            assert restored.source_geometry_id is None
            assert restored.geometry_reference is None
            assert restored.tracking_reference_ids == ()

    # All 10 two-point combinations
    pairs = [
        (MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE, MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE),
        (MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE, MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT),
        (MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE, MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT),
        (MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE, MeasurementPointAcquisitionMethod.EDGE_SNAP),
        (MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE, MeasurementPointAcquisitionMethod.RAW),
        (MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT, MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT),
        (MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT, MeasurementPointAcquisitionMethod.EDGE_SNAP),
        (MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT, MeasurementPointAcquisitionMethod.RAW),
        (MeasurementPointAcquisitionMethod.EDGE_SNAP, MeasurementPointAcquisitionMethod.RAW),
        (MeasurementPointAcquisitionMethod.RAW, MeasurementPointAcquisitionMethod.RAW),
    ]
    for m0, m1 in pairs:
        p0 = MeasurementPointProvenance.from_dict({**samples[m0].to_dict(), "point_index": 0})
        p1 = MeasurementPointProvenance.from_dict({**samples[m1].to_dict(), "point_index": 1})
        serialized = serialize_measurement_geometry_references([p0, p1])
        restored_pair = deserialize_measurement_geometry_references(
            json.loads(json.dumps(serialized))
        )
        assert len(restored_pair) == 2
        assert restored_pair[0].point_index == 0
        assert restored_pair[0].acquisition_method == m0
        assert restored_pair[1].point_index == 1
        assert restored_pair[1].acquisition_method == m1


# ----------------------------------------------------------------------
# 2. Calibration, Recalculation, Undo/Redo, Deep Copy & SQLite Restart
# ----------------------------------------------------------------------


def test_calibration_recalculation_undo_redo_and_restart_persistence(tmp_path: Path) -> None:
    """Verify provenance survives calibration sync, invalidation, unit change, _recompute_in_place, undo/redo, and DB restart."""
    db_path = tmp_path / "restart_test.db"
    db1 = DatabaseSessionManager(db_path=db_path)

    samples = _sample_provenance_by_method("IMG-655-CAL")
    p0 = samples[MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE]
    p1 = samples[MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT]
    geom_refs_payload = serialize_measurement_geometry_references([p0, p1])

    prof1 = CalibrationProfile(
        profile_id="CAL-10X",
        profile_name="10x",
        reference_distance=100.0,
        pixel_distance=200.0,  # 0.5 um/px
        unit=MeasurementUnit.MICROMETER,
    )
    prof2 = CalibrationProfile(
        profile_id="CAL-20X",
        profile_name="20x",
        reference_distance=100.0,
        pixel_distance=400.0,  # 0.25 um/px
        unit=MeasurementUnit.MICROMETER,
    )

    engine = MeasurementEngine()
    rec = engine.create_and_add(
        MeasurementToolType.DISTANCE,
        [p0.acquired_point, p1.acquired_point],
        calibration_profile=prof1,
        associated_image_id="IMG-655-CAL",
    )
    rec.parameters["geometry_references"] = copy.deepcopy(geom_refs_payload)

    # 1) Deep copy preserves provenance
    rec_copy = copy.deepcopy(rec)
    assert rec_copy.parameters["geometry_references"] == geom_refs_payload

    # 2) Calibration replacement, invalidation (None), restoration, unit change, and _recompute_in_place
    engine.sync_calibration_preserving_snapshots(prof2, target_unit=MeasurementUnit.MILLIMETER)
    assert rec.parameters["geometry_references"] == geom_refs_payload
    assert rec.physical_value == pytest.approx(p0.acquired_point.distance_to(p1.acquired_point) * 0.5 / 1000.0)

    engine.sync_calibration_preserving_snapshots(None)
    assert rec.parameters["geometry_references"] == geom_refs_payload

    engine._recompute_in_place(rec, list(rec.points), calibration_profile=prof1)  # noqa: SLF001
    assert rec.parameters["geometry_references"] == geom_refs_payload

    engine.recalibrate_all(prof2, target_unit=MeasurementUnit.MICROMETER)
    assert rec.parameters["geometry_references"] == geom_refs_payload

    # 3) Undo / Redo preserves provenance
    engine.remove_measurement(rec.measurement_id)
    assert len(engine.records) == 0
    assert engine.undo() is True
    assert len(engine.records) == 1
    assert engine.records[0].parameters["geometry_references"] == geom_refs_payload
    assert engine.redo() is True
    assert len(engine.records) == 0
    assert engine.undo() is True

    # 4) Persist to SQLite and reopen on a fresh DatabaseSessionManager (simulated restart)
    proj_repo1 = ProjectRepository(db1)
    proj = proj_repo1.create_project("Phase 6.5.5 Restart")
    img_meta = ImageMetadata(image_id="IMG-655-CAL", filename="cal.png", width=600, height=400)
    proj_repo1.save_workspace_to_project(
        proj.project_id,
        image_metadata=img_meta,
        measurements=list(engine.records),
        active_calibration_profile_id=prof1.profile_id,
    )
    db1.close()

    db2 = DatabaseSessionManager(db_path=db_path)
    proj_repo2 = ProjectRepository(db2)
    snapshot = proj_repo2.load_project_snapshot(proj.project_id)
    assert len(snapshot.measurements) == 1
    loaded_rec = snapshot.measurements[0]
    assert loaded_rec.parameters["geometry_references"] == geom_refs_payload
    loaded_prov = deserialize_measurement_geometry_references(loaded_rec.parameters["geometry_references"])
    assert loaded_prov[0].source_geometry_id == "CIR-A"
    assert loaded_prov[1].tracking_reference_ids == ("TRK-1", "TRK-2")
    db2.close()


# ----------------------------------------------------------------------
# 3. Legacy & Malformed Payloads
# ----------------------------------------------------------------------


def test_legacy_records_and_malformed_provenance_payloads(tmp_path: Path) -> None:
    """Legacy rows without geometry_references hydrate cleanly; malformed payloads fail safely."""
    db = DatabaseSessionManager(db_path=tmp_path / "legacy.db")
    proj_repo = ProjectRepository(db)
    meas_repo = MeasurementRepository(db)
    proj = proj_repo.create_project("Legacy Project")

    # Legacy MeasurementRecord without geometry_references
    legacy_rec = MeasurementRecord(
        measurement_type=MeasurementToolType.DISTANCE,
        points=[Point2D(10.0, 20.0), Point2D(110.0, 20.0)],
        pixel_value=100.0,
        label="LEG-01",
    )
    meas_repo.save_for_project(proj.project_id, [legacy_rec])
    loaded_legacy = meas_repo.list_by_project(proj.project_id)
    assert len(loaded_legacy) == 1
    assert "geometry_references" not in loaded_legacy[0].parameters

    # Malformed geometry_references payload in DB still hydrates MeasurementRecord,
    # and deserialize_measurement_geometry_references raises GeometryReferenceError safely
    with db.session_scope() as session:
        row = session.get(MeasurementRecordModel, legacy_rec.measurement_id)
        assert row is not None
        row.parameters_json = json.dumps({"geometry_references": {"points": [{"bad": "data"}]}})

    loaded_bad = meas_repo.list_by_project(proj.project_id)
    assert len(loaded_bad) == 1
    with pytest.raises(GeometryReferenceError):
        deserialize_measurement_geometry_references(loaded_bad[0].parameters["geometry_references"])

    for bad_payload in (None, "not-a-dict", {}, {"points": "not-a-list"}):
        with pytest.raises(GeometryReferenceError):
            deserialize_measurement_geometry_references(bad_payload)  # type: ignore[arg-type]
    db.close()


# ----------------------------------------------------------------------
# 4. Export Behavior & QC Inspection Integration
# ----------------------------------------------------------------------


def test_exports_and_qc_inspection_integration_preserve_provenance(tmp_path: Path) -> None:
    """Verify Excel/PDF exports work cleanly and QC InspectionEngine/Repository preserve geometry_references."""
    samples = _sample_provenance_by_method("IMG-655-QC")
    p0 = samples[MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE]
    p1 = samples[MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT]
    geom_refs_payload = serialize_measurement_geometry_references([p0, p1])

    prof = CalibrationProfile(
        profile_id="CAL-QC",
        profile_name="QC 10x",
        reference_distance=100.0,
        pixel_distance=229.75,
        unit=MeasurementUnit.MILLIMETER,
    )
    engine = MeasurementEngine()
    rec = engine.create_and_add(
        MeasurementToolType.DISTANCE,
        [p0.acquired_point, p1.acquired_point],
        calibration_profile=prof,
        associated_image_id="IMG-655-QC",
    )
    rec.parameters["geometry_references"] = copy.deepcopy(geom_refs_payload)

    # 1) Excel and PDF exports succeed cleanly without mutating record provenance
    xlsx_path = ExcelExporter.export_workbook(
        tmp_path / "report.xlsx",
        [rec],
        calibration_profile=prof,
        report_metadata=ReportMetadata(project_name="Phase 6.5.5 QC"),
    )
    assert xlsx_path.exists()
    pdf_path = PdfExporter.export_report(
        tmp_path / "report.pdf",
        [rec],
        image_bgr=np.zeros((200, 200, 3), dtype=np.uint8),
        calibration_profile=prof,
        report_metadata=ReportMetadata(project_name="Phase 6.5.5 QC"),
    )
    assert pdf_path.exists()
    assert rec.parameters["geometry_references"] == geom_refs_payload

    # 2) QC InspectionEngine & InspectionRepository preserve geometry_references on MeasurementAttempt.provenance
    qc_engine = InspectionEngine()
    _p, ver = qc_engine.create_profile(
        "QC-655",
        "Bore Pitch Spec",
        characteristics=[
            {
                "characteristic_code": "PITCH",
                "characteristic_name": "Center Pitch",
                "measurement_type": MeasurementToolType.DISTANCE,
                "nominal_value": 100.0,
                "lower_tolerance": -5.0,
                "upper_tolerance": 5.0,
                "unit": MeasurementUnit.MILLIMETER,
            }
        ],
    )
    db = DatabaseSessionManager(db_path=tmp_path / "qc_655.db")
    qc_repo = InspectionRepository(db)
    qc_repo.save_profile_and_version(_p, ver)

    batch, samples_list, sessions = qc_engine.create_batch("B-655", ver.id, sample_count=1)
    qc_repo.save_batch_bundle(
        batch,
        samples_list,
        sessions,
        {s.id: qc_engine.list_evaluations(s.id) for s in sessions},
    )

    att, ev = qc_engine.associate_measurement_attempt(
        sessions[0].id,
        ver.characteristics[0].id,
        rec,
    )
    assert att.provenance["geometry_references"] == geom_refs_payload
    qc_repo.save_attempt_and_evaluation(att, ev, qc_engine.list_attempts(sessions[0].id, ver.characteristics[0].id))

    qc_reloaded = InspectionEngine()
    qc_repo.load_into_engine(qc_reloaded)
    reloaded_atts = qc_reloaded.list_attempts(sessions[0].id, ver.characteristics[0].id)
    assert len(reloaded_atts) == 1
    assert reloaded_atts[0].provenance["geometry_references"] == geom_refs_payload
    db.close()
