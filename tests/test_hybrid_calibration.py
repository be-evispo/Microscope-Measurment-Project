"""Comprehensive unit and integration tests for the Hybrid Calibration & Digital Reticle System."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_engine import CalibrationEngine
from core.calibration.calibration_models import (
    CalibrationMode,
    CalibrationSnapshot,
    CalibrationStatus,
)
from core.calibration.calibration_validator import (
    CalibrationValidator,
    WorkingDistanceCalibrationCurve,
    WorkingDistancePoint,
)
from core.calibration.detection_worker import LiveReferenceDetectionWorker
from core.calibration.digital_reticle import (
    DigitalReticleConfig,
    DigitalReticleRenderer,
    ReticleAlignment,
    ReticleType,
)
from core.calibration.multi_reference_detector import (
    DetectedReferenceMarker,
    MultiReferenceDetector,
    generate_multi_reference_target_image,
)
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from core.measurement.measurement_engine import MeasurementEngine
from database.database import DatabaseSessionManager
from database.repositories import (
    CalibrationHistoryRepository,
    CalibrationProfileRepository,
    CalibrationValidationRepository,
    ProjectRepository,
    ReferenceDetectionRepository,
)
from ui.main_window import MainWindow


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


# ======================================================================
# 1. Calibration Mathematics & Multi-Reference Detection Tests
# ======================================================================


def test_anisotropic_manual_calibration_and_coordinate_conversion(tmp_path: Path) -> None:
    """Verify separate X/Y physical scales and arbitrary-angle segment conversion."""
    engine = CalibrationEngine(storage_path=tmp_path / "cal_profiles.json")
    profile = engine.create_anisotropic_manual_profile(
        profile_name="Anisotropic 10x",
        point_x1=Point2D(0.0, 0.0),
        point_x2=Point2D(100.0, 0.0),  # 100 px along X
        known_distance_x=200.0,  # 2.0 µm/px along X
        point_y1=Point2D(0.0, 0.0),
        point_y2=Point2D(0.0, 100.0),  # 100 px along Y
        known_distance_y=400.0,  # 4.0 µm/px along Y
        unit=MeasurementUnit.MICROMETER,
        resolution=(1280, 800),
        camera_identifier="USB-Cam-01",
        working_distance_mm=35.0,
    )

    assert profile.is_anisotropic is True
    assert profile.effective_scale_x_um_per_pixel == pytest.approx(2.0, rel=1e-6)
    assert profile.effective_scale_y_um_per_pixel == pytest.approx(4.0, rel=1e-6)

    # Pure horizontal segment of 50 px -> 100 µm
    d_horiz = profile.segment_to_physical(
        Point2D(10.0, 20.0),
        Point2D(60.0, 20.0),
        MeasurementUnit.MICROMETER,
    )
    assert d_horiz == pytest.approx(100.0, rel=1e-6)

    # Pure vertical segment of 50 px -> 200 µm
    d_vert = profile.segment_to_physical(
        Point2D(10.0, 20.0),
        Point2D(10.0, 70.0),
        MeasurementUnit.MICROMETER,
    )
    assert d_vert == pytest.approx(200.0, rel=1e-6)

    # Diagonal segment (dx=30 px -> 60 µm, dy=20 px -> 80 µm) -> hypotenuse = 100 µm = 0.1 mm
    d_diag_mm = profile.segment_to_physical(
        Point2D(0.0, 0.0),
        Point2D(30.0, 20.0),
        MeasurementUnit.MILLIMETER,
    )
    assert d_diag_mm == pytest.approx(0.100, rel=1e-6)


def test_multi_reference_outlier_rejection_median_mad_and_ransac() -> None:
    """Verify corrupted reference intervals are rejected rather than blindly averaged."""
    detector = MultiReferenceDetector(mad_threshold=2.8, ransac_inlier_ratio_tol=0.05)

    # 12 clean reference intervals at 2.0 µm/px (50 px for 100 µm) + 3 severe outliers
    markers: list[DetectedReferenceMarker] = []
    for i in range(12):
        jitter = ((-1) ** i) * 0.08
        px = 50.0 + jitter
        markers.append(
            DetectedReferenceMarker(
                marker_id=f"H-{i + 1:02d}",
                reference_kind="horizontal_tick",
                p1=Point2D(float(i * 50), 100.0),
                p2=Point2D(float(i * 50) + px, 100.0),
                pixel_distance=px,
                known_distance_um=100.0,
                estimated_scale_um_per_px=100.0 / px,
                axis="x",
            )
        )
    # Inject 3 severe false detections (e.g. dust or broken tick at 5.0, 9.5, 0.4 µm/px)
    for j, bad_px in enumerate((20.0, 10.5, 250.0), start=13):
        markers.append(
            DetectedReferenceMarker(
                marker_id=f"OUTLIER-{j}",
                reference_kind="horizontal_tick",
                p1=Point2D(0.0, 100.0),
                p2=Point2D(bad_px, 100.0),
                pixel_distance=bad_px,
                known_distance_um=100.0,
                estimated_scale_um_per_px=100.0 / bad_px,
                axis="x",
            )
        )

    res = detector.evaluate_markers(markers)
    assert res.quality.is_valid is True
    assert res.scale_x_um_per_pixel == pytest.approx(2.0, abs=0.01)
    assert res.quality.accepted_count == 12
    assert res.quality.rejected_count == 3


def test_multi_reference_detector_on_synthetic_slide_and_2d_fitting() -> None:
    """Verify multi-reference detection on a synthetic calibration target slide and 2D spatial fitting."""
    slide_bgr = generate_multi_reference_target_image(
        width=1280,
        height=800,
        pitch_px=50.0,  # 50 px for 100 µm -> 2.0 µm/px
    )
    detector = MultiReferenceDetector()
    result = detector.detect_from_image(slide_bgr, known_pitch_um=100.0)

    assert result.quality.is_valid is True
    assert result.scale_x_um_per_pixel == pytest.approx(2.0, rel=0.03)
    assert result.scale_y_um_per_pixel == pytest.approx(2.0, rel=0.03)
    assert result.quality.accepted_count >= 10
    assert result.quality.detection_confidence > 0.65
    assert result.quality.scale_variation_cv < 0.05

    # Test 2D affine & projective homography fitting with non-collinear point pairs
    pts_px = [
        Point2D(0.0, 0.0),
        Point2D(100.0, 0.0),
        Point2D(0.0, 100.0),
        Point2D(100.0, 100.0),
        Point2D(50.0, 50.0),
    ]
    # Introduce slight shear so affine model improves residual over pure isotropic
    pts_um = [Point2D(p.x * 2.5 + p.y * 0.08, p.y * 2.5 - p.x * 0.05) for p in pts_px]

    affine_fit = detector.fit_spatial_grid_transformation(
        list(zip(pts_px, pts_um)),
        fallback_scale_x=2.5,
        fallback_scale_y=2.5,
        allow_affine=True,
        allow_projective=False,
    )
    assert affine_fit.transform_model in ("affine", "anisotropic", "isotropic")
    assert affine_fit.scale_x_um_per_pixel == pytest.approx(2.5, rel=0.05)


# ======================================================================
# 2. Calibration State Transitions, Optical Config & Working Distance
# ======================================================================


def test_optical_configuration_and_calibration_state_transitions(tmp_path: Path) -> None:
    """Verify optical configuration fingerprinting, grace period on reference loss, and invalidation."""
    engine = CalibrationEngine(storage_path=tmp_path / "cal_profiles.json")
    profile = engine.create_profile(
        profile_name="10x Validated",
        reference_distance=1.0,
        pixel_distance=500.0,  # 2.0 µm/px
        unit=MeasurementUnit.MILLIMETER,
        resolution=(1280, 800),
        camera_identifier="USB-Scope-A",
        working_distance_mm=40.0,
        set_active=True,
    )
    assert engine.status == CalibrationStatus.VALID
    assert engine.is_calibration_valid is True

    # 1. Suspected optical change (manual lens/focus movement) -> SUSPECTED_CHANGE
    engine.invalidate_calibration("Manual focus ring moved", suspected_only=True)
    assert engine.status == CalibrationStatus.SUSPECTED_CHANGE
    assert engine.is_calibration_valid is False

    # Revalidate back to VALID
    engine.optical_manager.update_current_configuration(
        camera_id="USB-Scope-A",
        resolution=(1280, 800),
        working_distance_mm=40.0,
    )
    engine.confirm_suspected_change_or_revalidate()
    assert engine.status == CalibrationStatus.VALID

    # 2. Temporary reference loss within grace period (1.2s < 3.0s) -> stays VALID
    st_within, _ = CalibrationValidator.evaluate_state_transition(
        current_status=CalibrationStatus.VALID,
        has_active_calibration=True,
        reference_detected_valid=False,
        seconds_since_last_reference=1.2,
        grace_period_sec=3.0,
    )
    assert st_within == CalibrationStatus.VALID

    # 3. Reference loss beyond grace period (4.5s > 3.0s) -> REVALIDATION_REQUIRED
    st_expired, _ = CalibrationValidator.evaluate_state_transition(
        current_status=CalibrationStatus.VALID,
        has_active_calibration=True,
        reference_detected_valid=False,
        seconds_since_last_reference=4.5,
        grace_period_sec=3.0,
    )
    assert st_expired == CalibrationStatus.REVALIDATION_REQUIRED

    # 4. Automatic recovery when reference returns in frame -> VALID
    st_recovered, _ = CalibrationValidator.evaluate_state_transition(
        current_status=CalibrationStatus.REVALIDATION_REQUIRED,
        has_active_calibration=True,
        reference_detected_valid=True,
        reference_scale_um=2.0,
        previous_scale_um=2.0,
    )
    assert st_recovered == CalibrationStatus.VALID

    # 5. Known optical configuration change (camera change) -> INVALID
    engine.notify_optical_context_changed(
        camera_id="Different-Camera-02",
        resolution=(1920, 1080),
    )
    assert engine.status == CalibrationStatus.INVALID
    assert engine.is_calibration_valid is False
    assert profile.profile_id is not None


def test_working_distance_interpolation_and_extrapolation_rejection() -> None:
    """Verify monotone PCHIP interpolation within calibrated WD bounds and strict rejection outside bounds."""
    curve = WorkingDistanceCalibrationCurve(
        points=[
            WorkingDistancePoint(20.0, 1.0, 1.0, "p1"),
            WorkingDistancePoint(40.0, 2.0, 2.0, "p2"),
            WorkingDistancePoint(60.0, 3.0, 3.0, "p3"),
        ]
    )
    assert curve.validated_range_mm == (20.0, 60.0)

    # Interpolate inside bounds at WD = 30.0 mm -> 1.5 µm/px
    est_mid = curve.estimate_scale(30.0)
    assert est_mid.is_profile_estimated is True
    assert est_mid.scale_x_um_per_pixel == pytest.approx(1.5, rel=0.02)

    # Reject extrapolation below 20.0 mm and above 60.0 mm
    with pytest.raises(ValueError, match="Extrapolation"):
        curve.estimate_scale(15.0)

    with pytest.raises(ValueError, match="Extrapolation"):
        curve.estimate_scale(75.0)


def test_hybrid_calibration_fusion_never_blends_conflicting_scales() -> None:
    """Verify hybrid fusion uses reference scale when within tolerance and flags conflict when beyond tolerance."""
    # Case 1: Expected 2.00 µm/px, Reference 2.03 µm/px (1.5% discrepancy <= 3.0% tolerance)
    ok_report = CalibrationValidator.fuse_profile_and_reference(
        profile_expected_scale_um=2.00,
        reference_detected_scale_um=2.03,
        tolerance_percent=3.0,
    )
    assert ok_report.within_tolerance is True
    assert ok_report.resulting_status == CalibrationStatus.VALID
    # Must adopt the measured reference scale directly (never averaged to 2.015)
    assert ok_report.authoritative_scale_um == pytest.approx(2.03)

    # Case 2: Expected 2.00 µm/px, Reference 2.50 µm/px (25% discrepancy > 3.0% tolerance)
    conflict_report = CalibrationValidator.fuse_profile_and_reference(
        profile_expected_scale_um=2.00,
        reference_detected_scale_um=2.50,
        tolerance_percent=3.0,
    )
    assert conflict_report.within_tolerance is False
    assert conflict_report.resulting_status == CalibrationStatus.SUSPECTED_CHANGE
    assert conflict_report.authoritative_scale_um is None


# ======================================================================
# 3. Digital Reticle Renderer Tests
# ======================================================================


def test_digital_reticle_exact_physical_spacing_and_zoom_scaling() -> None:
    """
    Verify Section 6.2 & 15.3:
    If 1 pixel = 2 µm:
      10 µm minor division = 5 pixels (at 1.0x zoom)
      100 µm major division = 50 pixels (at 1.0x zoom)
    """
    snap = CalibrationSnapshot(
        calibration_id="reticle-test",
        scale_x_um_per_pixel=2.0,
        scale_y_um_per_pixel=2.0,
        calibration_method=CalibrationMode.MANUAL.value,
        calibration_status=CalibrationStatus.VALID.value,
        camera_id="Cam",
        image_resolution=(1280, 800),
    )
    cfg = DigitalReticleConfig(
        enabled=True,
        reticle_type=ReticleType.FULL_RETICLE,
        unit=MeasurementUnit.MICROMETER,
        major_division=100.0,
        minor_division=10.0,
        alignment=ReticleAlignment.IMAGE,
    )

    transform_1x = CoordinateTransform(zoom=1.0)
    spacing_1x = DigitalReticleRenderer.compute_spacing(
        cfg, snap, transform_1x, image_dimensions=(1280, 800)
    )
    assert spacing_1x.is_calibrated_valid is True
    assert spacing_1x.minor_step_x_image_px == pytest.approx(5.0, rel=1e-6)
    assert spacing_1x.major_step_x_image_px == pytest.approx(50.0, rel=1e-6)
    assert spacing_1x.minor_step_x_viewport_px == pytest.approx(5.0, rel=1e-6)
    assert spacing_1x.major_step_x_viewport_px == pytest.approx(50.0, rel=1e-6)

    # At 2.5x zoom, viewport spacing scales by 2.5x while image spacing stays 5 px / 50 px
    transform_2_5x = CoordinateTransform(zoom=2.5)
    spacing_2_5x = DigitalReticleRenderer.compute_spacing(
        cfg, snap, transform_2_5x, image_dimensions=(1280, 800)
    )
    assert spacing_2_5x.minor_step_x_image_px == pytest.approx(5.0, rel=1e-6)
    assert spacing_2_5x.major_step_x_image_px == pytest.approx(50.0, rel=1e-6)
    assert spacing_2_5x.minor_step_x_viewport_px == pytest.approx(12.5, rel=1e-6)
    assert spacing_2_5x.major_step_x_viewport_px == pytest.approx(125.0, rel=1e-6)

    # When calibration scale updates (e.g. 1 pixel = 4 µm), spacing updates dynamically
    snap_4um = CalibrationSnapshot(
        calibration_id="reticle-test-4",
        scale_x_um_per_pixel=4.0,
        scale_y_um_per_pixel=4.0,
        calibration_method=CalibrationMode.MANUAL.value,
        calibration_status=CalibrationStatus.VALID.value,
        camera_id="Cam",
        image_resolution=(1280, 800),
    )
    spacing_4um = DigitalReticleRenderer.compute_spacing(
        cfg, snap_4um, transform_1x, image_dimensions=(1280, 800)
    )
    assert spacing_4um.minor_step_x_image_px == pytest.approx(2.5, rel=1e-6)
    assert spacing_4um.major_step_x_image_px == pytest.approx(25.0, rel=1e-6)


def test_digital_reticle_rendering_does_not_modify_source_image(tmp_path: Path) -> None:
    """Verify rendering all 5 reticle types never modifies the underlying image buffer."""
    _get_qapp()
    cfg_mgr = ConfigurationManager(config_path=tmp_path / "reticle_ui_cfg.json")
    window = MainWindow(config_manager=cfg_mgr)
    window.show()

    window.calibration_controller.load_multi_reference_target()
    window.calibration_controller.run_multi_reference_detection()
    assert window.calibration_engine.is_calibration_valid is True

    raw_before = window.viewport.current_image_bgr.copy()

    for rtype in ReticleType:
        for align in (ReticleAlignment.IMAGE, ReticleAlignment.SCREEN):
            cfg = DigitalReticleConfig(
                enabled=True,
                reticle_type=rtype,
                unit=MeasurementUnit.MICROMETER,
                major_division=100.0,
                minor_division=20.0,
                rotation_deg=15.0,
                offset_x_px=10.0,
                offset_y_px=-8.0,
                alignment=align,
            )
            window.right_toolbar.apply_reticle_config(cfg)
            window.calibration_controller.on_reticle_config_changed()
            window.viewport.repaint()

    raw_after = window.viewport.current_image_bgr
    assert np.array_equal(raw_before, raw_after)
    window.close()


# ======================================================================
# 4. Measurement Consistency, Historical Snapshots & DB Persistence
# ======================================================================


def test_historical_measurement_snapshot_immutability_and_invalid_blocking(
    tmp_path: Path,
) -> None:
    """
    Verify:
    1. A measurement created under Calibration Profile A stores an immutable CalibrationSnapshot.
    2. When calibration later changes to Profile B or becomes INVALID, the historical measurement's
       calibrated physical value remains unchanged.
    3. When calibration is INVALID, new measurements cannot claim physical units (stay in px).
    """
    _get_qapp()
    cfg_mgr = ConfigurationManager(config_path=tmp_path / "hist_cfg.json")
    window = MainWindow(config_manager=cfg_mgr)

    # Create Profile A: 100 px = 1.0 mm (10 µm/px)
    prof_a = window.calibration_engine.create_profile(
        profile_name="Profile A (10um/px)",
        reference_distance=1.0,
        pixel_distance=100.0,
        unit=MeasurementUnit.MILLIMETER,
        resolution=window.viewport.image_dimensions,
        camera_identifier="Synthetic / Static Image",
        set_active=True,
    )
    window.calibration_controller._finalize_activated_profile(prof_a)

    # Create a 200 px distance measurement under Profile A -> 2.0 mm
    window.measurement_controller.select_tool(MeasurementToolType.DISTANCE)
    window.viewport.measurement_points_completed.emit(
        MeasurementToolType.DISTANCE,
        [Point2D(100.0, 100.0), Point2D(300.0, 100.0)],
    )
    rec_1 = window.measurement_engine.records[0]
    assert rec_1.physical_value == pytest.approx(2.0, rel=1e-6)
    assert rec_1.unit == MeasurementUnit.MILLIMETER
    assert rec_1.calibration_snapshot is not None
    assert rec_1.calibration_snapshot.scale_x_um_per_pixel == pytest.approx(10.0)

    # Now create Profile B: 200 px = 1.0 mm (5 µm/px)
    prof_b = window.calibration_engine.create_profile(
        profile_name="Profile B (5um/px)",
        reference_distance=1.0,
        pixel_distance=200.0,
        unit=MeasurementUnit.MILLIMETER,
        resolution=window.viewport.image_dimensions,
        camera_identifier="Synthetic / Static Image",
        set_active=True,
    )
    window.calibration_controller._finalize_activated_profile(prof_b)

    # Historical measurement rec_1 MUST keep its Profile A snapshot (2.0 mm, NOT 1.0 mm)
    assert rec_1.calibration_snapshot.profile_id == prof_a.profile_id
    assert rec_1.physical_value == pytest.approx(2.0, rel=1e-6)

    # Create a second 200 px measurement under Profile B -> 1.0 mm
    window.measurement_controller.select_tool(MeasurementToolType.DISTANCE)
    window.viewport.measurement_points_completed.emit(
        MeasurementToolType.DISTANCE,
        [Point2D(100.0, 200.0), Point2D(300.0, 200.0)],
    )
    rec_2 = window.measurement_engine.records[1]
    assert rec_2.physical_value == pytest.approx(1.0, rel=1e-6)
    assert rec_2.calibration_snapshot is not None
    assert rec_2.calibration_snapshot.profile_id == prof_b.profile_id

    # Now invalidate calibration (simulate optical change)
    window.calibration_engine.invalidate_calibration("Optical lens moved")
    window.calibration_controller._recalculate_and_sync_all()

    # Historical measurements rec_1 and rec_2 still preserve their snapshots and values!
    assert rec_1.physical_value == pytest.approx(2.0, rel=1e-6)
    assert rec_2.physical_value == pytest.approx(1.0, rel=1e-6)

    # New measurement created while calibration is INVALID is blocked from claiming physical units
    window.measurement_controller.select_tool(MeasurementToolType.DISTANCE)
    window.viewport.measurement_points_completed.emit(
        MeasurementToolType.DISTANCE,
        [Point2D(100.0, 300.0), Point2D(300.0, 300.0)],
    )
    rec_3 = window.measurement_engine.records[2]
    assert rec_3.pixel_value == pytest.approx(200.0, rel=1e-6)
    assert rec_3.physical_value is None
    assert rec_3.unit == MeasurementUnit.PIXEL
    assert rec_3.calibration_snapshot is None
    window.close()


def test_sqlite_persistence_of_calibration_history_and_measurement_snapshots(tmp_path: Path) -> None:
    """Verify SQLite persistence of versioned calibration history, logs, and measurement snapshots."""
    db_mgr = DatabaseSessionManager(db_path=tmp_path / "test_cal.db")
    engine = CalibrationEngine(storage_path=tmp_path / "profiles.json")
    prof = engine.create_profile(
        profile_name="DB Persisted 20x",
        reference_distance=500.0,
        pixel_distance=250.0,
        unit=MeasurementUnit.MICROMETER,
        resolution=(1280, 800),
        camera_identifier="Cam-DB",
        working_distance_mm=28.5,
        set_active=True,
    )
    snap = engine.active_snapshot
    assert snap is not None

    meas_engine = MeasurementEngine()
    rec = meas_engine.create_and_add(
        MeasurementToolType.DISTANCE,
        [Point2D(0.0, 0.0), Point2D(100.0, 0.0)],
        calibration_profile=prof,
        target_unit=MeasurementUnit.MICROMETER,
    )

    prof_repo = CalibrationProfileRepository(db_mgr)
    hist_repo = CalibrationHistoryRepository(db_mgr)
    val_repo = CalibrationValidationRepository(db_mgr)
    det_repo = ReferenceDetectionRepository(db_mgr)
    proj_repo = ProjectRepository(db_mgr)

    prof_repo.upsert(prof)
    hist_repo.append_snapshot(snap)
    val_repo.record_validation(
        prof.profile_id,
        status="valid",
        is_valid=True,
        expected_scale_um=2.0,
        measured_scale_um=2.0,
        percentage_error=0.0,
    )

    slide_bgr = generate_multi_reference_target_image(width=800, height=600, pitch_px=50.0)
    det_res = MultiReferenceDetector().detect_from_image(slide_bgr, known_pitch_um=100.0)
    det_repo.record_detection(det_res, camera_id="Cam-DB")

    proj_summary = proj_repo.create_project(
        "Snapshot Project",
        description="Test immutable snapshot persistence",
        active_calibration_profile_id=prof.profile_id,
    )
    proj_repo.save_workspace_to_project(
        proj_summary.project_id,
        image_metadata=None,
        measurements=list(meas_engine.records),
        active_calibration_profile_id=prof.profile_id,
    )

    history = hist_repo.list_history()
    assert len(history) == 1
    assert history[0].scale_x_um_per_pixel == pytest.approx(2.0)
    assert history[0].working_distance_mm == pytest.approx(28.5)

    loaded_snapshot = proj_repo.load_project_snapshot(proj_summary.project_id)
    loaded_records = loaded_snapshot.measurements
    assert len(loaded_records) == 1
    restored_rec = loaded_records[0]
    assert restored_rec.physical_value == pytest.approx(rec.physical_value)
    assert restored_rec.calibration_snapshot is not None
    assert restored_rec.calibration_snapshot.scale_x_um_per_pixel == pytest.approx(2.0)

    db_mgr.close()


def test_live_reference_detection_worker_async() -> None:
    """Verify LiveReferenceDetectionWorker processes frames asynchronously without blocking."""
    _get_qapp()
    worker = LiveReferenceDetectionWorker(detection_hz=20.0)
    slide_bgr = generate_multi_reference_target_image(
        width=800,
        height=600,
        pitch_px=50.0,
    )
    received: list[object] = []
    loop = QEventLoop()

    def _on_done(res: object) -> None:
        received.append(res)
        loop.quit()

    worker.detection_completed.connect(_on_done)
    worker.set_known_pitch_um(100.0)
    worker.start()
    worker.submit_frame(slide_bgr)
    QTimer.singleShot(4000, loop.quit)
    loop.exec()
    worker.stop_worker()

    assert len(received) >= 1
    det_res = received[0]
    assert det_res.quality.is_valid is True


# ======================================================================
# 5. Experimental Validation Benchmark (Multiple Working Distances)
# ======================================================================


def test_experimental_validation_across_multiple_working_distances() -> None:
    """
    Validate accuracy, percentage error, and repeatability across 3 simulated working distances:
      - WD = 25 mm -> 1.25 µm/px (80 px for 100 µm)
      - WD = 50 mm -> 2.00 µm/px (50 px for 100 µm)
      - WD = 80 mm -> 4.00 µm/px (50 px for 200 µm)
    """
    detector = MultiReferenceDetector()
    benchmark_cases = [
        (25.0, 1.25, 100.0, 80.0),
        (50.0, 2.00, 100.0, 50.0),
        (80.0, 4.00, 200.0, 50.0),
    ]

    for wd_mm, true_scale_um_per_px, pitch_um, pitch_px in benchmark_cases:
        repeated_scales: list[float] = []
        for trial in range(3):
            img = generate_multi_reference_target_image(
                width=1280,
                height=800,
                pitch_px=pitch_px,
            )
            res = detector.detect_from_image(img, known_pitch_um=pitch_um)
            assert res.quality.is_valid is True, f"Failed at WD={wd_mm}mm (trial {trial})"
            measured_scale = res.isotropic_scale_um_per_pixel
            repeated_scales.append(measured_scale)

            # Verify a 400 µm physical feature measured with the detected calibration
            true_feature_um = 400.0
            feature_px = true_feature_um / true_scale_um_per_px
            measured_feature_um = feature_px * measured_scale
            abs_err_um = abs(measured_feature_um - true_feature_um)
            pct_err = (abs_err_um / true_feature_um) * 100.0
            assert pct_err < 2.0, f"WD={wd_mm}mm percentage error {pct_err:.3f}% exceeded 2%"

        # Repeatability standard deviation across trials
        repeatability_std = float(np.std(repeated_scales))
        assert repeatability_std < 1e-6
