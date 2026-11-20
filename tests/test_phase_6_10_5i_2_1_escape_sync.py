"""Phase 6.10.5I.2.1 tests: Viewport Escape Cancellation & Inspector State Synchronization."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.geometry_overlay import (
    GeometryType,
    LineGeometry,
    ReferenceDimensionAssignment,
    ReferenceDimensionProperty,
)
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
    cfg = ConfigurationManager(config_path=tmp_path / "phase_6_10_5i21.json")
    win = MainWindow(config_manager=cfg)
    win.resize(1280, 760)
    win.viewport.resize(600, 480)
    win.viewport.set_image(np.zeros((480, 600, 3), dtype=np.uint8), fit=False)
    meta = ImageMetadata(
        image_id="IMG-5I21-1",
        filename="5i21.png",
        width=600,
        height=480,
        extra_attributes={"content_hash": "h-5i21-1"},
    )
    win.geometry_controller.switch_active_image(meta, save_pending=False)
    return win


def _press_viewport_escape(win: MainWindow) -> None:
    ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    win.viewport.keyPressEvent(ev)


def _select_combo_by_data(cmb, target_data) -> None:
    for idx in range(cmb.count()):
        if cmb.itemData(idx) == target_data:
            cmb.setCurrentIndex(idx)
            return
    raise AssertionError(f"ComboBox missing {target_data!r}")


def test_viewport_escape_synchronizes_construction_refinement_and_appearance(tmp_path: Path) -> None:
    win = _new_window(tmp_path)
    ctrl = win.geometry_controller
    insp = win.geometry_inspector

    # Setup calibration & committed measurement + reference assignment for integrity verification
    cal = CalibrationSnapshot(
        calibration_id="CAL-5I21",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.VALID.value,
    )
    win.calibration_engine._active_snapshot = cal
    win.calibration_engine._status = CalibrationStatus.VALID
    win.calibration_controller.calibration_changed.emit(cal, MeasurementUnit.MICROMETER)
    meas = win.measurement_engine.create_and_add(
        MeasurementToolType.DISTANCE,
        [Point2D(0.0, 0.0), Point2D(100.0, 0.0)],
        calibration_snapshot=cal,
        target_unit=MeasurementUnit.MICROMETER,
    )

    # 4 & 5. Escape when no preview exists & repeated Escape -> harmless, 0 Undo entries
    _press_viewport_escape(win)
    _press_viewport_escape(win)
    assert len(ctrl.manager._undo_stack) == 0
    assert insp.btn_const_apply.isEnabled() is False
    assert insp.btn_ref_apply.isEnabled() is False

    # 1 & 7. Escape after numeric construction preview -> disables Apply immediately & rejects Apply
    _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
    insp.txt_line_start_x.setText("20.0")
    insp.txt_line_start_y.setText("30.0")
    insp.txt_line_length.setText("80.0")
    insp.txt_line_angle.setText("0.0")
    insp.btn_const_preview.click()
    assert win.viewport.numeric_geometry_preview is not None
    assert insp.btn_const_apply.isEnabled() is True

    _press_viewport_escape(win)
    assert win.viewport.numeric_geometry_preview is None
    assert insp.btn_const_apply.isEnabled() is False
    assert win._last_preview_result is None
    insp._on_const_apply_clicked()  # Programmatic stale Apply rejected
    assert len(ctrl.list_geometries()) == 0
    assert len(ctrl.manager._undo_stack) == 0

    # 6. New valid Preview after cancellation re-enables Apply and commits cleanly
    insp.btn_const_preview.click()
    assert insp.btn_const_apply.isEnabled() is True
    insp.btn_const_apply.click()
    assert len(ctrl.list_geometries()) == 1
    line = ctrl.list_geometries()[0]
    assert isinstance(line, LineGeometry)

    # Attach reference dimension to verify Escape never mutates it
    ctrl.assign_reference_dimension(
        line.geometry_id,
        ReferenceDimensionAssignment(
            assigned_value=40.0,
            unit=MeasurementUnit.MICROMETER,
            dimension_property=ReferenceDimensionProperty.LENGTH,
        ),
    )

    # 2. Escape after numeric refinement preview -> clears override & disables Apply immediately
    undo_before_ref = len(ctrl.manager._undo_stack)
    insp.txt_ref_line_length.setText("140.0")
    insp.btn_ref_preview.click()
    assert win.viewport._geometry_preview_override is not None
    assert insp.btn_ref_apply.isEnabled() is True

    _press_viewport_escape(win)
    assert win.viewport._geometry_preview_override is None
    assert insp.btn_ref_apply.isEnabled() is False
    assert win._last_ref_preview_result is None
    insp._on_ref_apply_clicked()
    assert math.isclose(ctrl.get_geometry(line.geometry_id).start.distance_to(ctrl.get_geometry(line.geometry_id).end), 80.0)
    assert len(ctrl.manager._undo_stack) == undo_before_ref

    # 3. Escape after appearance preview -> clears override & restores Inspector opacity control
    undo_before_app = len(ctrl.manager._undo_stack)
    insp.sld_obj_opacity.setSliderDown(True)
    insp.sld_obj_opacity.setValue(35)
    assert win.viewport.appearance_preview_override is not None

    _press_viewport_escape(win)
    assert win.viewport.appearance_preview_override is None
    assert insp.sld_obj_opacity.value() == 100
    assert ctrl.get_geometry(line.geometry_id).appearance.opacity == 1.0
    assert len(ctrl.manager._undo_stack) == undo_before_app

    # 8. Historical integrity: measurement, calibration, and reference dimension untouched
    assert math.isclose(meas.physical_value or 0.0, 50.0, rel_tol=1e-9)
    assert win.calibration_engine.active_snapshot == cal
    assert ctrl.get_geometry(line.geometry_id).reference_dimension is not None
    assert ctrl.get_geometry(line.geometry_id).reference_dimension.assigned_value == 40.0
    win.close()
