"""Full 10-Phase End-to-End Integration & Packaging Verification Suite (Phase 10)."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import APP_VERSION, ROOT_DIR, MeasurementToolType, MeasurementUnit
from core.measurement.coordinate_transform import Point2D
from ui.dialogs.info_dialogs import AboutDialog
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_release_version_and_pyinstaller_spec_present() -> None:
    assert APP_VERSION == "1.0.0"
    spec_path = ROOT_DIR / "MicroMeasure.spec"
    assert spec_path.exists()
    spec_text = spec_path.read_text(encoding="utf-8")
    assert "main.py" in spec_text
    assert "resources/icons" in spec_text
    assert "resources/styles" in spec_text


def test_complete_ten_phase_metrology_workflow(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "config.json")
    win = MainWindow(config_manager=cfg)

    # 1. Phase 3 — Load an inspection image with a crisp circle for CV detection
    img = np.full((600, 800, 3), 235, dtype=np.uint8)
    cv2.circle(img, (400, 300), 80, (25, 25, 25), -1, cv2.LINE_AA)
    cv2.rectangle(img, (100, 100), (220, 200), (40, 40, 40), -1)
    img_path = tmp_path / "specimen_e2e.png"
    cv2.imwrite(str(img_path), img)

    win.image_manager.open_image(img_path)
    win.viewport.set_image(win.image_manager.active_image, fit=True)  # type: ignore[arg-type]

    # 2. Phase 5 — Create and activate a reference calibration profile (100 px = 2.0 mm -> 0.02 mm/px)
    profile = win.calibration_engine.create_profile(
        profile_name="10x E2E Objective",
        reference_distance=2.0,
        pixel_distance=100.0,
        unit=MeasurementUnit.MILLIMETER,
        camera_identifier="Static File",
        resolution=(800, 600),
    )
    win.calibration_controller.refresh_calibration_ui()
    assert abs(profile.calibration_factor - 0.02) < 1e-12

    # 3. Phase 4 — Create manual measurements
    win.measurement_engine.create_and_add(
        MeasurementToolType.DISTANCE,
        [Point2D(100.0, 100.0), Point2D(220.0, 100.0)],
        calibration_profile=profile,
        label="Pad Width",
    )
    assert len(win.measurement_engine.records) == 1
    assert abs((win.measurement_engine.records[0].physical_value or 0.0) - 2.4) < 1e-9

    # 4. Phase 6 — Run automated Hough Circle Detection and confirm candidate into measurements
    win.right_toolbar.spn_cir_min_r.setValue(60)
    win.right_toolbar.spn_cir_max_r.setValue(100)
    win.right_toolbar.spn_cir_sens.setValue(20)
    win.detection_controller.run_circle_detection()
    confirmed_records = win.detection_controller.confirm_selected_candidates()
    assert len(confirmed_records) >= 1
    assert len(win.measurement_engine.records) >= 2

    # 5. Phase 7 — Run Image Comparison (Synthetic Sample B, Overlay, Side-by-Side, Difference, Exit)
    assert win.comparison_controller.generate_synthetic_comparison_image() is True
    win.comparison_controller.activate_side_by_side_mode()
    win.comparison_controller.activate_difference_mode()
    assert win.comparison_controller.last_difference_result is not None
    win.comparison_controller.exit_comparison_mode()

    # 6. Phase 8 — Save workspace to SQLite Project Database, clear, and reload
    total_before_save = len(win.measurement_engine.records)
    proj = win.project_controller.create_project(
        name="E2E Final Verification Lot",
        part_number="E2E-1000",
        operator_name="Lead Metrologist",
        notes="Full 10-phase regression check",
        save_current_workspace=True,
    )
    assert proj.measurement_count == total_before_save

    win.measurement_engine.clear_all()
    assert len(win.measurement_engine.records) == 0

    assert win.project_controller.load_project(proj.project_id) is True
    assert len(win.measurement_engine.records) == total_before_save

    # 7. Phase 9 — Export Annotated Image, Excel Workbook (.xlsx), and PDF Report (.pdf)
    out_png = win.reporting_controller.export_annotated_image(tmp_path / "e2e_annotated.png")
    out_xlsx = win.reporting_controller.export_excel(tmp_path / "e2e_results.xlsx")
    out_pdf = win.reporting_controller.export_pdf(tmp_path / "e2e_report.pdf")

    assert out_png.exists() and out_png.stat().st_size > 1000
    assert out_xlsx.exists() and out_xlsx.stat().st_size > 2000
    assert out_pdf.exists() and out_pdf.read_bytes().startswith(b"%PDF-")

    # 8. Phase 10 — Verify AboutDialog
    about_dlg = AboutDialog(win)
    assert about_dlg.windowTitle() == "About MicroMeasure"

    win.close()
