"""Automated tests for MagnifierEngine, Coordinate Mapping, Filters, and UI Integration."""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.imaging.magnifier_engine import (
    SUPPORTED_MAGNIFICATIONS,
    MagnifierConfig,
    MagnifierEngine,
    MagnifierFilterParams,
)
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_patterned_image(width: int = 1920, height: int = 1080) -> np.ndarray:
    """Create a deterministic BGR test image with gradients and high-contrast fiducials."""
    x_grad = np.linspace(20, 230, width, dtype=np.uint8)
    y_grad = np.linspace(30, 220, height, dtype=np.uint8)
    xv, yv = np.meshgrid(x_grad, y_grad)
    b = xv
    g = yv
    r = ((xv.astype(np.uint16) + yv.astype(np.uint16)) // 2).astype(np.uint8)
    img = np.stack([b, g, r], axis=-1)
    cv2.rectangle(img, (100, 100), (300, 260), (10, 240, 20), 2)
    cv2.circle(img, (width // 2, height // 2), 45, (250, 40, 40), 2)
    return img


# ----------------------------------------------------------------------
# 1. Coordinate Mapping Tests
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("width", "height"),
    [
        (1920, 1080),  # 16:9 Full HD
        (1280, 800),   # 16:10 WXGA
        (640, 480),    # 4:3 VGA
        (500, 500),    # 1:1 Square
        (1680, 720),   # 21:9 Ultrawide
    ],
)
def test_magnifier_coordinate_mapping_center_zoom_pan_and_resolutions(
    width: int,
    height: int,
) -> None:
    """Verify viewport -> image -> ROI -> preview mapping across zoom, pan, and aspect ratios."""
    img = _make_patterned_image(width, height)
    engine = MagnifierEngine(
        config=MagnifierConfig(roi_width=40, roi_height=40, magnification=5)
    )

    # Apply non-trivial zoom (2.4x) and pan (-135, +82)
    tf = CoordinateTransform(zoom=2.4, pan_x=-135.0, pan_y=82.0)
    center_img = Point2D(width * 0.5, height * 0.5)
    center_vp = tf.image_to_viewport(center_img.x, center_img.y)

    recovered_img = engine.viewport_to_image(tf, center_vp.x, center_vp.y)
    assert math.isclose(recovered_img.x, center_img.x, abs_tol=1e-9)
    assert math.isclose(recovered_img.y, center_img.y, abs_tol=1e-9)

    res = engine.extract_and_magnify(img, recovered_img.x, recovered_img.y)
    assert res.roi_image.shape == (40, 40, 3)
    assert res.preview_image.shape == (200, 200, 3)

    # At image center, ROI is centered so crosshair is at (20, 20) in ROI and (100, 100) in 200x200 preview
    assert math.isclose(res.crosshair_roi_point.x, 20.0, abs_tol=1e-6)
    assert math.isclose(res.crosshair_roi_point.y, 20.0, abs_tol=1e-6)
    assert math.isclose(res.crosshair_preview_point.x, 100.0, abs_tol=1e-6)
    assert math.isclose(res.crosshair_preview_point.y, 100.0, abs_tol=1e-6)


@pytest.mark.parametrize(
    ("cursor_x", "cursor_y", "expected_x0", "expected_y0"),
    [
        (0.0, 0.0, 0, 0),
        (5.0, 8.0, 0, 0),
        (1919.0, 1079.0, 1880, 1040),
        (1912.0, 1070.0, 1880, 1040),
        (-25.0, 2000.0, 0, 1040),  # Out-of-bounds cursor safely clamped
    ],
)
def test_magnifier_boundary_handling_and_crosshair_offset(
    cursor_x: float,
    cursor_y: float,
    expected_x0: int,
    expected_y0: int,
) -> None:
    """Verify ROI stays strictly inside [0, W) x [0, H) near edges while tracking cursor accurately."""
    img = _make_patterned_image(1920, 1080)
    engine = MagnifierEngine(
        config=MagnifierConfig(roi_width=40, roi_height=40, magnification=5)
    )

    res = engine.extract_and_magnify(img, cursor_x, cursor_y)
    x0, y0, rw, rh = res.roi_bounds
    assert (x0, y0, rw, rh) == (expected_x0, expected_y0, 40, 40)
    assert 0 <= x0 and x0 + rw <= 1920
    assert 0 <= y0 and y0 + rh <= 1080
    assert res.roi_image.shape == (40, 40, 3)
    assert res.preview_image.shape == (200, 200, 3)

    # Crosshair preview coordinate must equal (clamped_cursor - roi_origin) * magnification
    expected_prev_x = (res.clamped_image_point.x - x0) * 5.0
    expected_prev_y = (res.clamped_image_point.y - y0) * 5.0
    assert math.isclose(res.crosshair_preview_point.x, expected_prev_x, abs_tol=1e-6)
    assert math.isclose(res.crosshair_preview_point.y, expected_prev_y, abs_tol=1e-6)


# ----------------------------------------------------------------------
# 2. Magnifier Engine & Non-Destructive Filtering Tests
# ----------------------------------------------------------------------


@pytest.mark.parametrize("mag", SUPPORTED_MAGNIFICATIONS)
def test_magnifier_supported_zoom_levels(mag: int) -> None:
    """Verify all required magnification levels (2x, 3x, 5x, 8x, 10x, 15x) produce exact dimensions."""
    img = _make_patterned_image(640, 480)
    engine = MagnifierEngine(
        config=MagnifierConfig(roi_width=40, roi_height=40, magnification=mag)
    )
    res = engine.extract_and_magnify(img, 320.0, 240.0)
    assert res.magnification == mag
    assert res.preview_image.shape == (40 * mag, 40 * mag, 3)


def test_magnifier_filters_are_non_destructive_and_reversible() -> None:
    """Verify grayscale, contrast, brightness, sharpening, and edge filters never mutate source image."""
    img = _make_patterned_image(400, 300)
    orig_copy = img.copy()

    engine = MagnifierEngine(
        config=MagnifierConfig(roi_width=40, roi_height=40, magnification=3, show_crosshair=False)
    )
    baseline = engine.extract_and_magnify(img, 120.0, 120.0)

    # 1. Grayscale conversion -> R == G == B across all pixels in filtered ROI
    engine.filter_params = MagnifierFilterParams(grayscale=True)
    gray_res = engine.extract_and_magnify(img, 120.0, 120.0)
    assert np.array_equal(
        gray_res.filtered_roi_image[:, :, 0], gray_res.filtered_roi_image[:, :, 1]
    )
    assert np.array_equal(
        gray_res.filtered_roi_image[:, :, 1], gray_res.filtered_roi_image[:, :, 2]
    )

    # 2. Brightness & Contrast adjustment
    engine.filter_params = MagnifierFilterParams(contrast=1.6, brightness=25.0)
    bc_res = engine.extract_and_magnify(img, 120.0, 120.0)
    assert not np.array_equal(bc_res.filtered_roi_image, baseline.filtered_roi_image)

    # 3. Sharpening on an edge region (x=100, y=120 is on the green rectangle border)
    engine.filter_params = MagnifierFilterParams(sharpen_strength=1.5)
    sharp_res = engine.extract_and_magnify(img, 100.0, 120.0)
    baseline_edge = MagnifierEngine.apply_filters(sharp_res.roi_image, MagnifierFilterParams())
    assert not np.array_equal(sharp_res.filtered_roi_image, baseline_edge)

    # 4. Edge enhancement
    engine.filter_params = MagnifierFilterParams(edge_enhancement=True)
    edge_res = engine.extract_and_magnify(img, 100.0, 120.0)
    assert not np.array_equal(edge_res.filtered_roi_image, baseline_edge)

    # 5. Reset filters -> identical to baseline
    engine.reset_filters()
    reset_res = engine.extract_and_magnify(img, 120.0, 120.0)
    assert np.array_equal(reset_res.filtered_roi_image, baseline.filtered_roi_image)

    # Source image must remain 100% unmodified throughout all filter runs
    assert np.array_equal(img, orig_copy)


# ----------------------------------------------------------------------
# 3. End-to-End UI, Cursor Tracking, Live Frame, & Measurement Integration
# ----------------------------------------------------------------------


def test_calibration_magnifier_ui_cursor_tracking_and_tool_integration(tmp_path: Path) -> None:
    """Verify cursor tracking, live frames, Target ⊕ mode, and zero effect on measurement math."""
    app = _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "config.json")
    win = MainWindow(config_manager=cfg)
    panel = win.right_toolbar.calibration_magnifier_panel
    coord = win.calibration_controller.magnifier_coordinator

    orig_img = win.viewport.current_image_bgr
    assert orig_img is not None

    # 1. Simulate cursor movement over the viewport
    win.viewport.cursor_moved.emit(320.5, 240.25, "RGB(28, 28, 28)")
    assert coord.last_result is not None
    assert math.isclose(coord.last_result.cursor_image_point.x, 320.5)
    assert math.isclose(coord.last_result.cursor_image_point.y, 240.25)
    assert panel.preview_widget.is_cursor_active is True

    # 2. Cursor leaves viewport in normal mode -> cursor marked inactive
    win.viewport.cursor_moved.emit(None, None, "")
    assert panel.preview_widget.is_cursor_active is False
    assert panel.preview_widget.keep_visible_when_inactive is False

    # 3. Activate Target ⊕ button -> activates CALIBRATE tool, sets CrossCursor, keeps magnifier visible
    panel.btn_target.setChecked(True)
    app.processEvents()
    assert win.viewport.active_tool == MeasurementToolType.CALIBRATE
    assert win.viewport.cursor().shape() == Qt.CursorShape.CrossCursor
    assert panel.preview_widget.keep_visible_when_inactive is True

    # 4. Complete a 2-point calibration reference line (500 px) -> updates both spn_pixel_dist & spn_measured_pixels
    win.viewport.measurement_points_completed.emit(
        MeasurementToolType.CALIBRATE,
        [Point2D(100.0, 200.0), Point2D(600.0, 200.0)],
    )
    assert math.isclose(win.right_toolbar.spn_pixel_dist.value(), 500.0)
    assert math.isclose(panel.spn_measured_pixels.value(), 500.0)
    assert panel.btn_target.isChecked() is False

    # 5. Changing Scale in CalibrationMagnifierPanel syncs Known Length (`spn_ref_len`) and saves profile cleanly
    panel.spn_scale.setValue(2.5)
    assert math.isclose(win.right_toolbar.spn_ref_len.value(), 2.5)
    saved_profile = win.calibration_controller.save_manual_calibration_from_ui()
    assert saved_profile is not None
    assert math.isclose(saved_profile.calibration_factor, 2.5 / 500.0)  # 0.005 mm/px

    # 6. Verify magnifier works across precision measurement tools & changing zoom (2x..15x) never alters measurements
    for tool in (
        MeasurementToolType.POINT,
        MeasurementToolType.DISTANCE,
        MeasurementToolType.ANGLE,
        MeasurementToolType.CIRCLE_CENTER,
        MeasurementToolType.DIAMETER,
        MeasurementToolType.POLYGON,
    ):
        win.measurement_controller.select_tool(tool)
        assert panel.preview_widget.keep_visible_when_inactive is True

    panel.set_magnification_selection(2)
    coord.set_magnification(2)
    rec_2x = win.measurement_controller._on_viewport_points_completed(
        MeasurementToolType.DISTANCE,
        [Point2D(100.0, 100.0), Point2D(300.0, 100.0)],
    )
    assert rec_2x is not None

    panel.set_magnification_selection(15)
    coord.set_magnification(15)
    assert coord.last_result is not None
    assert coord.last_result.preview_image.shape == (600, 600, 3)

    rec_15x = win.measurement_controller._on_viewport_points_completed(
        MeasurementToolType.DISTANCE,
        [Point2D(100.0, 100.0), Point2D(300.0, 100.0)],
    )
    assert rec_15x is not None
    assert math.isclose(rec_2x.pixel_value, 200.0)
    assert math.isclose(rec_15x.pixel_value, 200.0)
    assert math.isclose(rec_2x.physical_value or 0.0, 1.0)
    assert math.isclose(rec_15x.physical_value or 0.0, 1.0)
    assert rec_2x.unit == MeasurementUnit.MILLIMETER

    # 7. Verify live camera frame delivery updates the magnifier without mutating the frame
    live_frame = _make_patterned_image(640, 480)
    live_copy = live_frame.copy()
    win.viewport.update_live_frame(live_frame)
    win.viewport.cursor_moved.emit(200.0, 150.0, "")
    assert coord.last_result is not None
    assert np.array_equal(live_frame, live_copy)

    win.close()
