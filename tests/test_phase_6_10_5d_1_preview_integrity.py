"""Phase 6.10.5D.1 tests: Preview Integrity & Coordinate Semantics Audit."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.geometry_overlay import GeometryType, LineGeometry, PointGeometry, RectangleGeometry
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _new_window(tmp_path: Path) -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "phase_6_10_5d_1.json")
    win = MainWindow(config_manager=cfg)
    win.resize(1024, 720)
    win.viewport.resize(500, 400)
    win.viewport.set_image(np.zeros((400, 500, 3), dtype=np.uint8), fit=False)
    meta = ImageMetadata(
        image_id="IMG-AUDIT-1",
        filename="a.png",
        width=500,
        height=400,
        extra_attributes={"content_hash": "h-a"},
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


def test_stale_preview_invalidation_across_all_triggers_and_repeated_apply(tmp_path: Path) -> None:
    win = _new_window(tmp_path)
    insp = win.geometry_inspector
    ctrl = win.geometry_controller

    iso_v1 = CalibrationSnapshot(
        calibration_id="CAL-1",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.VALID.value,
    )
    iso_v2 = CalibrationSnapshot(
        calibration_id="CAL-1",
        version=2,
        scale_x_um_per_pixel=0.25,
        scale_y_um_per_pixel=0.25,
        calibration_status=CalibrationStatus.VALID.value,
    )
    _set_calibration(win, iso_v1)

    # Apply disabled initially before any Preview
    assert insp.btn_const_apply.isEnabled() is False
    insp._on_const_apply_clicked()
    assert len(ctrl.list_geometries()) == 0

    # 1. Valid Preview enables Apply
    _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
    _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
    insp.txt_line_length.setText("25.0")
    insp.btn_const_preview.click()
    assert insp.is_preview_fresh() is True
    assert insp.btn_const_apply.isEnabled() is True

    # 2. Field modification invalidates Apply; stale programmatic Apply rejected
    insp.txt_line_length.setText("30.0")
    assert insp.is_preview_fresh() is False
    assert insp.btn_const_apply.isEnabled() is False
    insp._on_const_apply_clicked()
    assert len(ctrl.list_geometries()) == 0

    # 3. Re-Preview restores Apply
    insp.btn_const_preview.click()
    assert insp.is_preview_fresh() is True
    assert insp.btn_const_apply.isEnabled() is True

    # 4. Geometry type change invalidates Apply
    _select_combo_by_data(insp.cmb_const_type, GeometryType.RECTANGLE)
    assert insp.is_preview_fresh() is False
    assert insp.btn_const_apply.isEnabled() is False

    # 5. Unit change invalidates Apply
    _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
    insp.btn_const_preview.click()
    assert insp.btn_const_apply.isEnabled() is True
    _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MILLIMETER)
    assert insp.is_preview_fresh() is False
    assert insp.btn_const_apply.isEnabled() is False

    # 6. Calibration replacement / version change invalidates Apply
    _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
    insp.btn_const_preview.click()
    assert insp.btn_const_apply.isEnabled() is True
    _set_calibration(win, iso_v2)
    assert insp.is_preview_fresh() is False
    assert insp.btn_const_apply.isEnabled() is False
    insp._on_const_apply_clicked()
    assert len(ctrl.list_geometries()) == 0

    # 7. Active image modification invalidates Apply
    insp.btn_const_preview.click()
    assert insp.btn_const_apply.isEnabled() is True
    meta2 = ImageMetadata(image_id="IMG-AUDIT-2", filename="b.png", width=500, height=400)
    ctrl.switch_active_image(meta2, save_pending=False)
    assert insp.is_preview_fresh() is False
    assert insp.btn_const_apply.isEnabled() is False
    assert win.viewport.numeric_geometry_preview is None

    # 8. Successful Preview -> Apply commits exactly once; repeated Apply is blocked
    insp.btn_const_preview.click()
    assert insp.btn_const_apply.isEnabled() is True
    insp.btn_const_apply.click()
    assert len(ctrl.list_geometries()) == 1
    assert insp.btn_const_apply.isEnabled() is False
    insp._on_const_apply_clicked()
    assert len(ctrl.list_geometries()) == 1
    win.close()


def test_coordinate_semantics_and_interactive_compatibility(tmp_path: Path) -> None:
    win = _new_window(tmp_path)
    insp = win.geometry_inspector
    ctrl = win.geometry_controller

    iso = CalibrationSnapshot(
        calibration_id="CAL-COORD",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.VALID.value,
    )
    _set_calibration(win, iso)

    # Line/Circle/Rectangle anchors remain in source-image pixels (px) while dimensions use unit
    _select_combo_by_data(insp.cmb_const_type, GeometryType.RECTANGLE)
    _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
    insp.txt_rect_ox.setText("20.0")
    insp.txt_rect_oy.setText("30.0")
    insp.txt_rect_width.setText("25.0")
    insp.txt_rect_height.setText("10.0")
    insp.btn_const_preview.click()
    insp.btn_const_apply.click()
    rect = ctrl.list_geometries()[0]
    assert isinstance(rect, RectangleGeometry)
    assert rect.origin == Point2D(20.0, 30.0)
    assert math.isclose(rect.width, 50.0, rel_tol=1e-9)
    assert math.isclose(rect.height, 20.0, rel_tol=1e-9)

    # Point coordinates use the selected unit and update labels explicitly
    _select_combo_by_data(insp.cmb_const_type, GeometryType.POINT)
    assert insp.lbl_pt_x.text() == "X (µm):"
    insp.txt_pt_x.setText("10.0")
    insp.txt_pt_y.setText("15.0")
    insp.btn_const_preview.click()
    insp.btn_const_apply.click()
    pt = ctrl.list_geometries()[1]
    assert isinstance(pt, PointGeometry)
    assert math.isclose(pt.position.x, 20.0, rel_tol=1e-9)
    assert math.isclose(pt.position.y, 30.0, rel_tol=1e-9)

    # Interactive mode remains compatible
    _select_combo_by_data(insp.cmb_const_mode, "interactive")
    vp0 = win.viewport.transform.image_to_viewport(50.0, 50.0)
    win.viewport.mousePressEvent(
        QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(vp0.x, vp0.y), QPointF(vp0.x, vp0.y), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    )
    assert len(ctrl.list_geometries()) == 3
    win.close()
