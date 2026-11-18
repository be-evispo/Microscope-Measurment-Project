"""Comprehensive unit, numerical, coordinate-transform, UI integration, and benchmark tests for Sub-Pixel Edge Snapping (v1.1.0)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.edge_detection import (
    EDGE_SNAP_ALGORITHM_VERSION,
    EdgeDetectionEngine,
    EdgeSnapConfig,
    EdgeSnapStatus,
    GradientOperator,
    SubPixelRefiner,
    generate_synthetic_circular_edge_image,
    generate_synthetic_double_edge_image,
    generate_synthetic_linear_edge_image,
    is_point_snap_applicable,
    run_validation_benchmark,
)
from core.measurement.coordinate_transform import Point2D
from database.database import DatabaseSessionManager
from database.repositories import ProjectRepository
from ui.main_window import MainWindow


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def _send_left_click(viewport_widget, vp_x: float, vp_y: float) -> None:
    pos = QPointF(float(vp_x), float(vp_y))
    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        pos,
        pos,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        pos,
        pos,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    viewport_widget.mousePressEvent(press)
    viewport_widget.mouseReleaseEvent(release)


# ======================================================================
# 1. Numerical & Sub-Pixel Parabolic Interpolation Tests (Section 13.2)
# ======================================================================


def test_parabolic_interpolation_exact_formula_and_edge_cases() -> None:
    """Verify Section 5 parabolic interpolation math, denominator checks, and NaN/Inf rejection."""
    # Exact analytical parabola: g(x) = 100 - 40 * (x - 0.30)^2 sampled at x = -1, 0, +1
    true_delta = 0.30
    g_m1 = 100.0 - 40.0 * ((-1.0 - true_delta) ** 2)
    g_0 = 100.0 - 40.0 * ((0.0 - true_delta) ** 2)
    g_p1 = 100.0 - 40.0 * ((1.0 - true_delta) ** 2)

    res = SubPixelRefiner.parabolic_interpolate(g_m1, g_0, g_p1)
    assert res.is_valid is True
    assert res.delta_px == pytest.approx(true_delta, abs=1e-9)

    # Symmetric peak -> delta = 0.0
    sym = SubPixelRefiner.parabolic_interpolate(50.0, 90.0, 50.0)
    assert sym.is_valid is True
    assert sym.delta_px == pytest.approx(0.0, abs=1e-9)

    # Flat plateau (zero denominator) -> rejected
    flat = SubPixelRefiner.parabolic_interpolate(40.0, 40.0, 40.0)
    assert flat.is_valid is False
    assert flat.delta_px == 0.0

    # Non-maximum / valley -> rejected
    valley = SubPixelRefiner.parabolic_interpolate(80.0, 30.0, 80.0)
    assert valley.is_valid is False

    # NaN and Inf inputs -> rejected
    nan_res = SubPixelRefiner.parabolic_interpolate(float("nan"), 80.0, 40.0)
    assert nan_res.is_valid is False
    inf_res = SubPixelRefiner.parabolic_interpolate(40.0, float("inf"), 40.0)
    assert inf_res.is_valid is False


def test_engine_invalid_inputs_and_boundary_safety() -> None:
    """Verify NaN, Inf, empty image, and out-of-bounds clicks are handled safely without exceptions."""
    engine = EdgeDetectionEngine()
    cfg = EdgeSnapConfig(enabled=True, search_radius_px=5, min_confidence=0.5)

    # Empty / None image
    res_none = engine.snap_point(None, Point2D(10.0, 10.0), config=cfg)
    assert res_none.status == EdgeSnapStatus.INVALID_INPUT
    assert res_none.refined_point == Point2D(10.0, 10.0)

    img = generate_synthetic_linear_edge_image(128, 128, edge_point=Point2D(64.25, 64.0))

    # NaN / Inf click
    res_nan = engine.snap_point(img, Point2D(float("nan"), 64.0), config=cfg)
    assert res_nan.status == EdgeSnapStatus.INVALID_INPUT

    # Out-of-bounds click
    res_oob = engine.snap_point(img, Point2D(-5.0, 64.0), config=cfg)
    assert res_oob.status == EdgeSnapStatus.OUT_OF_RANGE
    assert res_oob.refined_point == Point2D(-5.0, 64.0)

    # Click very close to image border (x=2.0, y=2.0) does not crash
    res_border = engine.snap_point(img, Point2D(2.0, 2.0), config=cfg)
    assert res_border.status in (EdgeSnapStatus.NO_EDGE_FOUND, EdgeSnapStatus.LOW_CONFIDENCE, EdgeSnapStatus.SUCCESS)


# ======================================================================
# 2. Synthetic Sub-Pixel Image Tests Across Orientations & Conditions (Section 13.1)
# ======================================================================


@pytest.mark.parametrize(
    ("angle_deg", "subpixel_offset"),
    [
        (0.0, 0.372),     # Vertical edge
        (90.0, -0.284),   # Horizontal edge
        (45.0, 0.315),    # Diagonal 45° edge
        (22.5, -0.210),   # Slanted 22.5° edge
        (67.5, 0.265),    # Slanted 67.5° edge
    ],
)
def test_synthetic_linear_edges_multiple_orientations(
    angle_deg: float, subpixel_offset: float
) -> None:
    """Verify sub-pixel localization on horizontal, vertical, diagonal, and slanted edges."""
    theta = math.radians(angle_deg)
    nx, ny = math.cos(theta), math.sin(theta)
    gt_pt = Point2D(128.0 + subpixel_offset * nx, 128.0 + subpixel_offset * ny)

    img = generate_synthetic_linear_edge_image(
        256,
        256,
        edge_point=gt_pt,
        normal_angle_deg=angle_deg,
        low_intensity=30.0,
        high_intensity=225.0,
        blur_sigma_px=1.0,
    )
    raw_copy = img.copy()

    # Simulate user clicking 2.1 pixels away from the true sub-pixel edge
    clicked = Point2D(gt_pt.x - 2.1 * nx, gt_pt.y - 2.1 * ny)
    engine = EdgeDetectionEngine()
    cfg = EdgeSnapConfig(
        enabled=True,
        operator=GradientOperator.SCHARR,
        search_radius_px=5,
        subpixel_interpolation=True,
        min_confidence=0.55,
    )
    res = engine.snap_point(img, clicked, config=cfg)

    # Verify source image was never modified
    assert np.array_equal(img, raw_copy)
    assert res.status == EdgeSnapStatus.SUCCESS
    assert res.confidence >= 0.65

    # Perpendicular localization error to the true line must be < 0.12 px (vs 2.10 px manual click error)
    perp_err = abs((res.refined_point.x - gt_pt.x) * nx + (res.refined_point.y - gt_pt.y) * ny)
    assert perp_err < 0.12


def test_synthetic_circular_boundary_and_tool_awareness() -> None:
    """Verify sub-pixel refinement on a circular boundary and CIRCLE_CENTER point-index awareness."""
    center = Point2D(128.25, 127.75)
    true_radius = 60.38
    img = generate_synthetic_circular_edge_image(
        256,
        256,
        center=center,
        radius_px=true_radius,
        blur_sigma_px=1.0,
    )
    engine = EdgeDetectionEngine()
    cfg = EdgeSnapConfig(enabled=True, search_radius_px=5, min_confidence=0.55)

    # Point 0 of CIRCLE_CENTER is the circle center (not an edge boundary) -> skipped
    assert is_point_snap_applicable(MeasurementToolType.CIRCLE_CENTER, 0) is False
    assert is_point_snap_applicable(MeasurementToolType.CIRCLE_CENTER, 1) is True

    res_center = engine.snap_point(
        img,
        center,
        config=cfg,
        tool=MeasurementToolType.CIRCLE_CENTER,
        prior_points=[],
    )
    assert res_center.status == EdgeSnapStatus.NO_EDGE_FOUND
    assert res_center.refined_point == center

    # Point 1 of CIRCLE_CENTER is on the circumference at 35° (user clicks 1.8 px outside true radius)
    ang = math.radians(35.0)
    clicked_circum = Point2D(
        center.x + (true_radius + 1.8) * math.cos(ang),
        center.y + (true_radius + 1.8) * math.sin(ang),
    )
    res_circum = engine.snap_point(
        img,
        clicked_circum,
        config=cfg,
        tool=MeasurementToolType.CIRCLE_CENTER,
        prior_points=[center],
    )
    assert res_circum.status == EdgeSnapStatus.SUCCESS
    refined_radius = center.distance_to(res_circum.refined_point)
    assert abs(refined_radius - true_radius) < 0.15


def test_blurred_noisy_uneven_illumination_and_grayscale_rgb_inputs() -> None:
    """Verify robustness under blur, noise, uneven illumination, and grayscale/RGB inputs."""
    gt_pt = Point2D(100.34, 100.0)
    img_gray = generate_synthetic_linear_edge_image(
        200,
        200,
        edge_point=gt_pt,
        normal_angle_deg=0.0,
        blur_sigma_px=1.6,
        noise_std=4.5,
        illumination_gradient=25.0,
        channels=1,
    )
    engine = EdgeDetectionEngine()
    cfg_sobel = EdgeSnapConfig(
        enabled=True,
        operator=GradientOperator.SOBEL,
        search_radius_px=6,
        min_confidence=0.50,
    )
    res_gray = engine.snap_point(img_gray, Point2D(98.5, 100.0), config=cfg_sobel)
    assert res_gray.status == EdgeSnapStatus.SUCCESS
    assert abs(res_gray.refined_point.x - gt_pt.x) < 0.20

    # RGB 3-channel input
    img_rgb = np.stack([img_gray, img_gray, img_gray], axis=-1)
    res_rgb = engine.snap_point(
        img_rgb,
        Point2D(98.5, 100.0),
        config=cfg_sobel,
        input_color_order="RGB",
    )
    assert res_rgb.status == EdgeSnapStatus.SUCCESS
    assert res_rgb.refined_point.x == pytest.approx(res_gray.refined_point.x, abs=1e-6)


def test_low_contrast_and_multiple_competing_edges_preserve_original_point() -> None:
    """Verify low-contrast regions and ambiguous twin edges do not silently replace original coordinates."""
    engine = EdgeDetectionEngine()
    cfg = EdgeSnapConfig(enabled=True, search_radius_px=6, min_confidence=0.60)

    # 1. Flat / ultra-low-contrast image -> NO_EDGE_FOUND, original point preserved
    flat_img = np.full((128, 128, 3), 120, dtype=np.uint8)
    click_pt = Point2D(64.125, 64.875)
    res_flat = engine.snap_point(flat_img, click_pt, config=cfg)
    assert res_flat.status == EdgeSnapStatus.NO_EDGE_FOUND
    assert res_flat.refined_point == click_pt

    # 2. Equidistant click between two identical parallel edges separated by 6 px -> MULTIPLE_CANDIDATES
    double_img = generate_synthetic_double_edge_image(
        200,
        200,
        center_x=100.0,
        separation_px=6.0,
    )
    mid_click = Point2D(100.0, 100.0)
    res_double = engine.snap_point(double_img, mid_click, config=cfg)
    assert res_double.status == EdgeSnapStatus.MULTIPLE_CANDIDATES
    assert res_double.refined_point == mid_click


# ======================================================================
# 3. Coordinate Transformation Invariance Tests (Section 13.3)
# ======================================================================


def test_zoom_pan_viewport_size_and_crop_coordinate_invariance(tmp_path: Path) -> None:
    """
    Verify Section 8 & 13.3:
    Selecting the same physical edge under 100%, 200%, 500% zoom, different pan offsets,
    different viewport sizes, and cropped image states yields consistent original image coordinates.
    """
    _get_qapp()
    cfg_mgr = ConfigurationManager(config_path=tmp_path / "coord_inv_cfg.json")
    win = MainWindow(config_manager=cfg_mgr)

    gt_x = 160.365
    img = generate_synthetic_linear_edge_image(
        320,
        240,
        edge_point=Point2D(gt_x, 120.0),
        normal_angle_deg=0.0,
    )
    img_path = tmp_path / "synthetic_edge.png"
    import cv2

    cv2.imwrite(str(img_path), img)
    win.image_manager.open_image(img_path)
    win.viewport.set_image(win.image_manager.active_image, fit=False)  # type: ignore[arg-type]

    # Enable measurement edge snapping with auto_accept=True
    win.right_toolbar.apply_edge_snap_config(
        EdgeSnapConfig(
            enabled=True,
            operator=GradientOperator.SCHARR,
            search_radius_px=5,
            subpixel_interpolation=True,
            min_confidence=0.55,
            preview_enabled=True,
            auto_accept=True,
        )
    )
    win.edge_snap_controller.on_ui_config_changed()
    win.measurement_controller.select_tool(MeasurementToolType.POINT)

    intended_img_click = Point2D(158.5, 120.0)
    refined_xs: list[float] = []

    view_configs = [
        (800, 600, 1.0, 0.0, 0.0),       # 100% zoom
        (1024, 768, 2.0, -80.0, 45.0),   # 200% zoom + pan
        (1280, 800, 5.0, -320.0, -190.0),  # 500% zoom + pan
    ]
    for vw, vh, zoom, px, py in view_configs:
        win.viewport.resize(vw, vh)
        win.viewport.transform.set_transform(zoom, px, py)
        vp_pt = win.viewport.transform.image_to_viewport(intended_img_click.x, intended_img_click.y)
        _send_left_click(win.viewport, vp_pt.x, vp_pt.y)
        latest = win.measurement_engine.records[-1]
        refined_xs.append(latest.points[0].x)
        assert abs(latest.points[0].x - gt_x) < 0.10

    # All zoom/pan configurations must produce the exact same refined coordinate
    assert max(refined_xs) - min(refined_xs) < 1e-6

    # Now crop the image by x_offset=40, y_offset=20 -> true edge in cropped image is at x = gt_x - 40 = 120.365
    win.image_manager.crop(40, 20, 240, 180)
    win.viewport.set_image(win.image_manager.active_image, fit=False)  # type: ignore[arg-type]
    win.viewport.transform.set_transform(2.0, 30.0, 20.0)
    vp_cropped = win.viewport.transform.image_to_viewport(158.5 - 40.0, 100.0)
    _send_left_click(win.viewport, vp_cropped.x, vp_cropped.y)
    cropped_rec = win.measurement_engine.records[-1]
    assert abs(cropped_rec.points[0].x - (gt_x - 40.0)) < 0.10
    win.close()


# ======================================================================
# 4. Measurement, Calibration, Accept/Reject & Persistence Tests (Sections 7, 9, 10, 11)
# ======================================================================


def test_interactive_accept_reject_workflow_and_sqlite_persistence(tmp_path: Path) -> None:
    """
    Verify:
    - Preview mode (`auto_accept=False`): clicking a point shows pending preview;
      Accept commits refined coordinate, Reject commits original coordinate.
    - Full provenance (`original_x/y`, `refined_x/y`, `snapping_enabled`, `snapping_accepted`,
      `snapping_confidence`, `algorithm`, `algorithm_version`) is persisted in SQLite and Undo/Redo.
    - Historical measurements created before enabling snapping remain untouched.
    """
    _get_qapp()
    cfg_mgr = ConfigurationManager(config_path=tmp_path / "accept_reject_cfg.json")
    win = MainWindow(config_manager=cfg_mgr)

    # Create a historical measurement with snapping OFF
    win.measurement_controller.select_tool(MeasurementToolType.POINT)
    win.viewport.transform.set_transform(1.0, 0.0, 0.0)
    _send_left_click(win.viewport, 50.0, 50.0)
    hist_rec = win.measurement_engine.records[0]
    assert hist_rec.points[0] == Point2D(50.0, 50.0)
    assert "edge_snapping" not in hist_rec.parameters

    # Load synthetic vertical edge at x = 140.38
    gt_x = 140.38
    img = generate_synthetic_linear_edge_image(
        300,
        200,
        edge_point=Point2D(gt_x, 100.0),
        normal_angle_deg=0.0,
    )
    import cv2

    img_path = tmp_path / "snap_persist.png"
    cv2.imwrite(str(img_path), img)
    win.image_manager.open_image(img_path)
    win.viewport.set_image(img, fit=False)
    win.viewport.transform.set_transform(1.0, 0.0, 0.0)

    # Enable measurement snapping with auto_accept=False (interactive preview mode)
    win.right_toolbar.apply_edge_snap_config(
        EdgeSnapConfig(
            enabled=True,
            search_radius_px=5,
            min_confidence=0.55,
            preview_enabled=True,
            auto_accept=False,
        )
    )
    win.edge_snap_controller.on_ui_config_changed()

    # 1. Click near edge at x=138.0 -> enters Pending Snap Preview, not yet added to MeasurementEngine
    _send_left_click(win.viewport, 138.0, 80.0)
    assert win.viewport.has_pending_edge_snap is True
    assert len(win.measurement_engine.records) == 1
    win.viewport.repaint()

    # Click Accept Snap -> commits refined sub-pixel coordinate
    win.right_toolbar.btn_accept_snap.click()
    assert win.viewport.has_pending_edge_snap is False
    assert len(win.measurement_engine.records) == 2
    accepted_rec = win.measurement_engine.records[1]
    assert abs(accepted_rec.points[0].x - gt_x) < 0.10
    snap_meta = accepted_rec.parameters["edge_snapping"]
    assert snap_meta["snapping_enabled"] is True
    assert snap_meta["algorithm_version"] == EDGE_SNAP_ALGORITHM_VERSION
    pt_meta = snap_meta["points"][0]
    assert pt_meta["original_x"] == pytest.approx(138.0)
    assert abs(pt_meta["refined_x"] - gt_x) < 0.10
    assert pt_meta["snapping_accepted"] is True
    assert pt_meta["snapping_confidence"] >= 0.55

    # 2. Click near edge at x=139.0 -> then click Reject ("Keep Original")
    _send_left_click(win.viewport, 139.0, 120.0)
    assert win.viewport.has_pending_edge_snap is True
    win.right_toolbar.btn_reject_snap.click()
    assert len(win.measurement_engine.records) == 3
    rejected_rec = win.measurement_engine.records[2]
    assert rejected_rec.points[0].x == pytest.approx(139.0)
    rej_meta = rejected_rec.parameters["edge_snapping"]["points"][0]
    assert rej_meta["snapping_accepted"] is False
    assert rej_meta["original_x"] == pytest.approx(139.0)

    # Historical measurement 0 is completely unchanged
    assert win.measurement_engine.records[0].points[0] == Point2D(50.0, 50.0)

    # 3. Verify Undo / Redo preserves snapping metadata
    win.measurement_controller.undo()
    assert len(win.measurement_engine.records) == 2
    win.measurement_controller.redo()
    assert len(win.measurement_engine.records) == 3
    assert "edge_snapping" in win.measurement_engine.records[1].parameters

    # 4. Verify SQLite Project save/load round-trip preserves snapping metadata
    db_mgr = DatabaseSessionManager(db_path=tmp_path / "snap_proj.db")
    proj_repo = ProjectRepository(db_mgr)
    proj = proj_repo.create_project("Edge Snap Project")
    proj_repo.save_workspace_to_project(
        proj.project_id,
        image_metadata=win.image_manager.metadata,
        measurements=list(win.measurement_engine.records),
    )
    loaded = proj_repo.load_project_snapshot(proj.project_id)
    assert len(loaded.measurements) == 3
    loaded_meta = loaded.measurements[1].parameters["edge_snapping"]["points"][0]
    assert loaded_meta["original_x"] == pytest.approx(138.0)
    assert abs(loaded_meta["refined_x"] - gt_x) < 0.10
    assert loaded_meta["snapping_accepted"] is True

    db_mgr.close()
    win.close()


def test_independent_calibration_edge_snapping(tmp_path: Path) -> None:
    """
    Verify Section 10:
    - Calibration snapping is independently configurable from measurement snapping.
    - Refines manual 2-point calibration endpoints when enabled and accepted.
    - Uses existing CalibrationEngine for physical scale math without unexpected revalidation.
    """
    _get_qapp()
    cfg_mgr = ConfigurationManager(config_path=tmp_path / "cal_snap_cfg.json")
    win = MainWindow(config_manager=cfg_mgr)

    # Create synthetic vertical stripe with edges at x = 80.25 and x = 180.75 (true span = 100.50 px)
    img = generate_synthetic_double_edge_image(
        300,
        200,
        center_x=130.50,
        separation_px=100.50,
    )
    win.viewport.set_image(img, fit=False)
    win.viewport.transform.set_transform(1.0, 0.0, 0.0)

    # Keep Measurement snapping OFF, enable Calibration snapping ON with auto_accept=True
    win.right_toolbar.apply_edge_snap_config(
        EdgeSnapConfig(
            enabled=False,
            search_radius_px=5,
            min_confidence=0.55,
            preview_enabled=True,
            auto_accept=True,
        ),
        calibration_enabled=True,
    )
    win.edge_snap_controller.on_ui_config_changed()
    assert win.edge_snap_controller.measurement_config.enabled is False
    assert win.edge_snap_controller.calibration_config.enabled is True

    # Activate manual calibration line tool and click near x=79.0 and x=182.0 (raw span = 103.0 px)
    win.calibration_controller.start_reference_line_drawing()
    _send_left_click(win.viewport, 79.0, 100.0)
    _send_left_click(win.viewport, 182.0, 100.0)

    # Measured pixels spinbox must reflect the refined span (~100.50 px), not the raw 103.0 px click span
    measured_px = win.right_toolbar.spn_pixel_dist.value()
    assert abs(measured_px - 100.50) < 0.25

    win.right_toolbar.txt_cal_name.setText("SubPixel Calibrated 1mm")
    win.right_toolbar.spn_ref_len.setValue(1.0)
    prof = win.calibration_controller.save_manual_calibration_from_ui()
    assert prof is not None
    assert "edge_snapping" in prof.reference_dimensions
    assert len(prof.reference_dimensions["edge_snapping"]) == 2
    assert prof.reference_dimensions["edge_snapping"][0]["original_x"] == pytest.approx(79.0)
    assert prof.reference_dimensions["edge_snapping"][0]["snapping_accepted"] is True
    win.close()


# ======================================================================
# 5. Synthetic Validation Benchmark (Section 14)
# ======================================================================


def test_subpixel_validation_benchmark_demonstrates_accuracy_improvement() -> None:
    """Run the Section 14 validation benchmark and verify sub-pixel MAE & RMSE improvement."""
    summaries, records = run_validation_benchmark()
    assert len(summaries) == 7
    assert len(records) == 42

    for s in summaries:
        assert s.success_rate >= 0.80, f"Low success rate in {s.scenario}: {s.success_rate}"
        assert s.refined_mae_px < s.original_mae_px, f"No MAE improvement in {s.scenario}"
        assert s.refined_rmse_px < s.original_rmse_px, f"No RMSE improvement in {s.scenario}"
        assert s.refined_mae_px < 0.20, f"Refined MAE too high in {s.scenario}: {s.refined_mae_px:.4f} px"
        assert s.improvement_ratio > 8.0, f"Improvement ratio {s.improvement_ratio:.1f}x < 8x in {s.scenario}"


# ======================================================================
# 6. Vertex Dragging with Edge Snapping & Undo/Redo Tests (v1.1.1 Phase B)
# ======================================================================


def _drag_vertex_in_viewport(
    viewport_widget,
    start_vp_x: float,
    start_vp_y: float,
    end_vp_x: float,
    end_vp_y: float,
) -> None:
    p_start = QPointF(float(start_vp_x), float(start_vp_y))
    p_mid = QPointF(float(0.5 * (start_vp_x + end_vp_x)), float(0.5 * (start_vp_y + end_vp_y)))
    p_end = QPointF(float(end_vp_x), float(end_vp_y))

    viewport_widget.mousePressEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            p_start,
            p_start,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    viewport_widget.mouseMoveEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseMove,
            p_mid,
            p_mid,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    viewport_widget.mouseMoveEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseMove,
            p_end,
            p_end,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    viewport_widget.mouseReleaseEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            p_end,
            p_end,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )


def test_vertex_drag_edge_snapping_accept_reject_and_single_undo_redo(tmp_path: Path) -> None:
    """
    Verify v1.1.1 Phase B:
    - Dragging a vertex in SELECT mode with edge snapping enabled evaluates snapping on release.
    - Preview mode allows Accept (commits refined coordinate) and Reject (keeps dragged coordinate).
    - One drag operation produces exactly one logical undo entry; Undo restores pre-drag coordinate
      and Redo restores accepted post-drag coordinate.
    - Unrelated vertices, vertex count, and measurement ID are preserved.
    """
    _get_qapp()
    cfg_mgr = ConfigurationManager(config_path=tmp_path / "vertex_drag_cfg.json")
    win = MainWindow(config_manager=cfg_mgr)

    gt_x = 180.375
    img = generate_synthetic_linear_edge_image(
        320,
        240,
        edge_point=Point2D(gt_x, 120.0),
        normal_angle_deg=0.0,
    )
    win.viewport.set_image(img, fit=False)
    win.viewport.transform.set_transform(1.0, 0.0, 0.0)

    # Create a DISTANCE measurement with snapping OFF initially
    rec = win.measurement_engine.create_and_add(
        MeasurementToolType.DISTANCE,
        [Point2D(80.0, 120.0), Point2D(150.0, 120.0)],
    )
    orig_id = rec.measurement_id
    win.measurement_controller.refresh_views()
    win.measurement_controller.select_tool(MeasurementToolType.SELECT)

    # Enable edge snapping with interactive preview (auto_accept=False)
    win.right_toolbar.apply_edge_snap_config(
        EdgeSnapConfig(
            enabled=True,
            search_radius_px=5,
            min_confidence=0.55,
            preview_enabled=True,
            auto_accept=False,
        )
    )
    win.edge_snap_controller.on_ui_config_changed()

    # 1. Drag vertex 1 from (150, 120) to (178.5, 120.0) near the edge at 180.375
    undo_depth_before = len(win.measurement_engine._undo_stack)
    _drag_vertex_in_viewport(win.viewport, 150.0, 120.0, 178.5, 120.0)
    assert win.viewport.has_pending_edge_snap is True
    assert len(win.measurement_engine._undo_stack) == undo_depth_before + 1

    # Accept the pending vertex snap -> vertex 1 moves to ~180.375, vertex 0 stays (80, 120)
    win.right_toolbar.btn_accept_snap.click()
    assert win.viewport.has_pending_edge_snap is False
    assert len(win.measurement_engine._undo_stack) == undo_depth_before + 1
    assert rec.measurement_id == orig_id
    assert len(rec.points) == 2
    assert rec.points[0] == Point2D(80.0, 120.0)
    assert abs(rec.points[1].x - gt_x) < 0.10
    accepted_x = rec.points[1].x
    assert rec.parameters["edge_snapping"]["points"][0]["snapping_accepted"] is True

    # 2. Single Undo restores exact pre-drag (150.0, 120.0) and Redo restores accepted_x
    win.measurement_controller.undo()
    assert win.measurement_engine.get_record(orig_id).points[1].x == pytest.approx(150.0)
    win.measurement_controller.redo()
    assert win.measurement_engine.get_record(orig_id).points[1].x == pytest.approx(accepted_x)

    # 3. Consecutive vertex drag on vertex 0 -> Reject keeps raw dragged coordinate (92.0, 120.0)
    _drag_vertex_in_viewport(win.viewport, 80.0, 120.0, 92.0, 120.0)
    # (92, 120) is flat background -> NO_EDGE_FOUND, still enters preview or preserves raw
    if win.viewport.has_pending_edge_snap:
        win.right_toolbar.btn_reject_snap.click()
    assert win.measurement_engine.get_record(orig_id).points[0].x == pytest.approx(92.0)
    assert abs(win.measurement_engine.get_record(orig_id).points[1].x - gt_x) < 0.10
    win.close()


def test_vertex_drag_snapping_zoom_pan_and_polygon_geometry_preservation(tmp_path: Path) -> None:
    """Verify vertex drag snapping under 200% zoom + pan and polygon orientation/vertex count preservation."""
    _get_qapp()
    cfg_mgr = ConfigurationManager(config_path=tmp_path / "vertex_zoom_cfg.json")
    win = MainWindow(config_manager=cfg_mgr)

    gt_x = 200.32
    img = generate_synthetic_linear_edge_image(
        320,
        240,
        edge_point=Point2D(gt_x, 120.0),
        normal_angle_deg=0.0,
    )
    win.viewport.set_image(img, fit=False)
    win.viewport.transform.set_transform(2.0, -40.0, 25.0)

    poly = win.measurement_engine.create_and_add(
        MeasurementToolType.POLYGON,
        [Point2D(100.0, 80.0), Point2D(190.0, 80.0), Point2D(190.0, 160.0), Point2D(100.0, 160.0)],
    )
    win.measurement_controller.refresh_views()
    win.measurement_controller.select_tool(MeasurementToolType.SELECT)

    win.right_toolbar.apply_edge_snap_config(
        EdgeSnapConfig(
            enabled=True,
            search_radius_px=5,
            min_confidence=0.55,
            preview_enabled=True,
            auto_accept=True,
        )
    )
    win.edge_snap_controller.on_ui_config_changed()

    start_vp = win.viewport.transform.image_to_viewport(190.0, 80.0)
    end_vp = win.viewport.transform.image_to_viewport(198.5, 80.0)
    _drag_vertex_in_viewport(win.viewport, start_vp.x, start_vp.y, end_vp.x, end_vp.y)

    assert len(poly.points) == 4
    assert abs(poly.points[1].x - gt_x) < 0.10
    assert poly.points[0] == Point2D(100.0, 80.0)
    assert poly.points[2] == Point2D(190.0, 160.0)
    assert poly.points[3] == Point2D(100.0, 160.0)

    # Verify SQLite persistence after vertex-drag editing
    db_mgr = DatabaseSessionManager(db_path=tmp_path / "drag_persist.db")
    proj_repo = ProjectRepository(db_mgr)
    proj = proj_repo.create_project("Drag Snap Persist")
    proj_repo.save_workspace_to_project(
        proj.project_id,
        image_metadata=None,
        measurements=list(win.measurement_engine.records),
    )
    loaded = proj_repo.load_project_snapshot(proj.project_id)
    assert abs(loaded.measurements[0].points[1].x - gt_x) < 0.10
    assert loaded.measurements[0].parameters["edge_snapping"]["points"][0]["snapping_accepted"] is True

    db_mgr.close()
    win.close()


def test_optional_live_hover_snap_preview_does_not_mutate_data(tmp_path: Path) -> None:
    """Verify optional throttled Live Hover Snap Preview evaluates local ROI without mutating buffers or measurements."""
    _get_qapp()
    cfg_mgr = ConfigurationManager(config_path=tmp_path / "hover_cfg.json")
    win = MainWindow(config_manager=cfg_mgr)

    gt_x = 160.35
    img = generate_synthetic_linear_edge_image(
        320,
        240,
        edge_point=Point2D(gt_x, 120.0),
        normal_angle_deg=0.0,
    )
    raw_before = img.copy()
    win.viewport.set_image(img, fit=False)
    win.viewport.transform.set_transform(1.0, 0.0, 0.0)
    win.measurement_controller.select_tool(MeasurementToolType.POINT)

    win.right_toolbar.apply_edge_snap_config(
        EdgeSnapConfig(
            enabled=True,
            search_radius_px=5,
            min_confidence=0.55,
            preview_enabled=True,
            auto_accept=False,
            hover_preview=True,
        )
    )
    win.edge_snap_controller.on_ui_config_changed()

    win.edge_snap_controller._on_viewport_cursor_hovered(Point2D(158.5, 120.0))
    win.edge_snap_controller._evaluate_hover_snap()

    assert win.viewport.edge_snap_preview_result is not None
    assert abs(win.viewport.edge_snap_preview_result.refined_point.x - gt_x) < 0.10
    assert len(win.measurement_engine.records) == 0
    assert np.array_equal(win.viewport.current_image_bgr, raw_before)
    win.close()
