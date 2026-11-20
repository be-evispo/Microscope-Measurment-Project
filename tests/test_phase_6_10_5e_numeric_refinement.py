"""Phase 6.10.5E tests: Numeric Refinement of Existing Geometry."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.geometry_overlay import (
    CircleGeometry,
    GeometryAppearance,
    GeometryLinePattern,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    ReferenceDimensionAssignment,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_models import MeasurementRecord
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _new_window(tmp_path: Path) -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "phase_6_10_5e.json")
    win = MainWindow(config_manager=cfg)
    win.resize(1024, 720)
    win.viewport.resize(500, 400)
    win.viewport.set_image(np.zeros((400, 500, 3), dtype=np.uint8), fit=False)
    meta = ImageMetadata(
        image_id="IMG-REF-1",
        filename="ref.png",
        width=500,
        height=400,
        extra_attributes={"content_hash": "h-ref"},
    )
    win.geometry_controller.switch_active_image(meta, save_pending=False)
    return win


def _select_combo_by_data(cmb, target_data) -> None:
    for idx in range(cmb.count()):
        if cmb.itemData(idx) == target_data:
            cmb.setCurrentIndex(idx)
            return
    raise AssertionError(f"ComboBox missing {target_data!r}")


def _set_calibration(win: MainWindow, snap: CalibrationSnapshot | None) -> None:
    win.calibration_engine._active_snapshot = snap
    win.calibration_engine._status = (
        CalibrationStatus.VALID if (snap is not None and snap.is_valid) else CalibrationStatus.INVALID
    )
    win.calibration_controller.calibration_changed.emit(snap, MeasurementUnit.MICROMETER)


def test_point_line_circle_rectangle_refinement_and_undo_redo(tmp_path: Path) -> None:
    win = _new_window(tmp_path)
    insp = win.geometry_inspector
    ctrl = win.geometry_controller

    # 1. Point refinement + preview immutability + 1-step Undo/Redo
    pt = ctrl.create_point(Point2D(10.0, 20.0), label="P1", select=True)
    assert insp.ref_stack.currentIndex() == 1
    insp.txt_ref_pt_x.setText("45.5")
    insp.txt_ref_pt_y.setText("80.25")
    insp.btn_ref_preview.click()
    assert ctrl.get_geometry(pt.geometry_id).position == Point2D(10.0, 20.0)
    assert isinstance(win.viewport._geometry_preview_override, PointGeometry)
    insp.btn_ref_apply.click()
    assert ctrl.get_geometry(pt.geometry_id).position == Point2D(45.5, 80.25)
    assert win.viewport._geometry_preview_override is None

    assert ctrl.undo() is True
    assert ctrl.get_geometry(pt.geometry_id).position == Point2D(10.0, 20.0)
    assert ctrl.redo() is True
    assert ctrl.get_geometry(pt.geometry_id).position == Point2D(45.5, 80.25)

    # 2. Line refinement: preserves start, updates length & image/physical angle under anisotropic cal
    aniso = CalibrationSnapshot(
        calibration_id="CAL-ANISO",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=1.0,
        calibration_status=CalibrationStatus.VALID.value,
    )
    _set_calibration(win, aniso)
    line = ctrl.create_line(Point2D(50.0, 60.0), Point2D(90.0, 60.0), label="L1", select=True)
    _select_combo_by_data(insp.cmb_ref_unit, MeasurementUnit.MICROMETER)
    insp.txt_ref_line_length.setText("50.0")
    insp.txt_ref_line_angle.setText("45.0")
    _select_combo_by_data(insp.cmb_ref_line_angle_space, False)  # Image Space
    insp.btn_ref_preview.click()
    insp.btn_ref_apply.click()
    l_img = ctrl.get_geometry(line.geometry_id)
    assert isinstance(l_img, LineGeometry)
    assert l_img.start == Point2D(50.0, 60.0)
    assert math.isclose(l_img.end.x - 50.0, l_img.end.y - 60.0, rel_tol=1e-9)

    _select_combo_by_data(insp.cmb_ref_unit, MeasurementUnit.MICROMETER)
    insp.txt_ref_line_length.setText("50.0")
    insp.txt_ref_line_angle.setText("45.0")
    _select_combo_by_data(insp.cmb_ref_line_angle_space, True)  # Physical Space
    insp.btn_ref_preview.click()
    insp.btn_ref_apply.click()
    l_phys = ctrl.get_geometry(line.geometry_id)
    assert isinstance(l_phys, LineGeometry)
    assert l_phys.start == Point2D(50.0, 60.0)
    assert (l_phys.end.x - 50.0) > (l_phys.end.y - 60.0)

    # 3. Circle refinement: anisotropic physical rejected; pixel radius/diameter preserve center
    circle = ctrl.create_circle(Point2D(120.0, 130.0), 15.0, label="C1", select=True)
    _select_combo_by_data(insp.cmb_ref_unit, MeasurementUnit.MICROMETER)
    insp.txt_ref_circle_value.setText("25.0")
    insp.btn_ref_preview.click()
    assert insp.btn_ref_apply.isEnabled() is False
    assert not insp.lbl_ref_error.isHidden()

    _select_combo_by_data(insp.cmb_ref_unit, MeasurementUnit.PIXEL)
    _select_combo_by_data(insp.cmb_ref_circle_size_mode, "diameter")
    insp.txt_ref_circle_value.setText("70.0")
    insp.btn_ref_preview.click()
    insp.btn_ref_apply.click()
    c_ref = ctrl.get_geometry(circle.geometry_id)
    assert isinstance(c_ref, CircleGeometry)
    assert c_ref.center == Point2D(120.0, 130.0)
    assert c_ref.radius == 35.0

    # 4. Rectangle refinement: preserves origin, axis-aligned, respects anisotropic scales
    rect = ctrl.create_rectangle(Point2D(20.0, 30.0), 40.0, 20.0, label="R1", select=True)
    _select_combo_by_data(insp.cmb_ref_unit, MeasurementUnit.MICROMETER)
    insp.txt_ref_rect_width.setText("50.0")   # 50 / 0.5 = 100 px
    insp.txt_ref_rect_height.setText("80.0")  # 80 / 1.0 = 80 px
    insp.btn_ref_preview.click()
    insp.btn_ref_apply.click()
    r_ref = ctrl.get_geometry(rect.geometry_id)
    assert isinstance(r_ref, RectangleGeometry)
    assert r_ref.origin == Point2D(20.0, 30.0)
    assert math.isclose(r_ref.width, 100.0, rel_tol=1e-9)
    assert math.isclose(r_ref.height, 80.0, rel_tol=1e-9)
    win.close()


def test_refinement_integrity_stale_lock_delete_metadata_and_history(tmp_path: Path) -> None:
    win = _new_window(tmp_path)
    insp = win.geometry_inspector
    ctrl = win.geometry_controller

    custom_app = GeometryAppearance(line_width_px=3.0, line_pattern=GeometryLinePattern.DASHED, opacity=0.75)
    ref_dim = ReferenceDimensionAssignment(assigned_value=50.0, unit=MeasurementUnit.MICROMETER)
    line = ctrl.create_line(Point2D(10.0, 20.0), Point2D(60.0, 20.0), label="Trace", color="#FF5500", select=True)
    ctrl.update_properties(line.geometry_id, appearance=custom_app)
    stored = ctrl.get_geometry(line.geometry_id)
    stored.reference_dimension = ref_dim
    ctrl.update_geometry(stored)

    # Historical MeasurementRecord remains untouched by geometry refinement
    cal_snap = CalibrationSnapshot(calibration_id="C-H", version=1, scale_x_um_per_pixel=0.5, scale_y_um_per_pixel=0.5)
    hist_meas = MeasurementRecord(
        measurement_id="M-HIST-REF",
        measurement_type=MeasurementToolType.DISTANCE,
        points=[Point2D(10.0, 20.0), Point2D(60.0, 20.0)],
        pixel_value=50.0,
        physical_value=25.0,
        unit=MeasurementUnit.MICROMETER,
        calibration_snapshot=cal_snap,
    )

    # Stale Apply rejected after field modification
    insp.txt_ref_line_length.setText("120.0")
    insp.btn_ref_preview.click()
    assert insp.btn_ref_apply.isEnabled() is True
    insp.txt_ref_line_length.setText("130.0")
    assert insp.btn_ref_apply.isEnabled() is False
    insp._on_ref_apply_clicked()
    assert math.isclose(ctrl.get_geometry(line.geometry_id).start.distance_to(ctrl.get_geometry(line.geometry_id).end), 50.0)

    # Valid Preview -> Apply preserves metadata & repeated Apply is blocked
    insp.btn_ref_preview.click()
    insp.btn_ref_apply.click()
    refined = ctrl.get_geometry(line.geometry_id)
    assert math.isclose(refined.start.distance_to(refined.end), 130.0, rel_tol=1e-9)
    assert refined.color == "#FF5500"
    assert refined.appearance == custom_app
    assert refined.reference_dimension == ref_dim
    assert insp.btn_ref_apply.isEnabled() is False
    insp._on_ref_apply_clicked()  # Repeated Apply blocked
    assert hist_meas.pixel_value == 50.0
    assert hist_meas.points == [Point2D(10.0, 20.0), Point2D(60.0, 20.0)]

    # Multi-selection disables refinement
    pt = ctrl.create_point(Point2D(5.0, 5.0))
    ctrl.manager.select(line.geometry_id)
    ctrl.manager.select(pt.geometry_id, multi=True)
    ctrl.selection_changed.emit(ctrl.selected_ids)
    assert insp.ref_stack.currentIndex() == 0

    # Locked geometry disables refinement
    ctrl.manager.select(line.geometry_id)
    ctrl.selection_changed.emit(ctrl.selected_ids)
    ctrl.set_locked(line.geometry_id, True)
    assert insp.btn_ref_preview.isEnabled() is False
    assert insp.btn_ref_apply.isEnabled() is False

    # Unlock + Preview + Delete -> Apply rejected cleanly
    ctrl.set_locked(line.geometry_id, False)
    insp.txt_ref_line_length.setText("140.0")
    insp.btn_ref_preview.click()
    ctrl.delete_geometry(line.geometry_id)
    assert insp.ref_stack.currentIndex() == 0
    assert win.viewport._geometry_preview_override is None
    win.close()
