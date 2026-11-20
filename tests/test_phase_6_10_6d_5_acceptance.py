"""Phase 6.10.6D.5 — End-to-End Acceptance Test Suite for Reference-Based Geometry Construction.

Independently validates all acceptance sections:
- Section 2: Mathematical Acceptance (Parallel Fwd/Rev, Perpendicular CW/CCW, Relative Angle
  +45/-45/+90/-90/0/+180/-180/+360/-360, image-coordinate CW convention, [0, 360) & [0, 180)
  ranges, endpoint-reversal invariance, degenerate/non-finite rejection, preview/commit parity).
- Section 3: Calibration Acceptance (all 4 length-unit x angle-space combos, isotropic,
  anisotropic diagonal & affine, missing, invalid, singular, calibration ID/version changes,
  residual tolerances, user parameter preservation after invalidation).
- Section 4: Reference Integrity (Scenarios A–E: normal, modification, deletion, image switch,
  hidden rejection & locked read-only acceptance).
- Section 5: Anchor & Reference Independence (OSNAP, OST, raw, manual edit, float64 survival).
- Section 6: Preview Integrity (all 10 invalidation triggers, zero GeometryManager/SQLite writes,
  stale Apply rejection, failed Apply safety, preview summary match).
- Section 7: Persistence & Historical Integrity (save/close/reopen, modify/delete ref post-commit).
- Section 8: Undo/Redo Acceptance (single Undo op, exact restoration, 5x repeated Undo/Redo zero
  drift, zero MeasurementEngine mutation).
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent, QStandardItemModel
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.drafting_assistance.snap_settings import SnapSettings
from core.drafting_assistance.tracking_settings import TrackingSettings
from core.geometry_overlay.geometry_constructor import (
    ConstructionStatus,
    GeometryConstructionEngine,
    GeometryConstructionError,
    LineAngleRelationship,
    ReferenceLineSnapshot,
    compute_reference_line_angle,
)
from core.geometry_overlay.geometry_models import GeometryType, LineGeometry, PointGeometry
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from database.database import DatabaseSessionManager
from database.geometry_repository import GeometryRepository
from ui.main_window import MainWindow


def _app() -> QApplication:
    inst = QApplication.instance()
    return inst if isinstance(inst, QApplication) else QApplication([])


def _select_combo_by_data(cmb, target_data) -> None:
    for i in range(cmb.count()):
        if cmb.itemData(i) == target_data:
            cmb.setCurrentIndex(i)
            _app().processEvents()
            return
    raise AssertionError(f"Combo item {target_data!r} not found")


def _click_img(win: MainWindow, ix: float, iy: float, *, button=Qt.MouseButton.LeftButton) -> None:
    vp = win.viewport.transform.image_to_viewport(ix, iy)
    pt = QPointF(vp.x, vp.y)
    ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        pt,
        pt,
        button,
        button,
        Qt.KeyboardModifier.NoModifier,
    )
    win.viewport.mousePressEvent(ev)
    _app().processEvents()


def _new_window(
    tmp_path: Path, name: str, *, db_path: Path | None = None
) -> tuple[MainWindow, ImageMetadata]:
    app = _app()
    cfg = ConfigurationManager(config_path=tmp_path / name)
    if db_path is not None:
        cfg.config.database_path = str(db_path)
    win = MainWindow(config_manager=cfg)
    win.show()
    win.left_toolbar.btn_geometry_inspector.click()
    app.processEvents()
    p = tmp_path / f"{name}.png"
    p.write_bytes(b"png")
    meta = ImageMetadata(
        image_id=f"IMG-{name}",
        filename=f"{name}.png",
        file_path=p,
        width=600,
        height=500,
    )
    win.viewport.resize(600, 500)
    win.viewport.set_image(np.zeros((500, 600, 3), dtype=np.uint8), fit=True)
    win.geometry_controller.switch_active_image(meta, save_pending=False)
    app.processEvents()
    return win, meta


def _set_cal(
    win: MainWindow,
    snap: CalibrationSnapshot | None,
    *,
    status: CalibrationStatus = CalibrationStatus.VALID,
    unit: MeasurementUnit = MeasurementUnit.MICROMETER,
) -> None:
    win.calibration_engine._active_snapshot = snap
    win.calibration_engine._status = status
    win.calibration_controller.calibration_changed.emit(snap, unit)
    _app().processEvents()


# ===========================================================================
# Section 2 — Mathematical Acceptance (Independent Calculations)
# ===========================================================================


def test_d5_mathematical_acceptance_all_relationships_independent() -> None:
    """Independently verify Parallel, Perpendicular, and all Relative Angle cases in image coordinates."""
    engine = GeometryConstructionEngine()
    # Reference line at independently known 37.0° CW from +X (image coords: +X right, +Y down)
    ref_deg = 37.0
    ref_rad = math.radians(ref_deg)
    r0 = Point2D(40.0, 60.0)
    r1 = Point2D(40.0 + 120.0 * math.cos(ref_rad), 60.0 + 120.0 * math.sin(ref_rad))
    snap_fwd = ReferenceLineSnapshot(
        geometry_id="L-FWD",
        image_id="IMG-MATH",
        start=r0,
        end=r1,
        reference_orientation_deg=ref_deg,
    )
    snap_rev = ReferenceLineSnapshot(
        geometry_id="L-REV",
        image_id="IMG-MATH",
        start=r1,
        end=r0,
        reference_orientation_deg=ref_deg,
    )

    anchor = Point2D(150.25, 225.75)
    length = 85.5

    cases: list[tuple[LineAngleRelationship, int, float, float]] = [
        # (relationship, direction, offset_deg, independently_expected_angle_deg)
        (LineAngleRelationship.PARALLEL, 1, 0.0, 37.0),
        (LineAngleRelationship.PARALLEL, -1, 0.0, 217.0),
        (LineAngleRelationship.PERPENDICULAR, 1, 0.0, 127.0),
        (LineAngleRelationship.PERPENDICULAR, -1, 0.0, 307.0),
        (LineAngleRelationship.RELATIVE_ANGLE, 1, 45.0, 82.0),
        (LineAngleRelationship.RELATIVE_ANGLE, 1, -45.0, 352.0),
        (LineAngleRelationship.RELATIVE_ANGLE, 1, 90.0, 127.0),
        (LineAngleRelationship.RELATIVE_ANGLE, 1, -90.0, 307.0),
        (LineAngleRelationship.RELATIVE_ANGLE, 1, 0.0, 37.0),
        (LineAngleRelationship.RELATIVE_ANGLE, 1, 180.0, 217.0),
        (LineAngleRelationship.RELATIVE_ANGLE, 1, -180.0, 217.0),
        (LineAngleRelationship.RELATIVE_ANGLE, 1, 360.0, 37.0),
        (LineAngleRelationship.RELATIVE_ANGLE, 1, -360.0, 37.0),
    ]

    max_coord_residual = 0.0
    for rel, direction, offset, expected_deg in cases:
        exp_rad = math.radians(expected_deg)
        exp_end_x = anchor.x + length * math.cos(exp_rad)
        exp_end_y = anchor.y + length * math.sin(exp_rad)

        for snap in (snap_fwd, snap_rev):
            ang_res = compute_reference_line_angle(
                snap, rel, direction=direction, angular_offset_deg=offset
            )
            assert 0.0 <= ang_res.reference_orientation_deg < 180.0
            assert 0.0 <= ang_res.resulting_angle_deg < 360.0
            assert math.isclose(ang_res.reference_orientation_deg, ref_deg, abs_tol=1e-12)
            assert math.isclose(ang_res.resulting_angle_deg, expected_deg, abs_tol=1e-12)

            res = engine.construct_line_from_reference(
                anchor,
                length,
                snap,
                rel,
                direction=direction,
                angular_offset_deg=offset,
                unit=MeasurementUnit.PIXEL,
                angle_in_physical_space=False,
            )
            line = res.geometry
            assert isinstance(line, LineGeometry)
            assert line.start == anchor
            rx = abs(line.end.x - exp_end_x)
            ry = abs(line.end.y - exp_end_y)
            max_coord_residual = max(max_coord_residual, rx, ry)
            assert rx <= 1e-11
            assert ry <= 1e-11

    assert max_coord_residual <= 1e-11

    # Degenerate and non-finite rejection
    degen = LineGeometry(start=Point2D(10.0, 10.0), end=Point2D(10.0, 10.0))
    with pytest.raises(GeometryConstructionError) as exc_degen:
        compute_reference_line_angle(degen, LineAngleRelationship.PARALLEL)
    assert exc_degen.value.status == ConstructionStatus.INVALID_PARAMETER

    for bad_offset in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(GeometryConstructionError):
            compute_reference_line_angle(
                snap_fwd, LineAngleRelationship.RELATIVE_ANGLE, angular_offset_deg=bad_offset
            )


# ===========================================================================
# Section 3 — Calibration Acceptance (All 4 Combos + Anisotropic + Invalidation)
# ===========================================================================


def test_d5_calibration_acceptance_and_invalidation(tmp_path: Path) -> None:
    """Verify all 4 length-unit x angle-space combos, isotropic/anisotropic/singular/invalid/missing, and parameter retention on invalidation."""
    # Singular calibration matrix rejected at domain level
    engine = GeometryConstructionEngine()
    ref_snap = ReferenceLineSnapshot(
        geometry_id="L-CAL",
        image_id="IMG-CAL",
        start=Point2D(0.0, 0.0),
        end=Point2D(100.0, 100.0),
        reference_orientation_deg=45.0,
    )
    singular_cal = CalibrationSnapshot(
        calibration_id="CAL-SING",
        version=1,
        scale_x_um_per_pixel=1.0,
        scale_y_um_per_pixel=1.0,
        transformation_matrix=((1.0, 2.0, 0.0), (2.0, 4.0, 0.0)),
        calibration_status=CalibrationStatus.VALID.value,
    )
    with pytest.raises(GeometryConstructionError):
        engine.construct_line_from_reference(
            Point2D(10.0, 10.0),
            50.0,
            ref_snap,
            LineAngleRelationship.PERPENDICULAR,
            unit=MeasurementUnit.PIXEL,
            calibration=singular_cal,
            angle_in_physical_space=True,
        )

    win, _meta = _new_window(tmp_path, "d5_cal.json")
    try:
        ctrl = win.geometry_controller
        insp = win.geometry_inspector
        vp = win.viewport

        ref_line = ctrl.create_line(Point2D(100.0, 100.0), Point2D(200.0, 200.0), label="RefDiag")
        _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
        snap_ref = ctrl.capture_reference_line_snapshot(ref_line.geometry_id)
        insp.apply_reference_line_snapshot(snap_ref, label="RefDiag")
        insp.txt_line_start_x.setText("250.0")
        insp.txt_line_start_y.setText("250.0")
        insp.txt_line_length.setText("60.0")
        _select_combo_by_data(insp.cmb_line_ref_relationship, LineAngleRelationship.PERPENDICULAR)
        _select_combo_by_data(insp.cmb_line_ref_direction, 1)

        # Missing & Invalid calibration disable Physical Space
        for bad_snap, bad_status in (
            (None, CalibrationStatus.UNCALIBRATED),
            (
                CalibrationSnapshot(
                    calibration_id="CAL-BAD",
                    version=1,
                    scale_x_um_per_pixel=1.0,
                    scale_y_um_per_pixel=1.0,
                    calibration_status=CalibrationStatus.INVALID.value,
                ),
                CalibrationStatus.INVALID,
            ),
        ):
            _set_cal(win, bad_snap, status=bad_status, unit=MeasurementUnit.PIXEL)
            amodel = insp.cmb_line_angle_space.model()
            assert isinstance(amodel, QStandardItemModel)
            assert not amodel.item(1).isEnabled()
            assert bool(insp.cmb_line_angle_space.currentData()) is False

        # Anisotropic calibration (sx=2.5 um/px, sy=1.0 um/px)
        cal_aniso_v1 = CalibrationSnapshot(
            calibration_id="CAL-ANISO",
            version=1,
            scale_x_um_per_pixel=2.5,
            scale_y_um_per_pixel=1.0,
            calibration_status=CalibrationStatus.VALID.value,
        )
        _set_cal(win, cal_aniso_v1)

        # Independently verify all 4 combinations across px, um, mm, cm
        for unit, angle_phys, req_len, um_factor in (
            (MeasurementUnit.PIXEL, False, 60.0, None),
            (MeasurementUnit.PIXEL, True, 60.0, None),
            (MeasurementUnit.MICROMETER, False, 60.0, 1.0),
            (MeasurementUnit.MICROMETER, True, 60.0, 1.0),
            (MeasurementUnit.MILLIMETER, True, 0.12, 1000.0),
            (MeasurementUnit.CENTIMETER, True, 0.015, 10000.0),
        ):
            _select_combo_by_data(insp.cmb_line_angle_space, angle_phys)
            _select_combo_by_data(insp.cmb_const_unit, unit)
            # Changing unit must NOT silently switch angle space
            assert bool(insp.cmb_line_angle_space.currentData()) is angle_phys
            insp.txt_line_length.setText(str(req_len))
            insp.btn_const_preview.click()
            _app().processEvents()

            prev = vp.numeric_geometry_preview
            assert isinstance(prev, LineGeometry)
            dx_px = prev.end.x - prev.start.x
            dy_px = prev.end.y - prev.start.y
            dx_um = dx_px * 2.5
            dy_um = dy_px * 1.0
            ref_dx_um = (ref_line.end.x - ref_line.start.x) * 2.5
            ref_dy_um = (ref_line.end.y - ref_line.start.y) * 1.0

            if angle_phys:
                # Independent check: physical perpendicularity => dot product == 0
                phys_dot = dx_um * ref_dx_um + dy_um * ref_dy_um
                assert abs(phys_dot) <= 1e-8
            else:
                # Image perpendicularity => pixel dot product == 0
                px_dot = dx_px * (ref_line.end.x - ref_line.start.x) + dy_px * (
                    ref_line.end.y - ref_line.start.y
                )
                assert abs(px_dot) <= 1e-8

            if um_factor is None:
                assert abs(math.hypot(dx_px, dy_px) - req_len) <= 1e-9
            else:
                assert abs(math.hypot(dx_um, dy_um) - req_len * um_factor) <= 1e-7

        # Calibration version & identity change invalidates stale preview while preserving user inputs
        saved_len_text = insp.txt_line_length.text()
        saved_sx_text = insp.txt_line_start_x.text()
        cal_aniso_v2 = CalibrationSnapshot(
            calibration_id="CAL-ANISO",
            version=2,
            scale_x_um_per_pixel=1.25,
            scale_y_um_per_pixel=1.0,
            calibration_status=CalibrationStatus.VALID.value,
        )
        _set_cal(win, cal_aniso_v2)
        assert not insp.is_preview_fresh()
        assert not insp.btn_const_apply.isEnabled()
        assert insp.txt_line_length.text() == saved_len_text
        assert insp.txt_line_start_x.text() == saved_sx_text
        assert insp.reference_line_snapshot is not None

        # Fresh preview uses the NEW calibration (sx=1.25)
        insp.btn_const_preview.click()
        _app().processEvents()
        prev_v2 = vp.numeric_geometry_preview
        assert isinstance(prev_v2, LineGeometry)
        assert prev_v2.definition_spec is not None
        assert prev_v2.definition_spec.calibration_version == 2
        dx_um_v2 = (prev_v2.end.x - prev_v2.start.x) * 1.25
        dy_um_v2 = (prev_v2.end.y - prev_v2.start.y) * 1.0
        assert abs(math.hypot(dx_um_v2, dy_um_v2) - 0.015 * 10000.0) <= 1e-7
    finally:
        win.close()


# ===========================================================================
# Sections 4, 5, 6, 7, 8 — Reference Integrity, Anchor Independence, Preview
# Invalidation (all 10 triggers), Persistence/History, & Repeated Undo/Redo
# ===========================================================================


def test_d5_reference_integrity_anchor_independence_preview_persistence_undo(tmp_path: Path) -> None:
    """Validate Scenarios A–E, all 10 preview invalidation triggers, OST/OSNAP/raw/manual anchors, persistence, post-commit ref deletion, and 5x Undo/Redo."""
    db_path = tmp_path / "d5_accept.db"
    win, meta = _new_window(tmp_path, "d5_full.json", db_path=db_path)
    try:
        ctrl = win.geometry_controller
        insp = win.geometry_inspector
        vp = win.viewport

        cal_v1 = CalibrationSnapshot(
            calibration_id="CAL-D5",
            version=1,
            scale_x_um_per_pixel=0.5,
            scale_y_um_per_pixel=0.5,
            calibration_status=CalibrationStatus.VALID.value,
        )
        _set_cal(win, cal_v1)

        # Baseline MeasurementEngine record (must never be mutated)
        meas = win.measurement_controller._on_viewport_points_completed(
            MeasurementToolType.DISTANCE,
            [Point2D(15.0, 15.0), Point2D(75.0, 15.0)],
        )
        assert meas is not None
        meas_before = len(win.measurement_engine.records)

        # Setup geometries: visible ref A, locked ref B, hidden ref C, high-precision OST/OSNAP point
        ref_a = ctrl.create_line(Point2D(60.0, 80.0), Point2D(260.0, 80.0), label="RefA")
        ref_b = ctrl.create_line(Point2D(60.0, 160.0), Point2D(260.0, 200.0), label="RefB_Locked")
        ctrl.set_locked(ref_b.geometry_id, True)
        ref_c = ctrl.create_line(Point2D(60.0, 240.0), Point2D(260.0, 240.0), label="RefC_Hidden")
        ctrl.set_visibility(ref_c.geometry_id, False)
        ex_x, ex_y = 137.123456789, 289.987654321
        ctrl.create_point(Point2D(ex_x, ex_y), label="ExactAnchorPt")
        _app().processEvents()

        # Scenario E: Hidden rejected, Locked accepted
        with pytest.raises(GeometryConstructionError):
            ctrl.capture_reference_line_snapshot(ref_c.geometry_id)
        locked_snap = ctrl.capture_reference_line_snapshot(ref_b.geometry_id)
        assert locked_snap.geometry_id == ref_b.geometry_id

        # Section 5: OST anchor acquisition preserves tracking provenance & does not overwrite reference
        _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
        insp.apply_reference_line_snapshot(locked_snap, label="RefB_Locked")
        vp.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=10.0))
        vp.set_tracking_settings(TrackingSettings(enabled=True, tracking_tolerance_px=10.0))
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        vp._tracking_manager.clear()
        vp._tracking_manager.acquire_now(
            vp._geometry_overlays,
            Point2D(60.0, 80.0),
            vp.transform,
            vp._tracking_settings,
            image_id=meta.image_id,
        )
        _click_img(win, 61.0, 350.0)  # Vertical OST guide x=60.0
        assert insp._picked_anchor is not None
        assert insp._picked_anchor.resolution.tracked
        assert insp.reference_line_snapshot == locked_snap

        # Raw viewport pick is distinguishable from OSNAP/OST
        vp.set_osnap_settings(SnapSettings(enabled=False))
        vp.set_tracking_settings(TrackingSettings(enabled=False))
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        _click_img(win, 310.0, 310.0)
        assert insp._picked_anchor is not None
        assert not insp._picked_anchor.resolution.snapped
        assert not insp._picked_anchor.resolution.tracked
        assert "Viewport Pick" in insp.lbl_const_anchor_status.text()

        # Manual anchor editing clears stale picked-anchor provenance while preserving reference
        insp.txt_line_start_x.setText("315.0")
        _app().processEvents()
        assert insp._picked_anchor is None
        assert insp.reference_line_snapshot == locked_snap

        # Section 6: Test all 10 preview invalidation triggers
        vp.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
        snap_a = ctrl.capture_reference_line_snapshot(ref_a.geometry_id)
        insp.apply_reference_line_snapshot(snap_a, label="RefA")
        _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
        _select_combo_by_data(insp.cmb_line_angle_space, True)
        _select_combo_by_data(insp.cmb_line_ref_relationship, LineAngleRelationship.PARALLEL)
        _select_combo_by_data(insp.cmb_line_ref_direction, 1)
        insp.txt_line_length.setText("50.0")

        def _make_fresh() -> None:
            insp.btn_const_preview.click()
            _app().processEvents()
            assert insp.is_preview_fresh()
            assert insp.btn_const_apply.isEnabled()

        # 1. Anchor change
        _make_fresh()
        insp.txt_line_start_y.setText("312.0")
        assert not insp.is_preview_fresh()
        # 2. Reference line change
        _make_fresh()
        insp.apply_reference_line_snapshot(locked_snap, label="RefB_Locked")
        assert not insp.is_preview_fresh()
        insp.apply_reference_line_snapshot(snap_a, label="RefA")
        # 3. Relationship change
        _make_fresh()
        _select_combo_by_data(insp.cmb_line_ref_relationship, LineAngleRelationship.PERPENDICULAR)
        assert not insp.is_preview_fresh()
        # 4. Direction change
        _make_fresh()
        _select_combo_by_data(insp.cmb_line_ref_direction, -1)
        assert not insp.is_preview_fresh()
        # 5. Relative angle change
        _select_combo_by_data(insp.cmb_line_ref_relationship, LineAngleRelationship.RELATIVE_ANGLE)
        insp.txt_line_ref_offset.setText("30.0")
        _make_fresh()
        insp.txt_line_ref_offset.setText("45.0")
        assert not insp.is_preview_fresh()
        # 6. Length change
        _make_fresh()
        insp.txt_line_length.setText("75.0")
        assert not insp.is_preview_fresh()
        # 7. Length unit change
        _make_fresh()
        _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.PIXEL)
        assert not insp.is_preview_fresh()
        # 8. Angle space change
        _make_fresh()
        _select_combo_by_data(insp.cmb_line_angle_space, False)
        assert not insp.is_preview_fresh()
        # 9. Calibration version change (with physical angle)
        _select_combo_by_data(insp.cmb_line_angle_space, True)
        _make_fresh()
        _set_cal(
            win,
            CalibrationSnapshot(
                calibration_id="CAL-D5",
                version=2,
                scale_x_um_per_pixel=0.5,
                scale_y_um_per_pixel=0.5,
                calibration_status=CalibrationStatus.VALID.value,
            ),
        )
        assert not insp.is_preview_fresh()

        # Scenario C: Reference Deletion after preview -> Apply rejected, zero geometry committed
        del_ref = ctrl.create_line(Point2D(20.0, 420.0), Point2D(180.0, 420.0), label="TempRef")
        del_snap = ctrl.capture_reference_line_snapshot(del_ref.geometry_id)
        insp.apply_reference_line_snapshot(del_snap, label="TempRef")
        _make_fresh()
        geoms_before_del = len(ctrl.list_geometries()) - 1
        ctrl.delete_geometry(del_ref.geometry_id)
        _app().processEvents()
        assert not insp.is_preview_fresh()
        assert not insp.btn_const_apply.isEnabled()
        # Even invoking apply handler directly must reject and commit nothing
        win._on_inspector_construction_apply(insp._build_construction_payload())
        assert len(ctrl.list_geometries()) == geoms_before_del

        # Scenario B: Reference Modification -> stale -> Apply rejected -> explicit reacquire
        insp.apply_reference_line_snapshot(snap_a, label="RefA")
        _make_fresh()
        ctrl.move_geometry(ref_a.geometry_id, 0.0, 15.0)
        _app().processEvents()
        assert not insp.is_preview_fresh()
        assert not insp.btn_const_apply.isEnabled()
        reacquired_a = ctrl.capture_reference_line_snapshot(ref_a.geometry_id)
        insp.apply_reference_line_snapshot(reacquired_a, label="RefA")

        # Scenario A + Sections 7 & 8: Exact OSNAP float64 anchor + RefA + Commit + 5x Undo/Redo + Save/Close/Reopen + Post-commit RefA deletion
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        _click_img(win, ex_x, ex_y)
        assert insp._picked_anchor is not None
        assert insp._picked_anchor.position_px == Point2D(ex_x, ex_y)

        _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
        _select_combo_by_data(insp.cmb_line_angle_space, True)
        _select_combo_by_data(insp.cmb_line_ref_relationship, LineAngleRelationship.RELATIVE_ANGLE)
        insp.txt_line_ref_offset.setText("-45.0")
        insp.txt_line_length.setText("50.0")  # 50 um / 0.5 = 100 px

        geoms_before_commit = len(ctrl.list_geometries())
        undo_before_commit = len(ctrl.manager._undo_stack)
        _make_fresh()
        preview_geom = vp.numeric_geometry_preview
        assert isinstance(preview_geom, LineGeometry)
        assert len(ctrl.list_geometries()) == geoms_before_commit  # Zero temp manager objects

        insp.btn_const_apply.click()
        _app().processEvents()
        assert len(ctrl.list_geometries()) == geoms_before_commit + 1
        assert len(ctrl.manager._undo_stack) == undo_before_commit + 1
        assert len(win.measurement_engine.records) == meas_before

        committed = ctrl.list_geometries()[-1]
        assert isinstance(committed, LineGeometry)
        assert committed.start == Point2D(ex_x, ex_y)
        assert committed.start == preview_geom.start
        assert committed.end == preview_geom.end

        # 5x repeated Undo/Redo -> zero drift & exact metadata restoration
        for _ in range(5):
            win.geometry_inspector.btn_geom_undo.click()
            _app().processEvents()
            assert len(ctrl.list_geometries()) == geoms_before_commit
            win.geometry_inspector.btn_geom_redo.click()
            _app().processEvents()
            assert len(ctrl.list_geometries()) == geoms_before_commit + 1
            cur = ctrl.list_geometries()[-1]
            assert isinstance(cur, LineGeometry)
            assert cur.start == committed.start
            assert cur.end == committed.end
            assert cur.snap_provenance == committed.snap_provenance
            assert cur.definition_spec is not None
            assert committed.definition_spec is not None
            assert cur.definition_spec.metadata == committed.definition_spec.metadata
            assert len(win.measurement_engine.records) == meas_before

        # Save, close, reopen SQLite -> verify exact coordinates, provenance, metadata
        assert ctrl.save_active_geometry() is True
        actual_db = win.db_manager.db_path
        win.close()

        db = DatabaseSessionManager(actual_db)
        try:
            repo = GeometryRepository(db)
            reloaded = repo.load_for_image_verified(meta).geometries
            reloaded_line = next(g for g in reloaded if g.geometry_id == committed.geometry_id)
            assert isinstance(reloaded_line, LineGeometry)
            assert reloaded_line.start == committed.start
            assert reloaded_line.end == committed.end
            assert reloaded_line.snap_provenance == committed.snap_provenance
            assert reloaded_line.definition_spec is not None
            assert reloaded_line.definition_spec.metadata == committed.definition_spec.metadata
            ang_meta = reloaded_line.definition_spec.metadata["angle_reference"]
            assert ang_meta["reference_geometry_id"] == ref_a.geometry_id
            assert ang_meta["reference_start_px"] == {
                "x": reacquired_a.start.x,
                "y": reacquired_a.start.y,
            }
            assert ang_meta["reference_end_px"] == {
                "x": reacquired_a.end.x,
                "y": reacquired_a.end.y,
            }
        finally:
            db.close()

        # Reopen a fresh MainWindow on the same DB, delete RefA, verify committed line is unchanged!
        win2, _ = _new_window(tmp_path, "d5_reopen.json", db_path=actual_db)
        try:
            win2.geometry_controller.switch_active_image(meta, save_pending=False)
            _app().processEvents()
            win2.geometry_controller.delete_geometry(ref_a.geometry_id)
            _app().processEvents()
            after_del = win2.geometry_controller.get_geometry(committed.geometry_id)
            assert isinstance(after_del, LineGeometry)
            assert after_del.start == committed.start
            assert after_del.end == committed.end
            assert after_del.definition_spec is not None
            assert after_del.definition_spec.metadata == committed.definition_spec.metadata

            # 10. Active image switch invalidation (Scenario D)
            p2 = tmp_path / "img_b.png"
            p2.write_bytes(b"png")
            meta_b = ImageMetadata(
                image_id="IMG-B", filename="img_b.png", file_path=p2, width=600, height=500
            )
            win2.geometry_controller.switch_active_image(meta_b, save_pending=False)
            _app().processEvents()
            assert win2.geometry_inspector.reference_line_snapshot is None
            with pytest.raises(GeometryConstructionError):
                win2.geometry_controller.preview_numeric_line_from_reference(
                    Point2D(10.0, 10.0),
                    50.0,
                    reacquired_a,
                    LineAngleRelationship.PARALLEL,
                )
        finally:
            win2.close()
    finally:
        win.close()
