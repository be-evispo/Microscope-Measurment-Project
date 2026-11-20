"""Unit and UI integration tests for Phase 6 Automatic Detection (Edge, Circle, Line, Contour, Object)."""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.detection.circle_detection import CircleDetectionParams, CircleDetector
from core.detection.contour_detection import (
    ContourDetectionParams,
    ContourDetector,
    ContourSegmentationMode,
)
from core.detection.edge_detection import EdgeAlgorithm, EdgeDetectionParams, EdgeDetector
from core.detection.line_detection import HoughLineMode, LineDetectionParams, LineDetector
from core.detection.object_detection import (
    ObjectCounter,
    ObjectCountingMethod,
    ObjectCountingParams,
)
from ui.dialogs.detection_dialog import DetectionCandidateReviewDialog
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def _make_synthetic_shapes_image(width: int = 640, height: int = 480) -> np.ndarray:
    """Create a bright-field synthetic microscope image with known dark geometric targets."""
    img = np.full((height, width, 3), 240, dtype=np.uint8)
    # 1. Filled circle at (180, 160), radius = 55
    cv2.circle(img, (180, 160), 55, (30, 30, 30), -1, cv2.LINE_AA)
    # 2. Filled rectangle at (360, 90) -> (520, 210), width=160, height=120, area=19200
    cv2.rectangle(img, (360, 90), (520, 210), (25, 25, 25), -1)
    # 3. Tiny noise speck (area ~ 9 px^2) that should be filtered out by min_area
    cv2.rectangle(img, (50, 400), (53, 403), (20, 20, 20), -1)
    return img


def test_detection_interfaces_instantiate() -> None:
    assert EdgeDetector() is not None
    assert CircleDetector() is not None
    assert LineDetector() is not None
    assert ContourDetector() is not None
    assert ObjectCounter() is not None


@pytest.mark.parametrize(
    "algorithm",
    [
        EdgeAlgorithm.CANNY,
        EdgeAlgorithm.SOBEL,
        EdgeAlgorithm.LAPLACIAN,
        EdgeAlgorithm.BINARY_THRESHOLD,
        EdgeAlgorithm.OTSU_THRESHOLD,
        EdgeAlgorithm.ADAPTIVE_MEAN,
        EdgeAlgorithm.ADAPTIVE_GAUSSIAN,
    ],
)
def test_all_edge_and_segmentation_algorithms(algorithm: EdgeAlgorithm) -> None:
    img = _make_synthetic_shapes_image()
    params = EdgeDetectionParams(
        algorithm=algorithm,
        low_threshold=70,
        high_threshold=170,
        invert_threshold=True,
    )
    res = EdgeDetector.detect(img, params)
    assert res.edge_mask.shape == (480, 640)
    assert res.edge_pixel_count > 0
    assert 0.0 < res.edge_density_pct < 100.0

    overlay = EdgeDetector.create_color_overlay(img, res.edge_mask)
    assert overlay.shape == img.shape
    # Ensure original image was not mutated
    assert int(img[0, 0, 0]) == 240


def test_edge_detector_rejects_empty_input() -> None:
    with pytest.raises(ValueError):
        EdgeDetector.detect(np.array([], dtype=np.uint8))


def test_hough_circle_detection_recovers_center_and_radius() -> None:
    img = np.full((480, 640, 3), 240, dtype=np.uint8)
    cv2.circle(img, (320, 240), 75, (25, 25, 25), 4, cv2.LINE_AA)

    params = CircleDetectionParams(
        min_radius=50,
        max_radius=100,
        min_center_distance=50.0,
        canny_high_threshold=120.0,
        accumulator_threshold=22.0,
    )
    circles = CircleDetector.detect(img, params)
    assert len(circles) >= 1
    best = circles[0]
    assert math.isclose(best.center.x, 320.0, abs_tol=4.0)
    assert math.isclose(best.center.y, 240.0, abs_tol=4.0)
    assert math.isclose(best.radius, 75.0, abs_tol=4.0)
    pts = best.to_measurement_points()
    assert len(pts) == 2
    assert math.isclose(pts[0].distance_to(pts[1]), best.radius, rel_tol=1e-5)


@pytest.mark.parametrize("mode", [HoughLineMode.PROBABILISTIC, HoughLineMode.STANDARD])
def test_hough_line_detection_probabilistic_and_standard(mode: HoughLineMode) -> None:
    img = np.zeros((400, 600, 3), dtype=np.uint8)
    cv2.line(img, (80, 200), (520, 200), (255, 255, 255), 3)

    params = LineDetectionParams(
        mode=mode,
        canny_low=50,
        canny_high=150,
        threshold=40,
        min_line_length=100.0,
        max_line_gap=10.0,
    )
    lines = LineDetector.detect(img, params)
    assert len(lines) >= 1
    assert lines[0].length_px >= 100.0
    assert math.isclose(abs(lines[0].angle_deg), 0.0, abs_tol=2.0) or math.isclose(
        abs(lines[0].angle_deg), 180.0, abs_tol=2.0
    )


def test_contour_extraction_and_filtering() -> None:
    img = _make_synthetic_shapes_image()
    params = ContourDetectionParams(
        segmentation_mode=ContourSegmentationMode.BINARY_THRESHOLD,
        threshold_value=128,
        invert_threshold=True,
        min_area=100.0,
        max_area=100_000.0,
    )
    contours = ContourDetector.detect(img, params)
    # Should find the rectangle (~19,200 px^2) and circle (~9,503 px^2), ignoring the 9 px^2 speck
    assert len(contours) == 2
    # Largest first (rectangle)
    rect_cnt = contours[0]
    assert math.isclose(rect_cnt.area_px, 160.0 * 120.0, rel_tol=0.05)
    assert len(rect_cnt.to_polygon_points()) >= 3
    assert len(rect_cnt.to_rectangle_points()) == 2


@pytest.mark.parametrize(
    "method",
    [ObjectCountingMethod.CONNECTED_COMPONENTS, ObjectCountingMethod.CONTOUR_BASED],
)
def test_object_counting_and_aspect_ratio_filtering(method: ObjectCountingMethod) -> None:
    img = _make_synthetic_shapes_image()
    # Both circle (AR ~ 1.0) and rectangle (AR = 160/120 = 1.33) pass wide AR bounds
    all_params = ObjectCountingParams(
        method=method,
        threshold_value=128,
        invert_threshold=True,
        min_area=100.0,
        max_area=100_000.0,
        min_aspect_ratio=0.5,
        max_aspect_ratio=2.0,
    )
    objs = ObjectCounter.detect(img, all_params)
    assert len(objs) == 2

    # Restrict aspect ratio to near-circular (0.95..1.05) -> only the circle passes
    circle_only_params = ObjectCountingParams(
        method=method,
        threshold_value=128,
        invert_threshold=True,
        min_area=100.0,
        max_area=100_000.0,
        min_aspect_ratio=0.92,
        max_aspect_ratio=1.08,
    )
    circle_objs = ObjectCounter.detect(img, circle_only_params)
    assert len(circle_objs) == 1


def test_auto_detection_controller_and_candidate_confirmation_workflow(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "config.json")
    win = MainWindow(config_manager=cfg)
    try:
        synth = _make_synthetic_shapes_image()
        win.viewport.set_image(synth, fit=False)

        # Activate a calibration profile (0.01 mm/px) to verify promoted detections are calibrated
        win.calibration_engine.create_profile(
            profile_name="AutoDetect Scale",
            reference_distance=1.0,
            pixel_distance=100.0,
            unit=MeasurementUnit.MILLIMETER,
            set_active=True,
        )

        # 1. Edge preview
        edge_res = win.detection_controller.run_edge_detection()
        assert edge_res is not None
        assert win.viewport._edge_overlay_qimage is not None

        # 2. Contour & Object detection
        win.right_toolbar.spn_cnt_min_area.setValue(100.0)
        contours = win.detection_controller.run_contour_detection()
        assert len(contours) == 2

        objects = win.detection_controller.run_object_counting()
        assert len(objects) == 2

        # 3. Open Candidate Review Dialog & deselect one object
        dlg = DetectionCandidateReviewDialog(
            circles=win.detection_controller.circle_candidates,
            lines=win.detection_controller.line_candidates,
            contours=win.detection_controller.contour_candidates,
            objects=win.detection_controller.object_candidates,
        )
        assert dlg.table.rowCount() == 4
        # Deselect the last row
        win.detection_controller.object_candidates[-1].selected = False
        assert win.detection_controller.selected_candidate_count() == 3

        # 4. Confirm selected candidates -> converted into calibrated MeasurementRecords
        created = win.detection_controller.confirm_selected_candidates(
            contour_target_tool=MeasurementToolType.POLYGON,
            object_target_tool=MeasurementToolType.POINT,
        )
        assert len(created) == 3
        assert len(win.measurement_engine.records) == 3
        assert all(r.physical_value is not None for r in created)
        assert win.detection_controller.total_candidate_count() == 0
    finally:
        win.close()
