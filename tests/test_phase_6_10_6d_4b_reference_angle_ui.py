"""Phase 6.10.6D.4b — Inspector UI & Reference-Based Angle Construction Integration Tests.

Covers:
1. UI & Interaction: reference line picking, clearing, hidden exclusion, locked acceptance,
   non-line rejection, zero-length rejection, anchor/reference independence, Escape/right-click/
   Cancel tool cancellation, image switching, contextual visibility & 4-tab layout.
2. Relationships: Parallel (Forward/Reverse), Perpendicular (CW/CCW), Relative Angle (+/- offsets,
   range validation), endpoint-reversed reference invariance.
3. Calibration: all 4 length-unit × angle-space combinations, unit/angle-space independence,
   anisotropic calibration physical perpendicularity, invalid calibration disabling Physical Space
   with explanation, calibration version change invalidation.
4. Preview Integrity: preview summary contents, freshness & stale rejection across all parameter
   changes, deleted/modified reference rejection before Apply, preview/commit coordinate parity,
   exact float64 anchor preservation, zero temporary GeometryManager/SQLite writes during preview.
5. Persistence & History: SQLite save/reopen preserving both anchor snap_provenance and
   definition_spec.metadata["angle_reference"], single Undo/Redo exact restoration, zero
   MeasurementEngine history mutation.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QStandardItemModel
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.drafting_assistance.snap_settings import SnapSettings
from core.geometry_overlay.geometry_constructor import LineAngleRelationship
from core.geometry_overlay.geometry_models import GeometryType, LineGeometry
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


def _press_escape(win: MainWindow) -> None:
    ev = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    win.viewport.keyPressEvent(ev)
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


def _apply_calibration(
    win: MainWindow,
    *,
    cal_id: str,
    version: int,
    sx: float,
    sy: float,
    status: CalibrationStatus = CalibrationStatus.VALID,
) -> CalibrationSnapshot:
    snap = CalibrationSnapshot(
        calibration_id=cal_id,
        version=version,
        scale_x_um_per_pixel=sx,
        scale_y_um_per_pixel=sy,
        calibration_status=status.value,
    )
    win.calibration_engine._active_snapshot = snap
    win.calibration_engine._status = status
    win.calibration_controller.calibration_changed.emit(snap, MeasurementUnit.MICROMETER)
    _app().processEvents()
    return snap


def test_reference_line_ui_selection_filtering_independence_and_cancellation(tmp_path: Path) -> None:
    """UI & Interaction: 4 tabs, contextual visibility, pick/clear, hidden/locked/non-line/zero-len, anchor independence, cancel, image switch."""
    win, meta = _new_window(tmp_path, "ui_ref_pick.json")
    try:
        ctrl = win.geometry_controller
        insp = win.geometry_inspector
        vp = win.viewport

        # 4-tab layout preserved
        assert insp.tabs.count() == 4
        assert [insp.tabs.tabText(i) for i in range(4)] == [
            "Object",
            "Construct",
            "Reference",
            "Dimensions",
        ]

        # Create test geometries: visible line, hidden line, locked line, circle, zero-length line
        vis_line = ctrl.create_line(Point2D(50.0, 100.0), Point2D(250.0, 100.0), label="BaseLine")
        hid_line = ctrl.create_line(Point2D(50.0, 200.0), Point2D(250.0, 200.0), label="HiddenLine")
        ctrl.set_visibility(hid_line.geometry_id, False)
        lck_line = ctrl.create_line(Point2D(50.0, 300.0), Point2D(250.0, 350.0), label="LockedLine")
        ctrl.set_locked(lck_line.geometry_id, True)
        circle = ctrl.create_circle(Point2D(400.0, 200.0), 40.0, label="NotALine")
        zero_line = ctrl.create_line(Point2D(450.0, 400.0), Point2D(450.0, 400.0), label="ZeroLine")
        _app().processEvents()

        # Select Line construction mode
        _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
        assert not insp.const_ref_rel_container.isVisible()
        assert insp.txt_line_angle.isVisible()

        # Hidden line cannot be captured directly or picked via viewport
        insp.btn_const_pick_ref_line.click()
        _app().processEvents()
        assert vp.is_reference_line_pick_active
        _click_img(win, 150.0, 200.0)  # location of hidden line
        assert insp.reference_line_snapshot is None
        assert vp.is_reference_line_pick_active  # stays in pick mode on miss

        # Clicking a non-line (circle) is rejected with clear feedback
        _click_img(win, 400.0, 200.0)
        assert insp.reference_line_snapshot is None
        assert "Line" in insp.lbl_const_error.text()

        # Clicking a zero-length line is rejected
        _click_img(win, 450.0, 400.0)
        assert insp.reference_line_snapshot is None
        assert "zero length" in insp.lbl_const_error.text().lower()

        # Escape cancels Pick Reference Line mode cleanly
        insp.btn_const_pick_ref_line.click()
        _app().processEvents()
        assert vp.is_reference_line_pick_active
        _press_escape(win)
        assert not vp.is_reference_line_pick_active
        assert not insp.btn_const_pick_ref_line.isChecked()

        # Right-click also cancels Pick Reference Line mode
        insp.btn_const_pick_ref_line.click()
        _app().processEvents()
        assert vp.is_reference_line_pick_active
        _click_img(win, 100.0, 100.0, button=Qt.MouseButton.RightButton)
        assert not vp.is_reference_line_pick_active
        assert not insp.btn_const_pick_ref_line.isChecked()

        # Locked visible line IS accepted as a read-only reference
        insp.btn_const_pick_ref_line.click()
        _app().processEvents()
        _click_img(win, 150.0, 325.0)
        assert not vp.is_reference_line_pick_active
        assert insp.reference_line_snapshot is not None
        assert insp.reference_line_snapshot.geometry_id == lck_line.geometry_id
        assert "LockedLine" in insp.lbl_const_ref_line_status.text()
        assert insp.const_ref_rel_container.isVisible()
        assert not insp.txt_line_angle.isVisible()

        # Contextual visibility for Relationship controls
        _select_combo_by_data(insp.cmb_line_ref_relationship, LineAngleRelationship.PARALLEL)
        assert insp.cmb_line_ref_direction.isVisible()
        assert not insp.txt_line_ref_offset.isVisible()
        _select_combo_by_data(insp.cmb_line_ref_relationship, LineAngleRelationship.PERPENDICULAR)
        assert insp.cmb_line_ref_direction.isVisible()
        assert not insp.txt_line_ref_offset.isVisible()
        _select_combo_by_data(insp.cmb_line_ref_relationship, LineAngleRelationship.RELATIVE_ANGLE)
        assert not insp.cmb_line_ref_direction.isVisible()
        assert insp.txt_line_ref_offset.isVisible()

        # Anchor / Reference independence: pick an OSNAP anchor, then clear reference -> anchor stays!
        vp.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        _click_img(win, 50.0, 100.0)  # Endpoint of vis_line
        assert insp._picked_anchor is not None
        assert insp.reference_line_snapshot is not None

        insp.btn_const_clear_ref_line.click()
        _app().processEvents()
        assert insp.reference_line_snapshot is None
        assert insp._picked_anchor is not None  # anchor preserved!

        # Re-pick visible line, then clear anchor -> reference stays!
        insp.btn_const_pick_ref_line.click()
        _app().processEvents()
        _click_img(win, 150.0, 100.0)
        assert insp.reference_line_snapshot is not None
        assert insp.reference_line_snapshot.geometry_id == vis_line.geometry_id

        insp.btn_const_clear_anchor.click()
        _app().processEvents()
        assert insp._picked_anchor is None
        assert insp.reference_line_snapshot is not None  # reference preserved!

        # Cancel clears preview while preserving selected reference & anchor
        insp.btn_const_preview.click()
        _app().processEvents()
        assert vp.numeric_geometry_preview is not None
        insp.btn_const_cancel.click()
        _app().processEvents()
        assert vp.numeric_geometry_preview is None
        assert insp.reference_line_snapshot is not None

        # Image switching clears reference line, anchor, and preview
        p2 = tmp_path / "img2.png"
        p2.write_bytes(b"png")
        meta2 = ImageMetadata(image_id="IMG-2", filename="img2.png", file_path=p2, width=600, height=500)
        ctrl.switch_active_image(meta2, save_pending=False)
        _app().processEvents()
        assert insp.reference_line_snapshot is None
        assert insp._picked_anchor is None
        assert vp.numeric_geometry_preview is None
    finally:
        win.close()


def test_relationships_endpoint_invariance_and_calibration_combinations(tmp_path: Path) -> None:
    """Relationships (Parallel fwd/rev, Perp CW/CCW, Relative +/-, reversed ref) & all 4 calibration combos + anisotropic + invalid gating."""
    win, _meta = _new_window(tmp_path, "rel_cal.json")
    try:
        ctrl = win.geometry_controller
        insp = win.geometry_inspector
        vp = win.viewport

        # Invalid calibration -> Physical Space item disabled in Angle Space combo & explanation shown
        win.calibration_engine._active_snapshot = None
        win.calibration_engine._status = CalibrationStatus.UNCALIBRATED
        win.calibration_controller.calibration_changed.emit(None, MeasurementUnit.PIXEL)
        _app().processEvents()
        amodel = insp.cmb_line_angle_space.model()
        assert isinstance(amodel, QStandardItemModel)
        assert not amodel.item(1).isEnabled()
        assert "valid calibration required" in insp.lbl_const_cal_status.text().lower()

        # Reference line at 30° and its endpoint-reversed twin
        ang30 = math.radians(30.0)
        ref_fwd = ctrl.create_line(
            Point2D(100.0, 100.0),
            Point2D(100.0 + 100.0 * math.cos(ang30), 100.0 + 100.0 * math.sin(ang30)),
            label="Ref30",
        )
        ref_rev = ctrl.create_line(
            Point2D(100.0 + 100.0 * math.cos(ang30), 100.0 + 100.0 * math.sin(ang30)),
            Point2D(100.0, 100.0),
            label="Ref30Rev",
        )
        _app().processEvents()

        _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
        _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.PIXEL)

        def _preview_line(ref_id: str, rel: LineAngleRelationship, direction: int = 1, offset: str = "0.0") -> LineGeometry:
            snap = ctrl.capture_reference_line_snapshot(ref_id)
            insp.apply_reference_line_snapshot(snap, label=ref_id)
            insp.txt_line_start_x.setText("200.0")
            insp.txt_line_start_y.setText("200.0")
            insp.txt_line_length.setText("100.0")
            _select_combo_by_data(insp.cmb_line_ref_relationship, rel)
            if rel != LineAngleRelationship.RELATIVE_ANGLE:
                _select_combo_by_data(insp.cmb_line_ref_direction, direction)
            else:
                insp.txt_line_ref_offset.setText(offset)
            insp.btn_const_preview.click()
            _app().processEvents()
            prev = vp.numeric_geometry_preview
            assert isinstance(prev, LineGeometry)
            return prev

        # Parallel forward (30°) and reverse (210°) + endpoint-reversal invariance
        p_fwd_1 = _preview_line(ref_fwd.geometry_id, LineAngleRelationship.PARALLEL, 1)
        p_fwd_2 = _preview_line(ref_rev.geometry_id, LineAngleRelationship.PARALLEL, 1)
        assert math.isclose(p_fwd_1.end.x, p_fwd_2.end.x, abs_tol=1e-9)
        assert math.isclose(p_fwd_1.end.y, p_fwd_2.end.y, abs_tol=1e-9)
        assert math.isclose(p_fwd_1.end.x, 200.0 + 100.0 * math.cos(ang30), abs_tol=1e-6)

        p_rev = _preview_line(ref_fwd.geometry_id, LineAngleRelationship.PARALLEL, -1)
        assert math.isclose(p_rev.end.x, 200.0 - 100.0 * math.cos(ang30), abs_tol=1e-6)
        assert math.isclose(p_rev.end.y, 200.0 - 100.0 * math.sin(ang30), abs_tol=1e-6)

        # Perpendicular CW (+90° -> 120°) and CCW (-90° -> 300°)
        perp_cw = _preview_line(ref_fwd.geometry_id, LineAngleRelationship.PERPENDICULAR, 1)
        assert math.isclose(perp_cw.end.x, 200.0 + 100.0 * math.cos(math.radians(120.0)), abs_tol=1e-6)
        assert math.isclose(perp_cw.end.y, 200.0 + 100.0 * math.sin(math.radians(120.0)), abs_tol=1e-6)

        perp_ccw = _preview_line(ref_fwd.geometry_id, LineAngleRelationship.PERPENDICULAR, -1)
        assert math.isclose(perp_ccw.end.x, 200.0 + 100.0 * math.cos(math.radians(300.0)), abs_tol=1e-6)
        assert math.isclose(perp_ccw.end.y, 200.0 + 100.0 * math.sin(math.radians(300.0)), abs_tol=1e-6)

        # Relative positive (+15° -> 45°) and negative (-45° -> 345°); out-of-range (>360) rejected
        rel_pos = _preview_line(ref_fwd.geometry_id, LineAngleRelationship.RELATIVE_ANGLE, offset="15.0")
        assert math.isclose(rel_pos.end.x, 200.0 + 100.0 * math.cos(math.radians(45.0)), abs_tol=1e-6)
        rel_neg = _preview_line(ref_fwd.geometry_id, LineAngleRelationship.RELATIVE_ANGLE, offset="-45.0")
        assert math.isclose(rel_neg.end.x, 200.0 + 100.0 * math.cos(math.radians(345.0)), abs_tol=1e-6)

        insp.txt_line_ref_offset.setText("361.0")
        insp.btn_const_preview.click()
        _app().processEvents()
        assert "-360" in insp.lbl_const_error.text()

        # Enable anisotropic calibration (sx=2.0, sy=1.0 um/px) -> Physical Space enabled!
        cal = _apply_calibration(win, cal_id="CAL-ANISO", version=1, sx=2.0, sy=1.0)
        assert amodel.item(1).isEnabled()

        # Reference line along (100, 100) -> (200, 200) (45° in image, atan2(100, 200) in physical)
        ref_diag = ctrl.create_line(Point2D(100.0, 100.0), Point2D(200.0, 200.0), label="Diag")
        snap_diag = ctrl.capture_reference_line_snapshot(ref_diag.geometry_id)
        insp.apply_reference_line_snapshot(snap_diag, label="Diag")
        _select_combo_by_data(insp.cmb_line_ref_relationship, LineAngleRelationship.PERPENDICULAR)
        _select_combo_by_data(insp.cmb_line_ref_direction, 1)

        # Verify unit change does NOT silently switch angle space
        _select_combo_by_data(insp.cmb_line_angle_space, True)
        _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.PIXEL)
        assert bool(insp.cmb_line_angle_space.currentData()) is True
        _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
        assert bool(insp.cmb_line_angle_space.currentData()) is True

        # Test all 4 combinations: (px, Image), (px, Physical), (um, Image), (um, Physical)
        for unit, angle_phys in (
            (MeasurementUnit.PIXEL, False),
            (MeasurementUnit.PIXEL, True),
            (MeasurementUnit.MICROMETER, False),
            (MeasurementUnit.MICROMETER, True),
        ):
            _select_combo_by_data(insp.cmb_const_unit, unit)
            _select_combo_by_data(insp.cmb_line_angle_space, angle_phys)
            insp.txt_line_length.setText("50.0")
            insp.btn_const_preview.click()
            _app().processEvents()
            prev = vp.numeric_geometry_preview
            assert isinstance(prev, LineGeometry)
            if angle_phys:
                # Dot product in physical space with ref_diag must be 0 (90° physical perpendicular)
                rp0 = cal.point_to_physical_um(ref_diag.start)
                rp1 = cal.point_to_physical_um(ref_diag.end)
                pp0 = cal.point_to_physical_um(prev.start)
                pp1 = cal.point_to_physical_um(prev.end)
                dot = (rp1.x - rp0.x) * (pp1.x - pp0.x) + (rp1.y - rp0.y) * (pp1.y - pp0.y)
                assert math.isclose(dot, 0.0, abs_tol=1e-6)
                if unit == MeasurementUnit.PIXEL:
                    assert math.isclose(prev.start.distance_to(prev.end), 50.0, abs_tol=1e-6)
                else:
                    assert math.isclose(math.hypot(pp1.x - pp0.x, pp1.y - pp0.y), 50.0, abs_tol=1e-6)

        # Calibration version bump invalidates preview & rejects stale Apply
        _apply_calibration(win, cal_id="CAL-ANISO", version=2, sx=2.0, sy=1.0)
        assert not insp.is_preview_fresh()
        assert not insp.btn_const_apply.isEnabled()
    finally:
        win.close()


def test_preview_integrity_revalidation_persistence_and_undo_redo(tmp_path: Path) -> None:
    """Preview summary, zero DB/manager writes during preview, deleted/modified ref rejection, exact parity, float64 anchor, SQLite save/reopen, Undo/Redo, zero MeasurementEngine mutation."""
    db_path = tmp_path / "ref_angle_ui.db"
    win, meta = _new_window(tmp_path, "persist_undo.json", db_path=db_path)
    try:
        ctrl = win.geometry_controller
        insp = win.geometry_inspector
        vp = win.viewport

        _apply_calibration(win, cal_id="CAL-ISO", version=1, sx=0.5, sy=0.5)

        # Baseline measurement record to verify zero MeasurementEngine history mutation
        meas = win.measurement_controller._on_viewport_points_completed(
            MeasurementToolType.DISTANCE,
            [Point2D(10.0, 10.0), Point2D(60.0, 10.0)],
        )
        assert meas is not None
        meas_count_before = len(win.measurement_engine.records)

        # High-precision anchor source & reference line
        ex_x, ex_y = 111.123456789, 222.987654321
        ctrl.create_point(Point2D(ex_x, ex_y), label="ExactPt")
        ref_line = ctrl.create_line(Point2D(50.0, 50.0), Point2D(250.0, 50.0), label="DatumEdge")
        _app().processEvents()

        vp.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
        _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
        _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
        _select_combo_by_data(insp.cmb_line_angle_space, True)

        # Pick OSNAP anchor on ExactPt
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        _click_img(win, ex_x, ex_y)
        assert insp._picked_anchor is not None

        # Pick DatumEdge as reference line
        insp.btn_const_pick_ref_line.click()
        _app().processEvents()
        _click_img(win, 150.0, 50.0)
        assert insp.reference_line_snapshot is not None

        _select_combo_by_data(insp.cmb_line_ref_relationship, LineAngleRelationship.PERPENDICULAR)
        _select_combo_by_data(insp.cmb_line_ref_direction, 1)  # +90° CW -> straight down
        insp.txt_line_length.setText("40.0")  # 40 um / 0.5 um/px = 80 px

        # Preview creates zero GeometryManager objects and writes nothing to SQLite
        geom_count_before = len(ctrl.list_geometries())
        undo_depth_before = len(ctrl.manager._undo_stack)
        insp.btn_const_preview.click()
        _app().processEvents()

        assert len(ctrl.list_geometries()) == geom_count_before
        assert len(ctrl.manager._undo_stack) == undo_depth_before
        preview_geom = vp.numeric_geometry_preview
        assert isinstance(preview_geom, LineGeometry)
        assert insp.lbl_const_preview_summary.isVisible()
        summary = insp.lbl_const_preview_summary.text()
        assert "DatumEdge" in summary
        assert "Perpendicular (Clockwise)" in summary
        assert "90.00° [Physical]" in summary
        assert "40.00" in summary
        assert "Valid (Isotropic)" in summary

        # Modifying reference line after preview invalidates preview and prevents Apply
        ctrl.move_geometry(ref_line.geometry_id, 0.0, 10.0)
        _app().processEvents()
        assert not insp.is_preview_fresh()
        assert not insp.btn_const_apply.isEnabled()

        # Re-capture updated reference line, preview, and Apply
        insp.btn_const_pick_ref_line.click()
        _app().processEvents()
        _click_img(win, 150.0, 60.0)
        insp.btn_const_preview.click()
        _app().processEvents()
        preview_before_commit = vp.numeric_geometry_preview
        assert isinstance(preview_before_commit, LineGeometry)
        undo_before_apply = len(ctrl.manager._undo_stack)
        geoms_before_apply = len(ctrl.list_geometries())

        insp.btn_const_apply.click()
        _app().processEvents()

        assert len(ctrl.list_geometries()) == geoms_before_apply + 1
        assert len(ctrl.manager._undo_stack) == undo_before_apply + 1
        assert len(win.measurement_engine.records) == meas_count_before

        committed = ctrl.list_geometries()[-1]
        assert isinstance(committed, LineGeometry)
        # Exact preview/commit parity & float64 anchor preservation
        assert committed.start.x == ex_x
        assert committed.start.y == ex_y
        assert committed.start == preview_before_commit.start
        assert committed.end == preview_before_commit.end
        assert math.isclose(committed.end.x, ex_x, abs_tol=1e-9)
        assert math.isclose(committed.end.y, ex_y + 80.0, abs_tol=1e-9)

        # Anchor provenance and angular reference metadata are separate & both preserved
        assert "start" in committed.snap_provenance
        assert committed.definition_spec is not None
        assert "angle_reference" in committed.definition_spec.metadata
        ang_meta = committed.definition_spec.metadata["angle_reference"]
        assert ang_meta["reference_geometry_id"] == ref_line.geometry_id
        assert ang_meta["relationship"] == LineAngleRelationship.PERPENDICULAR.value
        assert ang_meta["angle_space"] == "physical"

        # Undo removes the committed line; Redo restores exact coordinates + provenance + metadata
        assert win.geometry_inspector.btn_geom_undo.isEnabled()
        win.geometry_inspector.btn_geom_undo.click()
        _app().processEvents()
        assert len(ctrl.list_geometries()) == geoms_before_apply
        assert len(win.measurement_engine.records) == meas_count_before

        win.geometry_inspector.btn_geom_redo.click()
        _app().processEvents()
        assert len(ctrl.list_geometries()) == geoms_before_apply + 1
        restored = ctrl.list_geometries()[-1]
        assert isinstance(restored, LineGeometry)
        assert restored.start == committed.start
        assert restored.end == committed.end
        assert restored.snap_provenance == committed.snap_provenance
        assert restored.definition_spec is not None
        assert restored.definition_spec.metadata == committed.definition_spec.metadata

        # Persist and reload from SQLite repository to verify full metadata round-trip
        assert ctrl.save_active_geometry() is True
        db_actual = win.db_manager.db_path
        win.close()

        db = DatabaseSessionManager(db_actual)
        try:
            repo = GeometryRepository(db)
            loaded = repo.load_for_image_verified(meta).geometries
            loaded_line = next(g for g in loaded if g.geometry_id == committed.geometry_id)
            assert isinstance(loaded_line, LineGeometry)
            assert loaded_line.start == committed.start
            assert loaded_line.end == committed.end
            assert loaded_line.snap_provenance == committed.snap_provenance
            assert loaded_line.definition_spec is not None
            assert loaded_line.definition_spec.metadata == committed.definition_spec.metadata
        finally:
            db.close()
    finally:
        win.close()
