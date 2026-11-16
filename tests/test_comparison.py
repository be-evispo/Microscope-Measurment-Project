"""Comprehensive unit and UI integration tests for Phase 7 — Image Comparison & Registration."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from core.comparison.image_alignment import AlignmentMethod, ImageAligner
from core.comparison.image_difference import (
    DifferenceVisualizationMode,
    ImageDifferenceEngine,
)
from core.comparison.image_overlay import ImageOverlayEngine
from features.comparison.comparison_controller import ComparisonDisplayMode
from ui.dialogs.comparison_dialog import ManualAlignmentDialog
from ui.main_window import MainWindow
from ui.viewport import generate_reference_reticle_image


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_cross_resolution_fit_and_non_mutation() -> None:
    ref = np.full((480, 640, 3), 40, dtype=np.uint8)
    comp = np.full((300, 400, 3), 180, dtype=np.uint8)
    ref_orig = ref.copy()
    comp_orig = comp.copy()

    fitted = ImageAligner.fit_to_reference_canvas(comp, 640, 480)
    assert fitted.shape == (480, 640, 3)
    assert np.array_equal(ref, ref_orig)
    assert np.array_equal(comp, comp_orig)


def test_manual_alignment_transform_reproducibility() -> None:
    ref = np.zeros((200, 300, 3), dtype=np.uint8)
    comp = np.zeros((200, 300, 3), dtype=np.uint8)
    comp[80:100, 100:120] = 255

    t1 = ImageAligner.create_manual_transform(
        dx=20.0, dy=15.0, rotation_deg=0.0, scale=1.0, ref_width=300, ref_height=200
    )
    t2 = ImageAligner.create_manual_transform(
        dx=20.0, dy=15.0, rotation_deg=0.0, scale=1.0, ref_width=300, ref_height=200
    )
    warped1 = ImageAligner.apply_alignment(ref, comp, t1)
    warped2 = ImageAligner.apply_alignment(ref, comp, t2)

    assert np.array_equal(warped1, warped2)
    # Original bright block at [80:100, 100:120] shifted by (+20, +15) -> [95:115, 120:140]
    assert int(np.mean(warped1[97:113, 122:138])) > 240
    assert int(np.mean(warped1[50:70, 50:70])) == 0


def test_orb_feature_alignment_recovers_rigid_shift() -> None:
    ref = generate_reference_reticle_image(800, 600)
    # Apply a known shift to create Comparison Image B
    forward_mat = ImageAligner.build_manual_matrix(
        dx=12.0, dy=-8.0, rotation_deg=1.5, scale=1.0, center_x=400.0, center_y=300.0
    )
    shifted_comp = cv2.warpAffine(
        ref,
        forward_mat,
        (800, 600),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(28, 28, 28),
    )

    transform = ImageAligner.compute_orb_alignment(ref, shifted_comp)
    assert transform.method == AlignmentMethod.FEATURE_ORB
    assert transform.inlier_count >= 10

    # Warping shifted_comp with the estimated transform should dramatically reduce pixel error vs unaligned
    diff_unaligned = ImageDifferenceEngine.compute_difference(ref, shifted_comp, threshold=25)
    diff_aligned = ImageDifferenceEngine.compute_difference(
        ref, shifted_comp, threshold=25, alignment=transform
    )
    assert diff_aligned.mean_abs_diff < diff_unaligned.mean_abs_diff
    assert diff_aligned.changed_pixel_count < diff_unaligned.changed_pixel_count


def test_overlay_engine_blend_weights_and_immutability() -> None:
    ref = np.full((120, 160, 3), 50, dtype=np.uint8)
    comp = np.full((120, 160, 3), 210, dtype=np.uint8)
    ref_copy = ref.copy()
    comp_copy = comp.copy()

    b0 = ImageOverlayEngine.blend(ref, comp, opacity=0.0)
    b50 = ImageOverlayEngine.blend(ref, comp, opacity=0.5)
    b100 = ImageOverlayEngine.blend(ref, comp, opacity=1.0)

    assert np.array_equal(b0, ref)
    assert np.array_equal(b100, comp)
    assert np.all(b50 == 130)
    assert np.array_equal(ref, ref_copy)
    assert np.array_equal(comp, comp_copy)


def test_difference_engine_modes_and_metrics() -> None:
    ref = np.full((100, 100, 3), 60, dtype=np.uint8)
    comp = ref.copy()

    zero_res = ImageDifferenceEngine.compute_difference(ref, comp, threshold=20)
    assert zero_res.changed_pixel_count == 0
    assert zero_res.changed_percentage == 0.0
    assert zero_res.mean_abs_diff == 0.0

    # Introduce a 10x10 defect patch (100 pixels = 1.0% of 10,000 pixels)
    comp[20:30, 40:50] = 200
    for mode in (
        DifferenceVisualizationMode.THRESHOLD_HIGHLIGHT,
        DifferenceVisualizationMode.HEATMAP,
        DifferenceVisualizationMode.ABSOLUTE_GRAY,
    ):
        res = ImageDifferenceEngine.compute_difference(
            ref, comp, threshold=30, mode=mode
        )
        assert res.visual_image.shape == (100, 100, 3)
        assert res.changed_pixel_count == 100
        assert abs(res.changed_percentage - 1.0) < 1e-6
        assert res.max_abs_diff == 140.0


def test_manual_alignment_dialog_preview_and_reset() -> None:
    _ensure_qapp()
    preview_log: list[tuple[float, float, float, float]] = []

    dlg = ManualAlignmentDialog(
        initial_dx=5.0,
        initial_dy=-3.0,
        initial_rotation_deg=1.25,
        initial_scale=1.02,
        on_preview_changed=lambda dx, dy, rot, sc: preview_log.append((dx, dy, rot, sc)),
    )
    assert dlg.values() == (5.0, -3.0, 1.25, 1.02)

    dlg.spn_dx.setValue(18.5)
    assert preview_log[-1][0] == 18.5

    dlg.reset_values()
    assert dlg.values() == (0.0, 0.0, 0.0, 1.0)
    assert preview_log[-1] == (0.0, 0.0, 0.0, 1.0)


def test_main_window_comparison_controller_end_to_end(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "config.json")
    win = MainWindow(config_manager=cfg)
    ctrl = win.comparison_controller

    orig_ref = win.viewport.current_image_bgr
    assert orig_ref is not None

    # 1. Load a cross-resolution Comparison Image B from disk
    comp_disk = np.full((400, 600, 3), 120, dtype=np.uint8)
    cv2.circle(comp_disk, (300, 200), 60, (20, 220, 40), -1)
    comp_path = tmp_path / "sample_b.png"
    cv2.imwrite(str(comp_path), comp_disk)

    assert ctrl.load_comparison_image(comp_path) is True
    assert ctrl.has_comparison_image
    assert ctrl.active_mode == ComparisonDisplayMode.OVERLAY
    assert win.viewport.is_comparison_active

    # 2. Switch to Side-by-Side, Difference, and Overlay modes and trigger viewport repaints
    ctrl.activate_side_by_side_mode()
    assert ctrl.active_mode == ComparisonDisplayMode.SIDE_BY_SIDE
    win.viewport.repaint()

    ctrl.activate_difference_mode()
    assert ctrl.active_mode == ComparisonDisplayMode.DIFFERENCE
    assert ctrl.last_difference_result is not None
    win.viewport.repaint()

    # 3. Generate synthetic Comparison Image B and test ORB + Manual alignment
    assert ctrl.generate_synthetic_comparison_image() is True
    orb_tf = ctrl.run_auto_orb_alignment()
    assert orb_tf.method == AlignmentMethod.FEATURE_ORB

    man_tf = ctrl.apply_manual_alignment(dx=-14.0, dy=9.0, rotation_deg=-2.0, scale=1.0)
    assert man_tf.method == AlignmentMethod.MANUAL

    ctrl.reset_alignment()
    assert ctrl.alignment.method == AlignmentMethod.UNALIGNED

    # 4. Exit comparison view and verify Reference Image A was never mutated
    ctrl.exit_comparison_mode()
    assert not win.viewport.is_comparison_active
    after_ref = win.viewport.current_image_bgr
    assert after_ref is not None
    assert np.array_equal(orig_ref, after_ref)
    win.close()
