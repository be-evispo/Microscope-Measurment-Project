"""Comprehensive unit and UI integration tests for Phase 9 — Reporting & Export."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from openpyxl import load_workbook
import pytest
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_profile import CalibrationProfile
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_engine import MeasurementEngine
from exports.annotated_image_exporter import AnnotatedImageExporter
from exports.excel_exporter import ExcelExporter, ReportMetadata
from exports.pdf_exporter import PdfExporter
from ui.dialogs.report_dialog import ReportConfigurationDialog
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_annotated_image_exporter_all_tools_and_immutability(tmp_path: Path) -> None:
    src = np.full((600, 800, 3), 30, dtype=np.uint8)
    src_copy = src.copy()

    cal = CalibrationProfile(
        profile_id="CAL-RPT01",
        profile_name="10x Objective",
        reference_distance=1.0,
        pixel_distance=200.0,
        unit=MeasurementUnit.MILLIMETER,
    )

    records = [
        MeasurementEngine.compute_measurement(
            MeasurementToolType.POINT, [Point2D(80, 80)], cal, label="Pt1"
        ),
        MeasurementEngine.compute_measurement(
            MeasurementToolType.DISTANCE,
            [Point2D(100, 100), Point2D(300, 100)],
            cal,
            label="Dist1",
        ),
        MeasurementEngine.compute_measurement(
            MeasurementToolType.RECTANGLE,
            [Point2D(120, 150), Point2D(280, 260)],
            cal,
            label="Rect1",
        ),
        MeasurementEngine.compute_measurement(
            MeasurementToolType.CIRCLE_CENTER,
            [Point2D(500, 220), Point2D(560, 220)],
            cal,
            label="Cir1",
        ),
        MeasurementEngine.compute_measurement(
            MeasurementToolType.ANGLE,
            [Point2D(400, 400), Point2D(350, 450), Point2D(450, 450)],
            cal,
            label="Ang1",
        ),
        MeasurementEngine.compute_measurement(
            MeasurementToolType.POLYGON,
            [Point2D(150, 380), Point2D(250, 380), Point2D(220, 480)],
            cal,
            label="Poly1",
        ),
    ]

    annotated = AnnotatedImageExporter.render_annotated_image(
        src,
        records,
        calibration_profile=cal,
        decimals=3,
        include_scale_bar=True,
    )
    assert annotated.shape == src.shape
    assert np.array_equal(src, src_copy)
    assert not np.array_equal(annotated, src)

    out_png = AnnotatedImageExporter.export_to_file(
        tmp_path / "annotated_out.png",
        src,
        records,
        calibration_profile=cal,
    )
    assert out_png.exists()
    assert out_png.stat().st_size > 1000


def test_excel_exporter_creates_valid_workbook_with_numeric_precision(tmp_path: Path) -> None:
    cal = CalibrationProfile(
        profile_id="CAL-XLS01",
        profile_name="20x Objective",
        reference_distance=0.5,
        pixel_distance=250.0,
        unit=MeasurementUnit.MILLIMETER,
    )
    img_meta = ImageMetadata(
        filename="wafer_die_04.tif",
        width=1920,
        height=1080,
        camera_identifier="USB Microscope #0",
    )
    r_meta = ReportMetadata(
        report_title="Wafer Die Dimensional Audit",
        project_name="Wafer Lot #88",
        part_number="WF-88-A",
        operator_name="QA Lead",
        notes="All critical dimensions within specification.",
        decimals=4,
    )

    m1 = MeasurementEngine.compute_measurement(
        MeasurementToolType.DISTANCE,
        [Point2D(0.0, 0.0), Point2D(250.0, 0.0)],
        calibration_profile=cal,
        label="Kerf Width",
    )
    m2 = MeasurementEngine.compute_measurement(
        MeasurementToolType.DIAMETER,
        [Point2D(100.0, 100.0), Point2D(200.0, 100.0)],
        calibration_profile=None,
        label="Uncalibrated Via",
    )

    xlsx_path = ExcelExporter.export_workbook(
        tmp_path / "audit_results.xlsx",
        [m1, m2],
        calibration_profile=cal,
        image_metadata=img_meta,
        report_metadata=r_meta,
    )
    assert xlsx_path.exists()

    wb = load_workbook(filename=str(xlsx_path), data_only=True)
    assert "Measurement Results" in wb.sheetnames
    assert "Calibration & Metadata" in wb.sheetnames

    ws = wb["Measurement Results"]
    assert ws["A1"].value == "Wafer Die Dimensional Audit"
    assert ws["B2"].value == "Wafer Lot #88"

    # Row 7 = first measurement (m1: calibrated 250 px -> 0.5 mm)
    assert ws.cell(row=7, column=3).value == "Kerf Width"
    assert abs(float(ws.cell(row=7, column=4).value) - 250.0) < 1e-9
    assert abs(float(ws.cell(row=7, column=5).value) - 0.5) < 1e-9
    assert ws.cell(row=7, column=6).value == "mm"

    # Row 8 = second measurement (m2: uncalibrated 100 px)
    assert ws.cell(row=8, column=3).value == "Uncalibrated Via"
    assert abs(float(ws.cell(row=8, column=4).value) - 100.0) < 1e-9
    assert ws.cell(row=8, column=5).value == "Uncalibrated"
    assert ws.cell(row=8, column=6).value == "px"
    wb.close()


def test_pdf_exporter_generates_valid_pdf_report(tmp_path: Path) -> None:
    img = np.full((480, 640, 3), 40, dtype=np.uint8)
    cal = CalibrationProfile(
        profile_id="CAL-PDF01",
        profile_name="4x Objective",
        reference_distance=2.0,
        pixel_distance=400.0,
        unit=MeasurementUnit.MILLIMETER,
    )
    m1 = MeasurementEngine.compute_measurement(
        MeasurementToolType.RECTANGLE,
        [Point2D(100.0, 100.0), Point2D(300.0, 200.0)],
        calibration_profile=cal,
        label="Chip Footprint",
    )

    pdf_path = PdfExporter.export_report(
        tmp_path / "inspection_report.pdf",
        [m1],
        image_bgr=img,
        calibration_profile=cal,
        report_metadata=ReportMetadata(
            report_title="PCB Component Inspection Report",
            project_name="Batch 12",
            part_number="PCB-12",
            operator_name="Engineer K",
            notes="Verified under 4x objective ring illumination.",
        ),
    )
    assert pdf_path.exists()
    raw_bytes = pdf_path.read_bytes()
    assert raw_bytes.startswith(b"%PDF-")
    assert len(raw_bytes) > 2500


def test_report_dialog_and_reporting_controller_end_to_end(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "config.json")
    win = MainWindow(config_manager=cfg)
    rctrl = win.reporting_controller

    # Add a calibrated measurement and active project
    prof = win.calibration_engine.create_profile(
        profile_name="5x Objective",
        reference_distance=1.0,
        pixel_distance=100.0,
        unit=MeasurementUnit.MILLIMETER,
    )
    win.measurement_engine.create_and_add(
        MeasurementToolType.DISTANCE,
        [Point2D(50.0, 50.0), Point2D(250.0, 50.0)],
        calibration_profile=prof,
        label="Slot Length",
    )
    win.project_controller.create_project(
        name="Slot Metrology Project",
        part_number="SL-100",
        operator_name="Inspector M",
        notes="Routine check",
    )

    # Verify ReportConfigurationDialog pre-population
    dlg = ReportConfigurationDialog(
        win,
        initial_metadata=rctrl._build_default_report_metadata(),
        is_pdf_report=True,
    )
    meta = dlg.report_metadata()
    assert meta.project_name == "Slot Metrology Project"
    assert meta.part_number == "SL-100"
    assert meta.operator_name == "Inspector M"

    # Export Excel, PDF, and Annotated Image via ReportingController
    out_xlsx = rctrl.export_excel(tmp_path / "controller_out.xlsx", meta)
    out_pdf = rctrl.export_pdf(tmp_path / "controller_out.pdf", meta)
    out_img = rctrl.export_annotated_image(tmp_path / "controller_annotated.png")

    assert out_xlsx.exists()
    assert out_pdf.exists()
    assert out_pdf.read_bytes().startswith(b"%PDF-")
    assert out_img.exists()

    win.close()


def test_excel_and_pdf_export_edge_snapping_provenance_and_legacy_compatibility(
    tmp_path: Path,
) -> None:
    """
    Verify v1.1.1 Phase C:
    - Excel export preserves 'Measurement Results' and 'Calibration & Metadata' and adds 'Snap Provenance'.
    - Multi-vertex measurements preserve per-vertex confidence and coordinates.
    - Legacy/un-snapped and partial-metadata records export cleanly without fabricating values.
    - PDF export renders the Edge-Snapping Provenance table cleanly.
    """
    cal = CalibrationProfile(
        profile_name="10x Stage",
        reference_distance=1.0,
        pixel_distance=100.0,
        unit=MeasurementUnit.MILLIMETER,
    )

    # 1. Multi-vertex snapped measurement (2 vertices with distinct confidences)
    m_snapped = MeasurementEngine.compute_measurement(
        MeasurementToolType.DISTANCE,
        [Point2D(100.372, 100.0), Point2D(200.415, 100.0)],
        calibration_profile=cal,
        label="Snapped Span",
    )
    m_snapped.parameters["edge_snapping"] = {
        "snapping_enabled": True,
        "algorithm": "scharr_parabolic_1d",
        "algorithm_version": "1.1.0",
        "points": [
            {
                "point_index": 0,
                "original_x": 99.0,
                "original_y": 100.0,
                "refined_x": 100.372,
                "refined_y": 100.0,
                "snapping_enabled": True,
                "snapping_accepted": True,
                "snapping_confidence": 0.912,
                "status": "SUCCESS",
                "algorithm": "scharr_parabolic_1d",
                "algorithm_version": "1.1.0",
            },
            {
                "point_index": 1,
                "original_x": 201.5,
                "original_y": 100.0,
                "refined_x": 200.415,
                "refined_y": 100.0,
                "snapping_enabled": True,
                "snapping_accepted": True,
                "snapping_confidence": 0.785,
                "status": "SUCCESS",
                "algorithm": "scharr_parabolic_1d",
                "algorithm_version": "1.1.0",
            },
        ],
    }

    # 2. Legacy measurement without any edge_snapping metadata
    m_legacy = MeasurementEngine.compute_measurement(
        MeasurementToolType.POINT,
        [Point2D(50.0, 60.0)],
        calibration_profile=cal,
        label="Legacy Point",
    )

    # 3. Partial metadata measurement (missing points list)
    m_partial = MeasurementEngine.compute_measurement(
        MeasurementToolType.POINT,
        [Point2D(70.0, 80.0)],
        calibration_profile=cal,
        label="Partial Snap",
    )
    m_partial.parameters["edge_snapping"] = {
        "snapping_enabled": True,
        "algorithm": "sobel_parabolic_1d",
    }

    xlsx_path = ExcelExporter.export_workbook(
        tmp_path / "provenance_test.xlsx",
        [m_snapped, m_legacy, m_partial],
        calibration_profile=cal,
    )
    wb = load_workbook(xlsx_path)
    assert wb.sheetnames[:2] == ["Measurement Results", "Calibration & Metadata"]
    assert "Snap Provenance" in wb.sheetnames

    ws_snap = wb["Snap Provenance"]
    # Row 2 & 3 -> m_snapped vertex 0 and vertex 1 with individual confidences
    assert ws_snap.cell(row=2, column=1).value == m_snapped.measurement_id
    assert ws_snap.cell(row=2, column=3).value == 0
    assert ws_snap.cell(row=2, column=6).value == pytest.approx(0.912, abs=1e-4)
    assert ws_snap.cell(row=3, column=3).value == 1
    assert ws_snap.cell(row=3, column=6).value == pytest.approx(0.785, abs=1e-4)

    # Row 4 -> legacy record
    assert ws_snap.cell(row=4, column=1).value == m_legacy.measurement_id
    assert ws_snap.cell(row=4, column=4).value == "No"
    assert "Legacy" in str(ws_snap.cell(row=4, column=7).value)

    # Row 5 -> partial metadata record
    assert ws_snap.cell(row=5, column=1).value == m_partial.measurement_id
    assert ws_snap.cell(row=5, column=11).value == "PARTIAL_METADATA"

    # PDF export with mixed snapped, legacy, and partial records
    img = np.full((300, 400, 3), 230, dtype=np.uint8)
    pdf_path = PdfExporter.export_report(
        tmp_path / "provenance_report.pdf",
        [m_snapped, m_legacy, m_partial],
        image_bgr=img,
        calibration_profile=cal,
    )
    assert pdf_path.exists()
    raw_pdf = pdf_path.read_bytes()
    assert raw_pdf.startswith(b"%PDF-")
    assert len(raw_pdf) > 2500
