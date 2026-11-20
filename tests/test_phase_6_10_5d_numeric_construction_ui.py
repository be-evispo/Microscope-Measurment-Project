"""Phase 6.10.5D tests: Numeric Geometry Construction UI in GeometryInspectorPanel."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent, QStandardItemModel
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.geometry_overlay import (
    CircleGeometry,
    GeometryType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from ui.geometry_overlay_renderer import GeometryToolMode
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _new_window(tmp_path: Path) -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "phase_6_10_5d.json")
    win = MainWindow(config_manager=cfg)
    win.resize(1024, 720)
    win.viewport.resize(500, 400)
    img = np.zeros((400, 500, 3), dtype=np.uint8)
    win.viewport.set_image(img, fit=False)
    meta = ImageMetadata(
        image_id="IMG-6-10-5D-1",
        filename="sample.png",
        width=500,
        height=400,
        extra_attributes={"content_hash": "hash-1"},
    )
    win.geometry_controller.switch_active_image(meta, save_pending=False)
    return win


def _select_combo_by_data(cmb, target_data) -> None:
    for idx in range(cmb.count()):
        if cmb.itemData(idx) == target_data:
            cmb.setCurrentIndex(idx)
            return
    raise AssertionError(f"ComboBox does not contain data {target_data!r}")


def _set_calibration(win: MainWindow, snap: CalibrationSnapshot | None) -> None:
    win.calibration_engine._active_snapshot = snap
    if snap is not None and snap.is_valid:
        win.calibration_engine._status = CalibrationStatus.VALID
    else:
        win.calibration_engine._status = CalibrationStatus.INVALID
    win.calibration_controller.calibration_changed.emit(snap, MeasurementUnit.MICROMETER)


# ---------------------------------------------------------------------------
# A. All 4 Primitive Constructions + Circle Radius/Diameter + Undo/Redo
# ---------------------------------------------------------------------------


def test_point_line_circle_rectangle_numeric_construction_and_undo_redo(tmp_path: Path) -> None:
    win = _new_window(tmp_path)
    insp = win.geometry_inspector
    ctrl = win.geometry_controller

    # 1. Point numeric construction (pixel, no calibration)
    _select_combo_by_data(insp.cmb_const_type, GeometryType.POINT)
    _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.PIXEL)
    insp.txt_pt_x.setText("45.5")
    insp.txt_pt_y.setText("75.25")
    insp.btn_const_preview.click()
    assert isinstance(win.viewport.numeric_geometry_preview, PointGeometry)
    assert len(ctrl.list_geometries()) == 0  # Preview does not mutate committed geometry
    insp.btn_const_apply.click()
    assert win.viewport.numeric_geometry_preview is None
    assert len(ctrl.list_geometries()) == 1
    assert ctrl.list_geometries()[0].position == Point2D(45.5, 75.25)

    # 1 Undo removes the applied geometry
    assert ctrl.undo() is True
    assert len(ctrl.list_geometries()) == 0
    assert ctrl.redo() is True
    assert len(ctrl.list_geometries()) == 1

    # 2. Line numeric construction
    _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
    insp.txt_line_start_x.setText("10.0")
    insp.txt_line_start_y.setText("20.0")
    insp.txt_line_length.setText("50.0")
    insp.txt_line_angle.setText("90.0")
    insp.btn_const_preview.click()
    insp.btn_const_apply.click()
    assert len(ctrl.list_geometries()) == 2
    line = ctrl.list_geometries()[1]
    assert isinstance(line, LineGeometry)
    assert math.isclose(line.end.x, 10.0, abs_tol=1e-9)
    assert math.isclose(line.end.y, 70.0, abs_tol=1e-9)

    # 3. Circle radius construction
    _select_combo_by_data(insp.cmb_const_type, GeometryType.CIRCLE)
    insp.txt_circle_cx.setText("100.0")
    insp.txt_circle_cy.setText("100.0")
    _select_combo_by_data(insp.cmb_circle_size_mode, "radius")
    insp.txt_circle_value.setText("22.5")
    insp.btn_const_preview.click()
    insp.btn_const_apply.click()
    c_rad = ctrl.list_geometries()[2]
    assert isinstance(c_rad, CircleGeometry) and c_rad.radius == 22.5

    # 4. Circle diameter construction
    _select_combo_by_data(insp.cmb_circle_size_mode, "diameter")
    insp.txt_circle_value.setText("60.0")
    insp.btn_const_preview.click()
    insp.btn_const_apply.click()
    c_dia = ctrl.list_geometries()[3]
    assert isinstance(c_dia, CircleGeometry) and c_dia.radius == 30.0

    # 5. Rectangle numeric construction
    _select_combo_by_data(insp.cmb_const_type, GeometryType.RECTANGLE)
    insp.txt_rect_ox.setText("15.0")
    insp.txt_rect_oy.setText("25.0")
    insp.txt_rect_width.setText("80.0")
    insp.txt_rect_height.setText("40.0")
    insp.btn_const_preview.click()
    insp.btn_const_apply.click()
    rect = ctrl.list_geometries()[4]
    assert isinstance(rect, RectangleGeometry)
    assert rect.origin == Point2D(15.0, 25.0)
    assert rect.width == 80.0 and rect.height == 40.0
    win.close()


# ---------------------------------------------------------------------------
# B. Calibration, Units, Anisotropic Circle Rejection, Image/Physical Angles
# ---------------------------------------------------------------------------


def test_calibration_units_anisotropic_circle_and_angle_spaces(tmp_path: Path) -> None:
    win = _new_window(tmp_path)
    insp = win.geometry_inspector
    ctrl = win.geometry_controller

    # Invalid calibration -> physical units disabled in combo box
    _set_calibration(win, None)
    model = insp.cmb_const_unit.model()
    assert isinstance(model, QStandardItemModel)
    assert model.item(0).isEnabled() is True   # px
    assert model.item(1).isEnabled() is False  # um
    assert model.item(2).isEnabled() is False  # mm
    assert model.item(3).isEnabled() is False  # cm

    # Valid isotropic calibration -> physical construction succeeds
    iso = CalibrationSnapshot(
        calibration_id="CAL-ISO",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.VALID.value,
    )
    _set_calibration(win, iso)
    assert model.item(1).isEnabled() is True
    _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
    _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
    insp.txt_line_start_x.setText("0.0")
    insp.txt_line_start_y.setText("0.0")
    insp.txt_line_length.setText("25.0")
    insp.txt_line_angle.setText("0.0")
    insp.btn_const_preview.click()
    insp.btn_const_apply.click()
    line_iso = ctrl.list_geometries()[0]
    assert isinstance(line_iso, LineGeometry)
    assert math.isclose(line_iso.start.distance_to(line_iso.end), 50.0, rel_tol=1e-9)

    # Anisotropic calibration -> physical circle rejected; image vs physical angle distinct
    aniso = CalibrationSnapshot(
        calibration_id="CAL-ANISO",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=1.0,
        calibration_status=CalibrationStatus.VALID.value,
    )
    _set_calibration(win, aniso)
    _select_combo_by_data(insp.cmb_const_type, GeometryType.CIRCLE)
    _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
    insp.txt_circle_value.setText("20.0")
    insp.btn_const_preview.click()
    assert insp.btn_const_apply.isEnabled() is False
    assert len(ctrl.list_geometries()) == 1  # Rejected!
    assert not insp.lbl_const_error.isHidden()
    assert insp.lbl_const_error.text() != ""

    # Image-space vs Physical-space angle on anisotropic line
    _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
    _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
    insp.txt_line_length.setText("50.0")
    insp.txt_line_angle.setText("45.0")
    _select_combo_by_data(insp.cmb_line_angle_space, False)  # Image Space
    insp.btn_const_preview.click()
    insp.btn_const_apply.click()
    l_img = ctrl.list_geometries()[1]
    assert isinstance(l_img, LineGeometry)
    assert math.isclose(l_img.end.x, l_img.end.y, rel_tol=1e-9)  # 45 deg in image space -> dx == dy

    insp.txt_line_length.setText("50.0")
    insp.txt_line_angle.setText("45.0")
    _select_combo_by_data(insp.cmb_line_angle_space, True)  # Physical Space
    insp.btn_const_preview.click()
    insp.btn_const_apply.click()
    l_phys = ctrl.list_geometries()[2]
    assert isinstance(l_phys, LineGeometry)
    assert l_phys.end.x > l_phys.end.y  # sx=0.5, sy=1.0 -> dx_px = 2 * dy_px
    win.close()


# ---------------------------------------------------------------------------
# C. Invalid Input, Preview Preservation, Cancel, Reset, Interactive & Image Switch
# ---------------------------------------------------------------------------


def test_invalid_inputs_cancel_reset_interactive_and_image_switch(tmp_path: Path) -> None:
    win = _new_window(tmp_path)
    insp = win.geometry_inspector
    ctrl = win.geometry_controller

    _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
    insp.txt_line_length.setText("120.0")
    insp.btn_const_preview.click()
    assert isinstance(win.viewport.numeric_geometry_preview, LineGeometry)

    # Invalid numeric input ("nan" / negative) -> displays error and preserves previous valid preview
    insp.txt_line_length.setText("nan")
    insp.btn_const_preview.click()
    assert not insp.lbl_const_error.isHidden()
    assert insp.lbl_const_error.text() != ""
    assert isinstance(win.viewport.numeric_geometry_preview, LineGeometry)

    # Stale/invalid input after Preview disables Apply and preserves preview & inputs
    insp.txt_line_length.setText("-5.0")
    assert insp.btn_const_apply.isEnabled() is False
    insp._on_const_apply_clicked()  # Programmatic stale Apply also rejected
    assert not insp.lbl_const_error.isHidden()
    assert insp.txt_line_length.text() == "-5.0"
    assert isinstance(win.viewport.numeric_geometry_preview, LineGeometry)
    assert len(ctrl.list_geometries()) == 0

    # Cancel clears preview
    insp.btn_const_cancel.click()
    assert win.viewport.numeric_geometry_preview is None

    # Reset restores default parameter values
    insp.btn_const_reset.click()
    assert insp.txt_line_length.text() == "100.0"
    assert insp.lbl_const_error.isHidden() is True

    # Interactive mode activates viewport drawing tool and remains functional
    _select_combo_by_data(insp.cmb_const_mode, "interactive")
    assert win.viewport.geometry_tool == GeometryToolMode.LINE
    vp0 = win.viewport.transform.image_to_viewport(20.0, 20.0)
    vp1 = win.viewport.transform.image_to_viewport(80.0, 20.0)
    win.viewport.mousePressEvent(
        QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(vp0.x, vp0.y), QPointF(vp0.x, vp0.y), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    )
    win.viewport.mousePressEvent(
        QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(vp1.x, vp1.y), QPointF(vp1.x, vp1.y), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    )
    assert len(ctrl.list_geometries()) == 1

    # Image switching clears construction state & preview
    _select_combo_by_data(insp.cmb_const_mode, "numeric")
    insp.txt_line_length.setText("77.0")
    insp.btn_const_preview.click()
    assert win.viewport.numeric_geometry_preview is not None

    meta2 = ImageMetadata(image_id="IMG-6-10-5D-2", filename="s2.png", width=500, height=400)
    ctrl.switch_active_image(meta2, save_pending=False)
    assert win.viewport.numeric_geometry_preview is None
    assert insp.txt_line_length.text() == "100.0"
    win.close()
