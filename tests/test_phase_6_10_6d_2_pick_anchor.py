"""Phase 6.10.6D.2 — Viewport Pick Anchor Integration Tests.

Covers all 22 required scenarios: OSNAP (endpoint, midpoint, center, intersection),
OST (guide, intersection), raw viewport pick, exact float64 coordinate preservation,
provenance integrity, manual edit clearing, calibration change preservation,
image switch clearing, all cancellation paths, measurement/geometry click isolation,
preview/commit parity, single Undo entry, and failed-acquisition safety.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.drafting_assistance.snap_settings import SnapSettings
from core.drafting_assistance.tracking_settings import TrackingSettings
from core.geometry_overlay.geometry_models import (
    CircleGeometry,
    GeometryInputMode,
    GeometryType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from ui.geometry_overlay_renderer import GeometryToolMode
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


def _click_img(win: MainWindow, ix: float, iy: float) -> None:
    vp = win.viewport.transform.image_to_viewport(ix, iy)
    pt = QPointF(vp.x, vp.y)
    ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        pt,
        pt,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    win.viewport.mousePressEvent(ev)
    _app().processEvents()


def _new_window(tmp_path: Path, name: str, *, load_image: bool = True) -> tuple[MainWindow, ImageMetadata | None]:
    app = _app()
    win = MainWindow(config_manager=ConfigurationManager(config_path=tmp_path / name))
    win.show()
    win.left_toolbar.btn_geometry_inspector.click()
    app.processEvents()
    meta: ImageMetadata | None = None
    if load_image:
        p = tmp_path / "anchor_img.png"
        p.write_bytes(b"png")
        meta = ImageMetadata(image_id=f"IMG-{name}", filename="anchor_img.png", file_path=p, width=600, height=500)
        win.viewport.resize(600, 500)
        win.viewport.set_image(np.zeros((500, 600, 3), dtype=np.uint8), fit=True)
        win.geometry_controller.switch_active_image(meta, save_pending=False)
        app.processEvents()
    return win, meta


def test_pick_anchor_osnap_ost_raw_exact_coords_and_provenance(tmp_path: Path) -> None:
    """Scenarios 1–10, 17–21: OSNAP (4 modes), OST (guide + intersection), raw pick, exact float64, provenance, manual edit, parity & Undo."""
    win, meta = _new_window(tmp_path, "pick_modes.json")
    try:
        ctrl = win.geometry_controller
        insp = win.geometry_inspector
        vp = win.viewport

        # High-precision reference geometries (irrational fractional coordinates)
        ex_x, ex_y = 111.123456789, 222.987654321
        ref_circle = ctrl.create_circle(Point2D(ex_x, ex_y), 40.0, label="RefCircle")
        ref_line_h = ctrl.create_line(Point2D(50.0, 100.0), Point2D(250.0, 100.0), label="RefLineH")
        ref_line_v = ctrl.create_line(Point2D(150.0, 20.0), Point2D(150.0, 180.0), label="RefLineV")
        # Endpoint=(50,100), Midpoint=(150,100), Intersection=(150,100), Circle Center=(ex_x, ex_y)
        ref_line_m = ctrl.create_line(Point2D(300.0, 60.0), Point2D(400.0, 60.0), label="RefLineM")  # Mid=(350,60)

        vp.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
        vp.set_tracking_settings(TrackingSettings(enabled=True, tracking_tolerance_px=10.0))

        # Baseline measurement record to verify Undo/Redo & click isolation
        meas = win.measurement_controller._on_viewport_points_completed(
            MeasurementToolType.DISTANCE,
            [Point2D(10.0, 10.0), Point2D(60.0, 10.0)],
        )
        assert meas is not None
        assert len(win.measurement_engine.records) == 1

        # 3 & 8 & 9 & 17–20. OSNAP Center acquisition -> Concentric Circle with EXACT float64 center
        _select_combo_by_data(insp.cmb_const_type, GeometryType.CIRCLE)
        _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.PIXEL)
        undo_before = len(ctrl.manager._undo_stack)
        geom_before = len(ctrl.list_geometries())

        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        assert vp.is_anchor_pick_active is True

        _click_img(win, ex_x + 1.5, ex_y - 1.2)
        # Pick click creates NO geometry, NO measurement, NO Undo entry
        assert vp.is_anchor_pick_active is False
        assert len(ctrl.list_geometries()) == geom_before
        assert len(win.measurement_engine.records) == 1
        assert len(ctrl.manager._undo_stack) == undo_before
        assert insp._picked_anchor is not None
        assert insp._picked_anchor.position_px == Point2D(ex_x, ex_y)
        assert "Center" in insp.lbl_const_anchor_status.text()

        insp.txt_circle_value.setText("25.0")
        insp.btn_const_preview.click()
        _app().processEvents()
        prev_circle = vp.numeric_geometry_preview
        assert isinstance(prev_circle, CircleGeometry)
        assert prev_circle.center == Point2D(ex_x, ex_y)
        assert len(ctrl.manager._undo_stack) == undo_before  # Preview pushes 0 Undo

        insp.btn_const_apply.click()
        _app().processEvents()
        assert len(ctrl.manager._undo_stack) == undo_before + 1  # Apply pushes 1 Undo
        concentric = [g for g in ctrl.list_geometries() if isinstance(g, CircleGeometry)][-1]
        assert concentric.center == prev_circle.center == Point2D(ex_x, ex_y)
        assert concentric.radius == 25.0
        assert concentric.definition_spec is not None
        assert concentric.definition_spec.input_mode == GeometryInputMode.HYBRID
        c_prov = concentric.snap_provenance.get("center", {})
        assert c_prov.get("source") == "osnap"
        assert c_prov.get("snap_mode") == "center"
        assert c_prov.get("geometry_id") == ref_circle.geometry_id

        # 21. Geometry Undo/Redo does NOT affect MeasurementEngine
        assert ctrl.undo() is True
        assert len(win.measurement_engine.records) == 1
        assert ctrl.redo() is True
        assert len(win.measurement_engine.records) == 1

        # 1. OSNAP Endpoint acquisition -> Line
        _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        _click_img(win, 51.0, 101.0)
        insp.txt_line_length.setText("80.0")
        insp.txt_line_angle.setText("0.0")
        insp.btn_const_preview.click()
        _app().processEvents()
        insp.btn_const_apply.click()
        _app().processEvents()
        ep_line = [g for g in ctrl.list_geometries() if isinstance(g, LineGeometry)][-1]
        assert ep_line.start == Point2D(50.0, 100.0)
        assert ep_line.snap_provenance.get("start", {}).get("snap_mode") == "endpoint"

        # 2. OSNAP Midpoint acquisition -> Point
        _select_combo_by_data(insp.cmb_const_type, GeometryType.POINT)
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        _click_img(win, 351.0, 61.0)
        insp.btn_const_preview.click()
        _app().processEvents()
        insp.btn_const_apply.click()
        _app().processEvents()
        mp_pt = [g for g in ctrl.list_geometries() if isinstance(g, PointGeometry)][-1]
        assert mp_pt.position == Point2D(350.0, 60.0)
        assert mp_pt.snap_provenance.get("source") == "osnap"
        assert mp_pt.snap_provenance.get("snap_mode") == "midpoint"
        assert mp_pt.snap_provenance.get("geometry_id") == ref_line_m.geometry_id

        # 4. OSNAP Intersection acquisition -> Rectangle
        _select_combo_by_data(insp.cmb_const_type, GeometryType.RECTANGLE)
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        _click_img(win, 151.0, 101.0)
        insp.txt_rect_width.setText("40.0")
        insp.txt_rect_height.setText("30.0")
        insp.btn_const_preview.click()
        _app().processEvents()
        insp.btn_const_apply.click()
        _app().processEvents()
        int_rect = [g for g in ctrl.list_geometries() if isinstance(g, RectangleGeometry)][-1]
        assert int_rect.origin == Point2D(150.0, 100.0)
        assert int_rect.snap_provenance.get("source") == "osnap"
        assert int_rect.snap_provenance.get("snap_mode") == "intersection"

        # 5. OST Guide acquisition
        _select_combo_by_data(insp.cmb_const_type, GeometryType.POINT)
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        img_id = meta.image_id if meta else ""
        vp._tracking_manager.clear()
        assert (
            vp._tracking_manager.acquire_now(
                vp._geometry_overlays, Point2D(50.0, 100.0), vp.transform, vp._tracking_settings, image_id=img_id
            )
            is not None
        )
        _click_img(win, 51.0, 320.0)  # Vertical guide x=50
        insp.btn_const_preview.click()
        _app().processEvents()
        insp.btn_const_apply.click()
        _app().processEvents()
        ost_g_pt = [g for g in ctrl.list_geometries() if isinstance(g, PointGeometry)][-1]
        assert ost_g_pt.position.x == 50.0
        assert ost_g_pt.snap_provenance.get("source") == "ost_guide"

        # 6. OST Intersection acquisition
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        vp._tracking_manager.clear()
        vp._tracking_manager.acquire_now(
            vp._geometry_overlays, Point2D(50.0, 100.0), vp.transform, vp._tracking_settings, image_id=img_id
        )
        vp._tracking_manager.acquire_now(
            vp._geometry_overlays, Point2D(300.0, 60.0), vp.transform, vp._tracking_settings, image_id=img_id
        )
        _click_img(win, 51.0, 61.0)  # OST intersection (50, 60)
        insp.btn_const_preview.click()
        _app().processEvents()
        insp.btn_const_apply.click()
        _app().processEvents()
        ost_i_pt = [g for g in ctrl.list_geometries() if isinstance(g, PointGeometry)][-1]
        assert ost_i_pt.position == Point2D(50.0, 60.0)
        assert ost_i_pt.snap_provenance.get("source") == "ost_intersection"

        # 7. Raw viewport acquisition (NOT labeled OSNAP or OST!)
        vp.set_osnap_settings(SnapSettings(enabled=False))
        vp.set_tracking_settings(TrackingSettings(enabled=False))
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        _click_img(win, 444.0, 333.0)
        insp.btn_const_preview.click()
        _app().processEvents()
        insp.btn_const_apply.click()
        _app().processEvents()
        raw_pt = [g for g in ctrl.list_geometries() if isinstance(g, PointGeometry)][-1]
        assert raw_pt.snap_provenance.get("source") == "raw_viewport_pick"
        assert raw_pt.snap_provenance.get("snapped") is False

        # 10. Manual anchor edit clears acquired context & provenance -> reverts to NUMERIC mode
        vp.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        _click_img(win, 51.0, 101.0)
        assert insp._picked_anchor is not None
        insp.txt_pt_x.setText("215.0")
        _app().processEvents()
        assert insp._picked_anchor is None
        assert insp.lbl_const_anchor_status.isHidden()
        insp.btn_const_preview.click()
        _app().processEvents()
        insp.btn_const_apply.click()
        _app().processEvents()
        manual_pt = [g for g in ctrl.list_geometries() if isinstance(g, PointGeometry)][-1]
        assert manual_pt.definition_spec is not None
        assert manual_pt.definition_spec.input_mode == GeometryInputMode.NUMERIC
        assert manual_pt.snap_provenance == {}
    finally:
        win.close()


def test_pick_anchor_lifecycle_calibration_image_switch_and_failure_safety(tmp_path: Path) -> None:
    """Scenarios 11–16, 22: Calibration change, image switch, Escape, Inspector close, tool switches, failed pick."""
    # 22. Failed acquisition when no image is loaded -> does not mutate state
    win_noimg, _ = _new_window(tmp_path, "no_img.json", load_image=False)
    try:
        win_noimg.viewport.clear_image()
        win_noimg.geometry_inspector.btn_const_pick_anchor.click()
        _app().processEvents()
        assert win_noimg.viewport.is_anchor_pick_active is False
        assert win_noimg.geometry_inspector.btn_const_pick_anchor.isChecked() is False
        assert len(win_noimg.geometry_controller.list_geometries()) == 0
    finally:
        win_noimg.close()

    win, meta1 = _new_window(tmp_path, "pick_life.json", load_image=True)
    try:
        ctrl = win.geometry_controller
        insp = win.geometry_inspector
        vp = win.viewport

        # 11. Calibration change preserves valid pixel anchor, invalidates stale preview
        _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
        _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.PIXEL)
        cal1 = CalibrationSnapshot(
            calibration_id="CAL-D2-1",
            version=1,
            scale_x_um_per_pixel=0.5,
            scale_y_um_per_pixel=0.5,
            calibration_status=CalibrationStatus.VALID.value,
        )
        win.calibration_engine._active_snapshot = cal1
        win.calibration_engine._status = CalibrationStatus.VALID
        win.calibration_controller.calibration_changed.emit(cal1, MeasurementUnit.MICROMETER)
        _app().processEvents()

        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        _click_img(win, 120.0, 140.0)
        assert insp._picked_anchor is not None
        picked_pos = insp._picked_anchor.position_px

        _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
        insp.txt_line_length.setText("50.0")
        insp.btn_const_preview.click()
        _app().processEvents()
        assert insp.btn_const_apply.isEnabled() is True

        # Change calibration -> pixel anchor MUST survive, stale preview MUST be invalidated
        cal2 = CalibrationSnapshot(
            calibration_id="CAL-D2-2",
            version=2,
            scale_x_um_per_pixel=1.0,
            scale_y_um_per_pixel=1.0,
            calibration_status=CalibrationStatus.VALID.value,
        )
        win.calibration_engine._active_snapshot = cal2
        win.calibration_controller.calibration_changed.emit(cal2, MeasurementUnit.MICROMETER)
        _app().processEvents()
        assert insp._picked_anchor is not None
        assert insp._picked_anchor.position_px == picked_pos
        assert insp.btn_const_apply.isEnabled() is False

        # 12. Image switch clears anchor context
        p2 = tmp_path / "img2.png"
        p2.write_bytes(b"png2")
        meta2 = ImageMetadata(image_id="IMG-D2-2", filename="img2.png", file_path=p2, width=600, height=500)
        ctrl.switch_active_image(meta2, save_pending=False)
        _app().processEvents()
        assert insp._picked_anchor is None

        # 13. Escape restores viewport interaction state
        vp.set_active_tool(MeasurementToolType.DISTANCE)
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        assert vp.is_anchor_pick_active is True
        vp.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        _app().processEvents()
        assert vp.is_anchor_pick_active is False
        assert insp.btn_const_pick_anchor.isChecked() is False
        assert vp.active_tool == MeasurementToolType.DISTANCE

        # 14. Inspector close cancels acquisition
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        assert vp.is_anchor_pick_active is True
        win.geometry_inspector_dock.setVisible(False)
        _app().processEvents()
        assert vp.is_anchor_pick_active is False
        assert insp.btn_const_pick_anchor.isChecked() is False
        win.left_toolbar.btn_geometry_inspector.click()
        _app().processEvents()

        # 15. Measurement tool activation cancels acquisition
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        assert vp.is_anchor_pick_active is True
        vp.set_active_tool(MeasurementToolType.CIRCLE_CENTER)
        _app().processEvents()
        assert vp.is_anchor_pick_active is False
        assert insp.btn_const_pick_anchor.isChecked() is False

        # 16. Geometry tool activation cancels acquisition
        insp.btn_const_pick_anchor.click()
        _app().processEvents()
        assert vp.is_anchor_pick_active is True
        vp.set_geometry_tool(GeometryToolMode.LINE)
        _app().processEvents()
        assert vp.is_anchor_pick_active is False
        assert insp.btn_const_pick_anchor.isChecked() is False
    finally:
        win.close()
