"""Phase 6.10.6B.2 — Refinement Precision Hardening Tests.

Verifies that refining any single parameter through the Geometry Inspector
leaves all untouched parameters bit-for-bit unchanged (zero `.4f` display
rounding drift), preserves preview/Apply parity, prevents no-op Undo entries,
and preserves exact coordinates across Undo/Redo and SQLite persistence.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.geometry_overlay.geometry_models import (
    CircleGeometry,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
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


def _new_window(tmp_path: Path, name: str) -> tuple[MainWindow, ImageMetadata]:
    app = _app()
    win = MainWindow(config_manager=ConfigurationManager(config_path=tmp_path / name))
    img_path = tmp_path / "prec.png"
    img_path.write_bytes(b"png")
    meta = ImageMetadata(image_id=f"IMG-{name}", filename="prec.png", file_path=img_path, width=800, height=600)
    win.viewport.resize(600, 500)
    win.viewport.set_image(np.zeros((600, 800, 3), dtype=np.uint8), fit=True)
    win.geometry_controller.switch_active_image(meta, save_pending=False)
    win.show()
    win.left_toolbar.btn_geometry_inspector.click()
    app.processEvents()
    return win, meta


def _preview_and_apply(win: MainWindow) -> object:
    insp = win.geometry_inspector
    insp.btn_ref_preview.click()
    _app().processEvents()
    preview_geom = win.viewport.numeric_geometry_preview
    assert preview_geom is not None
    assert insp.btn_ref_apply.isEnabled() is True
    insp.btn_ref_apply.click()
    _app().processEvents()
    return preview_geom


def test_refinement_zero_drift_all_four_geometries_and_parity(tmp_path: Path) -> None:
    """Verify untouched parameters remain exact across Point, Line, Circle, and Rectangle."""
    win, meta = _new_window(tmp_path, "zero_drift.json")
    try:
        ctrl = win.geometry_controller
        insp = win.geometry_inspector

        # ---- 1. POINT ----
        orig_px, orig_py = 12.3456789123, 98.7654321987
        pt = ctrl.create_point(Point2D(orig_px, orig_py), label="P1", select=True)
        _app().processEvents()

        # No-op Preview & Apply must NOT create an Undo entry or drift coordinates
        depth_before = len(ctrl.manager._undo_stack)
        _preview_and_apply(win)
        assert len(ctrl.manager._undo_stack) == depth_before
        pt_noop = ctrl.get_geometry(pt.geometry_id)
        assert isinstance(pt_noop, PointGeometry)
        assert pt_noop.position.x == orig_px
        assert pt_noop.position.y == orig_py

        # Modify X only -> Y remains bit-for-bit identical
        insp.txt_ref_pt_x.setText("25.5")
        prev_pt = _preview_and_apply(win)
        assert isinstance(prev_pt, PointGeometry)
        pt_after_x = ctrl.get_geometry(pt.geometry_id)
        assert isinstance(pt_after_x, PointGeometry)
        assert pt_after_x.position == prev_pt.position
        assert pt_after_x.position.x == 25.5
        assert pt_after_x.position.y == orig_py

        # Modify Y only -> X remains bit-for-bit identical
        insp.txt_ref_pt_y.setText("44.25")
        prev_pt2 = _preview_and_apply(win)
        assert isinstance(prev_pt2, PointGeometry)
        pt_after_y = ctrl.get_geometry(pt.geometry_id)
        assert isinstance(pt_after_y, PointGeometry)
        assert pt_after_y.position == prev_pt2.position
        assert pt_after_y.position.x == 25.5
        assert pt_after_y.position.y == 44.25

        # ---- 2. LINE ----
        # Irrational length & angle (33.690067525979785 deg) that `.4f` would round to 33.6901
        lsx, lsy = 10.123456789, 20.987654321
        lex, ley = lsx + 60.0, lsy + 40.0
        orig_len = math.hypot(60.0, 40.0)
        orig_ang = math.degrees(math.atan2(40.0, 60.0))
        line = ctrl.create_line(Point2D(lsx, lsy), Point2D(lex, ley), label="L1", select=True)
        _app().processEvents()

        # Modify length only -> start exact, angle exact (no `.4f` rounding drift!)
        insp.txt_ref_line_length.setText("100.0")
        prev_line = _preview_and_apply(win)
        assert isinstance(prev_line, LineGeometry)
        l_len = ctrl.get_geometry(line.geometry_id)
        assert isinstance(l_len, LineGeometry)
        assert l_len.start == prev_line.start == Point2D(lsx, lsy)
        assert l_len.end == prev_line.end
        assert math.isclose(l_len.start.distance_to(l_len.end), 100.0, abs_tol=1e-12)
        new_ang = math.degrees(math.atan2(l_len.end.y - l_len.start.y, l_len.end.x - l_len.start.x))
        assert math.isclose(new_ang, orig_ang, abs_tol=1e-12)

        # Modify angle only -> start exact, length exact (100.0)
        insp.txt_ref_line_angle.setText("45.0")
        prev_line2 = _preview_and_apply(win)
        assert isinstance(prev_line2, LineGeometry)
        l_ang = ctrl.get_geometry(line.geometry_id)
        assert isinstance(l_ang, LineGeometry)
        assert l_ang.start == Point2D(lsx, lsy)
        assert l_ang.end == prev_line2.end
        assert math.isclose(l_ang.start.distance_to(l_ang.end), 100.0, abs_tol=1e-12)

        # Modify start X only -> start.y, length, and angle remain exact (end.y unchanged)
        before_end_y = l_ang.end.y
        insp.txt_ref_line_start_x.setText("30.0")
        prev_line3 = _preview_and_apply(win)
        assert isinstance(prev_line3, LineGeometry)
        l_sx = ctrl.get_geometry(line.geometry_id)
        assert isinstance(l_sx, LineGeometry)
        assert l_sx.start.x == 30.0
        assert l_sx.start.y == lsy
        assert l_sx.end.y == before_end_y
        assert math.isclose(l_sx.start.distance_to(l_sx.end), 100.0, abs_tol=1e-12)

        # ---- 3. CIRCLE ----
        ccx, ccy, crad = 150.123456789, 210.987654321, 33.333333333
        circle = ctrl.create_circle(Point2D(ccx, ccy), crad, label="C1", select=True)
        _app().processEvents()

        # Modify radius only -> center exact
        insp.txt_ref_circle_value.setText("50.0")
        prev_c = _preview_and_apply(win)
        assert isinstance(prev_c, CircleGeometry)
        c_rad = ctrl.get_geometry(circle.geometry_id)
        assert isinstance(c_rad, CircleGeometry)
        assert c_rad.center == prev_c.center == Point2D(ccx, ccy)
        assert c_rad.radius == prev_c.radius == 50.0

        # Modify center X only -> center.y exact, radius exact
        insp.txt_ref_circle_cx.setText("175.0")
        prev_c2 = _preview_and_apply(win)
        assert isinstance(prev_c2, CircleGeometry)
        c_cx = ctrl.get_geometry(circle.geometry_id)
        assert isinstance(c_cx, CircleGeometry)
        assert c_cx.center.x == 175.0
        assert c_cx.center.y == ccy
        assert c_cx.radius == 50.0

        # ---- 4. RECTANGLE ----
        rox, roy, rw, rh = 40.123456789, 55.987654321, 77.777777777, 44.444444444
        rect = ctrl.create_rectangle(Point2D(rox, roy), rw, rh, label="R1", select=True)
        _app().processEvents()

        # Modify width only -> origin exact, height exact
        insp.txt_ref_rect_width.setText("90.0")
        prev_r = _preview_and_apply(win)
        assert isinstance(prev_r, RectangleGeometry)
        r_w = ctrl.get_geometry(rect.geometry_id)
        assert isinstance(r_w, RectangleGeometry)
        assert r_w.origin == prev_r.origin == Point2D(rox, roy)
        assert r_w.width == 90.0
        assert r_w.height == rh

        # Modify height only -> origin exact, width exact
        insp.txt_ref_rect_height.setText("60.0")
        prev_r2 = _preview_and_apply(win)
        assert isinstance(prev_r2, RectangleGeometry)
        r_h = ctrl.get_geometry(rect.geometry_id)
        assert isinstance(r_h, RectangleGeometry)
        assert r_h.origin == Point2D(rox, roy)
        assert r_h.width == 90.0
        assert r_h.height == 60.0

        # Modify origin X only -> origin.y, width, and height exact
        insp.txt_ref_rect_ox.setText("80.0")
        prev_r3 = _preview_and_apply(win)
        assert isinstance(prev_r3, RectangleGeometry)
        r_ox = ctrl.get_geometry(rect.geometry_id)
        assert isinstance(r_ox, RectangleGeometry)
        assert r_ox.origin.x == 80.0
        assert r_ox.origin.y == roy
        assert r_ox.width == 90.0
        assert r_ox.height == 60.0

        # ---- Repeated Inspector open/close introduces zero drift ----
        for _ in range(3):
            win.left_toolbar.btn_geometry_inspector.click()
            _app().processEvents()
            win.left_toolbar.btn_geometry_inspector.click()
            _app().processEvents()
        r_still = ctrl.get_geometry(rect.geometry_id)
        assert isinstance(r_still, RectangleGeometry)
        assert r_still.origin == Point2D(80.0, roy)
        assert r_still.width == 90.0 and r_still.height == 60.0

        # ---- Undo / Redo restores exact pre- and post-refinement states ----
        assert ctrl.undo() is True
        r_undone = ctrl.get_geometry(rect.geometry_id)
        assert isinstance(r_undone, RectangleGeometry)
        assert r_undone.origin == Point2D(rox, roy)
        assert ctrl.redo() is True
        r_redone = ctrl.get_geometry(rect.geometry_id)
        assert isinstance(r_redone, RectangleGeometry)
        assert r_redone.origin == Point2D(80.0, roy)

        # ---- Save & reopen preserves exact stored coordinates ----
        assert ctrl.save_active_geometry() is True
        ctrl.switch_active_image(None, save_pending=False)
        ctrl.switch_active_image(meta, save_pending=False)
        r_reloaded = ctrl.get_geometry(rect.geometry_id)
        assert isinstance(r_reloaded, RectangleGeometry)
        assert r_reloaded.origin.x == 80.0
        assert r_reloaded.origin.y == roy
        assert r_reloaded.width == 90.0
        assert r_reloaded.height == 60.0
    finally:
        win.close()


def test_physical_unit_refinement_preserves_untouched_and_enforces_calibration(tmp_path: Path) -> None:
    """Physical-unit refinement preserves untouched axes bit-for-bit and rejects invalid/anisotropic."""
    win, _meta = _new_window(tmp_path, "phys_prec.json")
    try:
        ctrl = win.geometry_controller
        insp = win.geometry_inspector

        # Without valid calibration -> physical-unit refinement is rejected
        pt = ctrl.create_point(Point2D(11.111111111, 22.222222222), label="PPhys", select=True)
        _app().processEvents()
        _select_combo_by_data(insp.cmb_ref_unit, MeasurementUnit.MICROMETER)
        insp.txt_ref_pt_x.setText("50.0")
        insp.btn_ref_preview.click()
        _app().processEvents()
        assert insp.btn_ref_apply.isEnabled() is False
        assert not insp.lbl_ref_error.isHidden()

        # Activate isotropic calibration (0.5 um/px): refine X=50 um -> 100 px, Y untouched bit-for-bit
        iso_cal = CalibrationSnapshot(
            calibration_id="CAL-ISO-B2",
            version=1,
            scale_x_um_per_pixel=0.5,
            scale_y_um_per_pixel=0.5,
            calibration_status=CalibrationStatus.VALID.value,
        )
        win.calibration_engine._active_snapshot = iso_cal
        win.calibration_engine._status = CalibrationStatus.VALID
        win.calibration_controller.calibration_changed.emit(iso_cal, MeasurementUnit.MICROMETER)
        _app().processEvents()

        _select_combo_by_data(insp.cmb_ref_unit, MeasurementUnit.MICROMETER)
        insp.txt_ref_pt_x.setText("50.0")
        _preview_and_apply(win)
        pt_refined = ctrl.get_geometry(pt.geometry_id)
        assert isinstance(pt_refined, PointGeometry)
        assert math.isclose(pt_refined.position.x, 100.0, abs_tol=1e-12)
        assert pt_refined.position.y == 22.222222222  # exact, zero round-trip drift!

        # Activate anisotropic calibration -> physical-unit Circle refinement still rejected
        aniso_cal = CalibrationSnapshot(
            calibration_id="CAL-ANISO-B2",
            version=2,
            scale_x_um_per_pixel=0.5,
            scale_y_um_per_pixel=1.0,
            calibration_status=CalibrationStatus.VALID.value,
        )
        win.calibration_engine._active_snapshot = aniso_cal
        win.calibration_controller.calibration_changed.emit(aniso_cal, MeasurementUnit.MICROMETER)
        _app().processEvents()

        circle = ctrl.create_circle(Point2D(100.0, 100.0), 30.0, label="CAniso", select=True)
        _app().processEvents()
        _select_combo_by_data(insp.cmb_ref_unit, MeasurementUnit.MICROMETER)
        insp.txt_ref_circle_value.setText("25.0")
        insp.btn_ref_preview.click()
        _app().processEvents()
        assert insp.btn_ref_apply.isEnabled() is False
        assert not insp.lbl_ref_error.isHidden()
        assert ctrl.get_geometry(circle.geometry_id).radius == 30.0
    finally:
        win.close()
