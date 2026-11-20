"""Unit and UI integration tests for Phase 5 Calibration (CalibrationEngine, Profile, Validator, Controller)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_engine import CalibrationEngine
from core.calibration.calibration_profile import CalibrationProfile
from core.calibration.calibration_validator import CalibrationValidator
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_engine import MeasurementEngine
from ui.dialogs.calibration_dialogs import (
    CalibrationProfileManagerDialog,
    CalibrationVerificationDialog,
    ManualCalibrationDialog,
)
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_reference_calibration_scale_calculation() -> None:
    """Verify the specification reference case: 1 mm over 800 px = 0.00125 mm/px (1.25 µm/px)."""
    profile = CalibrationProfile(
        profile_name="10x Objective Reference",
        reference_distance=1.0,
        pixel_distance=800.0,
        unit=MeasurementUnit.MILLIMETER,
        camera_identifier="USB-Microscope-0",
        resolution=(1920, 1080),
    )
    assert math.isclose(profile.calibration_factor, 1.0 / 800.0)
    assert math.isclose(profile.factor_in_unit(MeasurementUnit.MICROMETER), 1.25)

    # 400 pixels = 0.5 mm = 500 µm
    phys_mm = profile.pixels_to_physical(400.0)
    assert math.isclose(phys_mm, 0.5)
    phys_um = profile.pixels_to_physical(400.0, target_unit=MeasurementUnit.MICROMETER)
    assert math.isclose(phys_um, 500.0)


def test_linear_and_area_unit_conversions() -> None:
    assert math.isclose(
        CalibrationEngine.convert_unit(25.4, MeasurementUnit.MILLIMETER, MeasurementUnit.INCH),
        1.0,
    )
    assert math.isclose(
        CalibrationEngine.convert_unit(1.0, MeasurementUnit.MILLIMETER, MeasurementUnit.MICROMETER),
        1000.0,
    )
    assert math.isclose(
        CalibrationEngine.convert_area_unit(1.0, MeasurementUnit.MILLIMETER, MeasurementUnit.MICROMETER),
        1_000_000.0,
    )

    profile = CalibrationProfile(
        profile_name="Area Test",
        reference_distance=1.0,
        pixel_distance=100.0,
        unit=MeasurementUnit.MILLIMETER,
    )
    # 100x100 px = 10,000 px^2 = 1.0 mm^2 = 1,000,000 µm^2
    assert math.isclose(profile.pixel_area_to_physical(10000.0), 1.0)
    assert math.isclose(
        profile.pixel_area_to_physical(10000.0, target_unit=MeasurementUnit.MICROMETER),
        1_000_000.0,
    )


def test_invalid_calibration_inputs_rejected() -> None:
    profile = CalibrationProfile(
        profile_name="Invalid",
        reference_distance=1.0,
        pixel_distance=0.0,
        unit=MeasurementUnit.MILLIMETER,
    )
    with pytest.raises(ValueError):
        _ = profile.calibration_factor


def test_calibration_context_validation_and_verification() -> None:
    profile = CalibrationProfile(
        profile_name="4x Profile",
        reference_distance=2.0,
        pixel_distance=1000.0,
        unit=MeasurementUnit.MILLIMETER,
        camera_identifier="Cam-A",
        resolution=(1920, 1080),
    )

    valid_res = CalibrationValidator.validate_for_context(profile, "Cam-A", (1920, 1080))
    assert valid_res.is_valid
    assert len(valid_res.warnings) == 0

    mismatch_res = CalibrationValidator.validate_for_context(profile, "Cam-B", (1280, 720))
    assert not mismatch_res.is_valid
    assert len(mismatch_res.warnings) == 2

    report = CalibrationValidator.verify_measurement(expected_value=1.0, measured_value=1.005)
    assert math.isclose(report.absolute_error, 0.005)
    assert math.isclose(report.percentage_error, 0.5)


def test_calibration_profile_json_persistence(tmp_path: Path) -> None:
    storage_file = tmp_path / "calibration_profiles.json"
    engine1 = CalibrationEngine(storage_path=storage_file)
    p1 = engine1.create_profile(
        profile_name="4x Objective @ 1920x1080",
        reference_distance=1.0,
        pixel_distance=500.0,
        unit=MeasurementUnit.MILLIMETER,
        resolution=(1920, 1080),
        camera_identifier="USB-Cam-1",
        magnification="4x",
        set_active=True,
    )
    assert storage_file.exists()

    engine2 = CalibrationEngine(storage_path=storage_file)
    loaded = engine2.load_profiles()
    assert len(loaded) == 1
    assert loaded[0].profile_id == p1.profile_id
    assert loaded[0].profile_name == "4x Objective @ 1920x1080"
    assert loaded[0].magnification == "4x"
    assert math.isclose(loaded[0].calibration_factor, 0.002)

    assert engine2.delete_profile(p1.profile_id)
    assert len(engine2.profiles) == 0


def test_dynamic_recalibration_and_unit_override_on_measurements(tmp_path: Path) -> None:
    cal_engine = CalibrationEngine(storage_path=tmp_path / "cal.json")
    profile = cal_engine.create_profile(
        profile_name="10x Objective",
        reference_distance=1.0,
        pixel_distance=200.0,
        unit=MeasurementUnit.MILLIMETER,
        set_active=True,
    )

    meas_engine = MeasurementEngine()
    dist_rec = meas_engine.create_and_add(
        MeasurementToolType.DISTANCE,
        [Point2D(0.0, 0.0), Point2D(200.0, 0.0)],
        calibration_profile=profile,
    )
    rect_rec = meas_engine.create_and_add(
        MeasurementToolType.RECTANGLE,
        [Point2D(0.0, 0.0), Point2D(200.0, 200.0)],
        calibration_profile=profile,
    )
    assert math.isclose(dist_rec.physical_value or 0.0, 1.0)
    assert dist_rec.unit == MeasurementUnit.MILLIMETER
    assert math.isclose(rect_rec.physical_value or 0.0, 1.0)

    # Convert all existing measurements to micrometers (µm)
    meas_engine.recalibrate_all(profile, target_unit=MeasurementUnit.MICROMETER)
    assert dist_rec.unit == MeasurementUnit.MICROMETER
    assert math.isclose(dist_rec.physical_value or 0.0, 1000.0)
    assert math.isclose(rect_rec.physical_value or 0.0, 1_000_000.0)

    # Revert to uncalibrated pixel mode
    meas_engine.recalibrate_all(None)
    assert dist_rec.physical_value is None
    assert dist_rec.unit == MeasurementUnit.PIXEL


def test_calibration_controller_interactive_workflow_and_dialogs(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "config.json")
    win = MainWindow(config_manager=cfg)
    try:
        # Isolate test profile storage
        win.calibration_engine = CalibrationEngine(storage_path=tmp_path / "profiles.json")
        win.calibration_controller.calibration_engine = win.calibration_engine
        win.measurement_controller.calibration_engine = win.calibration_engine
        win.calibration_controller.refresh_calibration_ui()

        # 1. Attempting to switch display unit to mm while uncalibrated must stay in PIXEL mode
        win.calibration_controller.set_display_unit("mm")
        assert win.calibration_engine.effective_unit == MeasurementUnit.PIXEL

        # 2. Create an uncalibrated distance measurement (400 px) — also pre-fills Measured Pixels if 0
        rec = win.measurement_controller._on_viewport_points_completed(
            MeasurementToolType.DISTANCE,
            [Point2D(100.0, 100.0), Point2D(500.0, 100.0)],
        )
        assert rec is not None
        assert rec.physical_value is None
        assert rec.unit == MeasurementUnit.PIXEL

        # 3. Start reference line drawing & complete 2 points (800 px = 1.0 mm)
        win.calibration_controller.start_reference_line_drawing()
        assert win.viewport.active_tool == MeasurementToolType.CALIBRATE
        win.viewport.measurement_points_completed.emit(
            MeasurementToolType.CALIBRATE,
            [Point2D(100.0, 200.0), Point2D(900.0, 200.0)],
        )
        assert math.isclose(win.right_toolbar.spn_pixel_dist.value(), 800.0)

        # 4. Save calibration profile and verify automatic recalibration of the 400 px measurement -> 0.5 mm
        win.right_toolbar.txt_cal_name.setText("Test 10x Reticle")
        win.right_toolbar.spn_ref_len.setValue(1.0)
        saved_profile = win.calibration_controller.save_manual_calibration_from_ui()
        assert saved_profile is not None
        assert math.isclose(saved_profile.calibration_factor, 1.0 / 800.0)
        assert rec.physical_value is not None
        assert math.isclose(rec.physical_value, 0.5)
        assert rec.unit == MeasurementUnit.MILLIMETER

        # 5. Switch display unit to µm -> 400 px becomes 500 µm
        win.calibration_controller.set_display_unit("µm")
        assert rec.unit == MeasurementUnit.MICROMETER
        assert math.isclose(rec.physical_value or 0.0, 500.0)

        # 6. Load an image with different resolution (640x480) and verify resolution mismatch warning triggers
        synth_img = np.zeros((480, 640, 3), dtype=np.uint8)
        win.viewport.set_image(synth_img, fit=False)
        valid, warnings = win.calibration_controller.check_active_calibration_validity()
        assert not valid
        assert any("Resolution mismatch" in w for w in warnings)

        # 7. Instantiate Verification, ManualCalibration, & Profile Manager dialogs cleanly
        ver_dlg = CalibrationVerificationDialog(saved_profile, initial_pixel_distance=800.0)
        assert "PASS" in ver_dlg.lbl_status.text()

        man_dlg = ManualCalibrationDialog(
            win.calibration_engine,
            initial_pixel_distance=250.0,
            initial_reference_length=0.5,
            initial_unit=MeasurementUnit.MILLIMETER,
            initial_profile_name="Dialog 20x Profile",
            camera_identifier="USB-Cam",
            resolution=(1280, 800),
        )
        man_dlg._on_save()
        assert man_dlg.created_profile is not None
        assert math.isclose(man_dlg.created_profile.calibration_factor, 0.5 / 250.0)

        mgr_dlg = CalibrationProfileManagerDialog(win.calibration_engine)
        assert mgr_dlg.table.rowCount() == 2
    finally:
        win.close()
