"""Comprehensive tests for the QC Tolerance & Inspection System (v1.2.0)."""

from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook
import pytest
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_profile import CalibrationProfile
from core.inspection import (
    AttemptSelectionStatus,
    EvaluationResult,
    InspectionEngine,
    InspectionSessionStatus,
    OverallInspectionResult,
    ToleranceEvaluator,
    convert_inspection_unit,
)
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_engine import MeasurementEngine
from database.database import DatabaseSessionManager
from database.inspection_repository import InspectionRepository
from exports.inspection_excel_exporter import InspectionExcelExporter
from exports.inspection_pdf_exporter import InspectionPdfExporter
from ui.main_window import MainWindow


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


# ======================================================================
# 15.1 Tolerance Evaluator Tests
# ======================================================================


def test_tolerance_evaluator_boundaries_asymmetric_units_and_precision() -> None:
    """Verify nominal, positive/negative deviations, exact boundaries, asymmetric tolerances, and units."""
    # Nominal
    r_nom = ToleranceEvaluator.evaluate(50.0, 50.0, -0.10, 0.10, "mm")
    assert r_nom.result == EvaluationResult.PASS
    assert r_nom.deviation == pytest.approx(0.0)

    # Positive & negative deviations within limits
    r_pos = ToleranceEvaluator.evaluate(50.04, 50.0, -0.10, 0.10, "mm")
    assert r_pos.result == EvaluationResult.PASS
    assert r_pos.deviation == pytest.approx(0.04)

    r_neg = ToleranceEvaluator.evaluate(49.95, 50.0, -0.10, 0.10, "mm")
    assert r_neg.result == EvaluationResult.PASS
    assert r_neg.deviation == pytest.approx(-0.05)

    # Exact lower & upper boundaries (IEEE-754 floating-point representation test: 50.0 - 0.1 = 49.9)
    r_low = ToleranceEvaluator.evaluate(49.9, 50.0, -0.10, 0.10, "mm")
    assert r_low.result == EvaluationResult.PASS
    r_high = ToleranceEvaluator.evaluate(50.1, 50.0, -0.10, 0.10, "mm")
    assert r_high.result == EvaluationResult.PASS

    # Outside lower & upper boundaries
    r_out_low = ToleranceEvaluator.evaluate(49.8999, 50.0, -0.10, 0.10, "mm")
    assert r_out_low.result == EvaluationResult.FAIL
    r_out_high = ToleranceEvaluator.evaluate(50.1001, 50.0, -0.10, 0.10, "mm")
    assert r_out_high.result == EvaluationResult.FAIL

    # Asymmetric tolerance (both tolerances positive: +0.02 to +0.08)
    r_asym_pass = ToleranceEvaluator.evaluate(10.05, 10.0, 0.02, 0.08, "mm")
    assert r_asym_pass.result == EvaluationResult.PASS
    r_asym_fail = ToleranceEvaluator.evaluate(10.00, 10.0, 0.02, 0.08, "mm")
    assert r_asym_fail.result == EvaluationResult.FAIL

    # Cross-unit evaluation: actual in µm (50050 µm = 50.05 mm) against mm spec
    r_cross = ToleranceEvaluator.evaluate(50050.0, 50.0, -0.10, 0.10, "mm", actual_unit="µm")
    assert r_cross.result == EvaluationResult.PASS
    assert r_cross.actual_value == pytest.approx(50.05)
    assert r_cross.deviation == pytest.approx(0.05)

    # Inch to mm conversion
    assert convert_inspection_unit(1.0, "in", "mm") == pytest.approx(25.4)


def test_tolerance_evaluator_rejects_nan_inf_and_invalid_ranges() -> None:
    """Verify NaN, Inf, unsupported units, and inverted limits raise ValueError."""
    with pytest.raises(ValueError):
        ToleranceEvaluator.evaluate(float("nan"), 10.0, -0.1, 0.1, "mm")
    with pytest.raises(ValueError):
        ToleranceEvaluator.evaluate(float("inf"), 10.0, -0.1, 0.1, "mm")
    with pytest.raises(ValueError):
        ToleranceEvaluator.evaluate(10.0, 10.0, 0.2, -0.2, "mm")
    with pytest.raises(ValueError):
        ToleranceEvaluator.evaluate(10.0, 10.0, -0.1, 0.1, "px")


# ======================================================================
# 15.2 & 15.3 Inspection Models, Versioning, & Workflow Tests
# ======================================================================


def test_profile_versioning_and_historical_specification_preservation() -> None:
    """Editing a profile creates a new immutable revision without altering prior versions."""
    engine = InspectionEngine()
    prof, v1 = engine.create_profile(
        "BRACKET-01",
        "Mounting Bracket",
        characteristics=[
            {
                "characteristic_code": "L1",
                "characteristic_name": "Overall Length",
                "measurement_type": MeasurementToolType.DISTANCE,
                "nominal_value": 50.0,
                "lower_tolerance": -0.10,
                "upper_tolerance": 0.10,
                "unit": MeasurementUnit.MILLIMETER,
                "required": True,
            },
        ],
    )
    batch1, _, _ = engine.create_batch("B-001", v1.id, sample_count=1)

    # Create revision v2 with tightened tolerance
    v2 = engine.create_profile_revision(
        prof.id,
        revision_description="Tightened L1 tolerance",
        characteristics=[
            {
                "characteristic_code": "L1",
                "characteristic_name": "Overall Length",
                "measurement_type": MeasurementToolType.DISTANCE,
                "nominal_value": 50.0,
                "lower_tolerance": -0.02,
                "upper_tolerance": 0.02,
                "unit": MeasurementUnit.MILLIMETER,
                "required": True,
            },
        ],
    )
    assert v2.version_number == 2
    assert prof.active_version_id == v2.id
    # v1 pinned by batch1 remains untouched!
    assert engine.get_version(batch1.profile_version_id).characteristics[0].upper_tolerance == pytest.approx(0.10)
    assert v2.characteristics[0].upper_tolerance == pytest.approx(0.02)


def test_inspection_workflow_attempts_optional_invalid_and_batch_summary() -> None:
    """Verify multiple attempts, explicit selection, optional chars, invalid blocking, batch summary, and immutability."""
    engine = InspectionEngine()
    _, ver = engine.create_profile(
        "PLATE-A",
        "Sensor Plate",
        characteristics=[
            {
                "characteristic_code": "D1",
                "characteristic_name": "Bore Diameter",
                "measurement_type": MeasurementToolType.DISTANCE,
                "nominal_value": 5.00,
                "lower_tolerance": -0.05,
                "upper_tolerance": 0.05,
                "unit": MeasurementUnit.MILLIMETER,
                "required": True,
            },
            {
                "characteristic_code": "OPT1",
                "characteristic_name": "Chamfer Width",
                "measurement_type": MeasurementToolType.DISTANCE,
                "nominal_value": 1.00,
                "lower_tolerance": -0.20,
                "upper_tolerance": 0.20,
                "unit": MeasurementUnit.MILLIMETER,
                "required": False,
            },
        ],
    )
    ch_req = ver.characteristics[0]

    # Calibrated profile: 100 px = 1.0 mm
    cal = CalibrationProfile(
        profile_name="Cal 10x",
        reference_distance=1.0,
        pixel_distance=100.0,
        unit=MeasurementUnit.MILLIMETER,
    )

    batch, samples, sessions = engine.create_batch("LOT-42", ver.id, sample_count=2)
    s1, s2 = sessions[0], sessions[1]

    # Incomplete session cannot be completed or marked PASS
    assert engine.summarize_sample(s1.id).overall_result == OverallInspectionResult.INCOMPLETE
    with pytest.raises(ValueError, match="Cannot complete"):
        engine.complete_session(s1.id)

    # Uncalibrated measurement is flagged INVALID (never PASS)
    m_uncal = MeasurementEngine.compute_measurement(
        MeasurementToolType.DISTANCE,
        [Point2D(0.0, 0.0), Point2D(500.0, 0.0)],
    )
    att_bad, ev_bad = engine.associate_measurement_attempt(s1.id, ch_req.id, m_uncal)
    assert att_bad.is_valid_measurement is False
    assert ev_bad.result == EvaluationResult.INVALID
    assert engine.summarize_sample(s1.id).overall_result == OverallInspectionResult.INVALID

    # Multiple calibrated attempts on s1: Attempt 2 = 5.12 mm (FAIL), Attempt 3 = 5.02 mm (PASS)
    m_fail = MeasurementEngine.compute_measurement(
        MeasurementToolType.DISTANCE,
        [Point2D(0.0, 0.0), Point2D(512.0, 0.0)],
        calibration_profile=cal,
    )
    m_pass = MeasurementEngine.compute_measurement(
        MeasurementToolType.DISTANCE,
        [Point2D(0.0, 0.0), Point2D(502.0, 0.0)],
        calibration_profile=cal,
    )
    att2, ev2 = engine.associate_measurement_attempt(s1.id, ch_req.id, m_fail)
    assert ev2.result == EvaluationResult.FAIL
    att3, ev3 = engine.associate_measurement_attempt(s1.id, ch_req.id, m_pass)
    assert ev3.result == EvaluationResult.PASS

    # Explicitly switch back to att2 (FAIL) and then back to att3 (PASS)
    ev_switched = engine.select_attempt(s1.id, ch_req.id, att2.id)
    assert ev_switched.result == EvaluationResult.FAIL
    ev_restored = engine.select_attempt(s1.id, ch_req.id, att3.id)
    assert ev_restored.result == EvaluationResult.PASS
    assert len(engine.list_attempts(s1.id, ch_req.id)) == 3

    # Complete s1 even though OPT1 is still pending (optional char does not block completion)
    snap1 = engine.complete_session(s1.id)
    assert snap1.overall_result == OverallInspectionResult.PASS
    assert s1.status == InspectionSessionStatus.COMPLETED
    # Locked session rejects new attempts
    with pytest.raises(ValueError, match="cannot be modified"):
        engine.associate_measurement_attempt(s1.id, ch_req.id, m_pass)

    # Sample 2 fails D1 -> Batch summary must report FAIL (Sample 1 PASS never hides Sample 2 FAIL)
    engine.associate_measurement_attempt(s2.id, ch_req.id, m_fail)
    engine.complete_session(s2.id)
    bsum = engine.summarize_batch(batch.id)
    assert bsum.passed_samples == 1
    assert bsum.failed_samples == 1
    assert bsum.overall_result == OverallInspectionResult.FAIL


# ======================================================================
# 15.4 Database, UI Controller, Excel & PDF Integration Tests
# ======================================================================


def test_inspection_end_to_end_db_ui_excel_and_pdf(tmp_path: Path) -> None:
    """Verify full QC workflow across MainWindow, InspectionController, SQLite, Excel, and PDF."""
    _get_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "qc_cfg.json")
    win = MainWindow(config_manager=cfg)

    # Establish calibration: 100 px = 1.0 mm
    cal = win.calibration_engine.create_profile(
        profile_name="QC Cal 10x",
        reference_distance=1.0,
        pixel_distance=100.0,
        unit=MeasurementUnit.MILLIMETER,
        resolution=win.viewport.image_dimensions,
        camera_identifier="Synthetic / Static Image",
        set_active=True,
    )
    win.calibration_controller._finalize_activated_profile(cal)

    # Create QC Profile via InspectionController
    ictrl = win.inspection_controller
    prof, ver = ictrl.engine.create_profile(
        "QC-PART-1",
        "Precision Spacer",
        characteristics=[
            {
                "characteristic_code": "LEN",
                "characteristic_name": "Spacer Length",
                "measurement_type": MeasurementToolType.DISTANCE,
                "nominal_value": 2.00,
                "lower_tolerance": -0.05,
                "upper_tolerance": 0.05,
                "unit": MeasurementUnit.MILLIMETER,
                "required": True,
            },
        ],
    )
    ictrl.repository.save_profile_and_version(prof, ver)
    batch_id = ictrl.start_batch("QC-BATCH-01", ver.id, sample_count=1, inspector="Inspector A")

    # Arm characteristic and complete measurement on viewport (202 px -> 2.02 mm -> PASS)
    ch_id = ver.characteristics[0].id
    ictrl.arm_characteristic_measurement(ch_id)
    win.viewport.measurement_points_completed.emit(
        MeasurementToolType.DISTANCE,
        [Point2D(100.0, 100.0), Point2D(302.0, 100.0)],
    )
    ictrl.complete_active_session()

    # Export 4-sheet Excel workbook and PDF report
    xlsx_path = InspectionExcelExporter.export_batch_workbook(
        tmp_path / "qc_report.xlsx",
        ictrl.engine,
        batch_id,
    )
    wb = load_workbook(xlsx_path)
    assert wb.sheetnames == [
        "Inspection Summary",
        "Sample Results",
        "Measurement Attempts",
        "Specification Snapshot",
    ]
    assert wb["Sample Results"].cell(row=2, column=11).value == "PASS"

    pdf_path = InspectionPdfExporter.export_batch_report(
        tmp_path / "qc_report.pdf",
        ictrl.engine,
        batch_id,
    )
    assert pdf_path.exists()
    assert pdf_path.read_bytes().startswith(b"%PDF-")

    # Verify DB reload into fresh InspectionEngine
    db_path = win.db_manager.db_path
    win.close()

    fresh_db = DatabaseSessionManager(db_path=db_path)
    fresh_engine = InspectionEngine()
    InspectionRepository(fresh_db).load_into_engine(fresh_engine)
    reloaded_batch = fresh_engine.get_batch(batch_id)
    assert reloaded_batch is not None
    reloaded_sum = fresh_engine.summarize_batch(batch_id)
    assert reloaded_sum.overall_result == OverallInspectionResult.PASS
    fresh_db.close()
