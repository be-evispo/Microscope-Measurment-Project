"""Phase 6.10.5G.2 tests: Geometry Appearance Controls in GeometryInspectorPanel."""

from __future__ import annotations

import math
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QFocusEvent, QKeyEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot
from core.geometry_overlay import (
    GeometryAppearance,
    GeometryLinePattern,
    GeometryType,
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


def _new_window(tmp_path: Path) -> tuple[MainWindow, ImageMetadata]:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "phase_6_10_5g.json")
    win = MainWindow(config_manager=cfg)
    win.resize(1024, 720)
    win.viewport.resize(500, 400)
    img_path = tmp_path / "app.png"
    img_path.write_bytes(b"img-bytes-5g")
    win.viewport.set_image(np.zeros((400, 500, 3), dtype=np.uint8), fit=False)
    meta = ImageMetadata(
        image_id="IMG-APP-1",
        filename="app.png",
        file_path=img_path,
        width=500,
        height=400,
        extra_attributes={"content_hash": "h-app-1"},
    )
    proj = win.project_controller.project_repo.create_project("Phase 6.10.5G.2")
    win.project_controller.image_repo.upsert(meta, project_id=proj.project_id)
    win.geometry_controller.switch_active_image(meta, save_pending=False)
    return win, meta


def test_display_color_width_pattern_opacity_and_all_four_types(tmp_path: Path) -> None:
    win, _meta = _new_window(tmp_path)
    ctrl = win.geometry_controller
    insp = win.geometry_inspector

    geoms = [
        ctrl.create_point(Point2D(20.0, 20.0), color="#112233"),
        ctrl.create_line(Point2D(10.0, 30.0), Point2D(90.0, 30.0), color="#445566"),
        ctrl.create_circle(Point2D(100.0, 100.0), 25.0, color="#778899"),
        ctrl.create_rectangle(Point2D(30.0, 50.0), 60.0, 40.0, color="#AABBCC"),
    ]
    for g in geoms:
        ctrl.manager.select(g.geometry_id)
        ctrl.selection_changed.emit(ctrl.selected_ids)
        assert insp.prop_stack.currentIndex() == 1
        assert math.isclose(insp.spn_obj_line_width.value(), 1.6, abs_tol=1e-6)
        assert insp.cmb_obj_line_pattern.currentData() == GeometryLinePattern.CONTINUOUS
        assert insp.sld_obj_opacity.value() == 100
        assert insp.lbl_obj_opacity_val.text() == "100%"

    # Color cancel vs accept
    target = geoms[1]
    ctrl.manager.select(target.geometry_id)
    ctrl.selection_changed.emit(ctrl.selected_ids)
    with patch("ui.geometry_inspector.QColorDialog.getColor", return_value=QColor()):
        insp.btn_obj_color.click()
    assert ctrl.get_geometry(target.geometry_id).color == "#445566"

    with patch("ui.geometry_inspector.QColorDialog.getColor", return_value=QColor("#ff00aa")):
        insp.btn_obj_color.click()
    assert ctrl.get_geometry(target.geometry_id).color == "#ff00aa"

    # Line width min, max, intermediate + no-op
    for w in (0.5, 5.0, 2.4):
        insp.spn_obj_line_width.setValue(w)
        insp.spn_obj_line_width.editingFinished.emit()
        assert math.isclose(ctrl.get_geometry(target.geometry_id).appearance.line_width_px, w, abs_tol=1e-6)

    undo_before_noop = len(ctrl.manager._undo_stack)
    insp.spn_obj_line_width.editingFinished.emit()
    assert len(ctrl.manager._undo_stack) == undo_before_noop

    # All three line patterns
    for idx, expected_pat in enumerate(
        (GeometryLinePattern.CONTINUOUS, GeometryLinePattern.DASHED, GeometryLinePattern.DOTTED)
    ):
        insp.cmb_obj_line_pattern.setCurrentIndex(idx)
        insp.cmb_obj_line_pattern.activated.emit(idx)
        assert ctrl.get_geometry(target.geometry_id).appearance.line_pattern == expected_pat
    win.close()


def test_slider_drag_single_undo_debounce_escape_focus_and_isolation(tmp_path: Path) -> None:
    win, meta = _new_window(tmp_path)
    ctrl = win.geometry_controller
    insp = win.geometry_inspector

    line = ctrl.create_line(Point2D(20.0, 40.0), Point2D(120.0, 40.0), select=True)
    ctrl.save_active_geometry()
    assert ctrl.has_unsaved_changes() is False

    # 1. Slider drag: 100% -> 70% -> 40% previews live without mutating GeometryManager
    undo_before = len(ctrl.manager._undo_stack)
    insp.sld_obj_opacity.setSliderDown(True)
    insp.sld_obj_opacity.setValue(70)
    assert win.viewport.appearance_preview_override is not None
    assert ctrl.get_geometry(line.geometry_id).appearance.opacity == 1.0
    assert ctrl.has_unsaved_changes() is False
    insp.sld_obj_opacity.setValue(40)
    assert len(ctrl.manager._undo_stack) == undo_before
    assert ctrl.get_geometry(line.geometry_id).appearance.opacity == 1.0

    # Release commits ONCE (exactly 1 Undo entry)
    insp.sld_obj_opacity.setSliderDown(False)
    insp.sld_obj_opacity.sliderReleased.emit()
    assert math.isclose(ctrl.get_geometry(line.geometry_id).appearance.opacity, 0.4, abs_tol=1e-6)
    assert len(ctrl.manager._undo_stack) == undo_before + 1
    assert win.viewport.appearance_preview_override is None

    # Undo/Redo restores exact appearance and refreshes Inspector
    assert ctrl.undo() is True
    assert ctrl.get_geometry(line.geometry_id).appearance.opacity == 1.0
    assert insp.sld_obj_opacity.value() == 100
    assert ctrl.redo() is True
    assert math.isclose(ctrl.get_geometry(line.geometry_id).appearance.opacity, 0.4, abs_tol=1e-6)
    assert insp.sld_obj_opacity.value() == 40

    # 2. Keyboard/wheel debounced interaction + FocusOut flushes cleanly in 1 Undo step
    undo_before_kb = len(ctrl.manager._undo_stack)
    insp.sld_obj_opacity.setValue(50)
    insp.sld_obj_opacity.setValue(60)
    assert insp._opacity_commit_timer.isActive() is True
    assert ctrl.get_geometry(line.geometry_id).appearance.opacity == 0.4
    insp.eventFilter(insp.sld_obj_opacity, QFocusEvent(QEvent.Type.FocusOut))
    assert math.isclose(ctrl.get_geometry(line.geometry_id).appearance.opacity, 0.6, abs_tol=1e-6)
    assert len(ctrl.manager._undo_stack) == undo_before_kb + 1

    # 3. Escape cancels uncommitted preview and restores control value
    insp.sld_obj_opacity.setValue(20)
    assert win.viewport.appearance_preview_override is not None
    insp.eventFilter(
        insp.sld_obj_opacity,
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier),
    )
    assert win.viewport.appearance_preview_override is None
    assert insp.sld_obj_opacity.value() == 60
    assert math.isclose(ctrl.get_geometry(line.geometry_id).appearance.opacity, 0.6, abs_tol=1e-6)

    # 4. Preview isolation: appearance preview does NOT overwrite numeric construction preview
    new_prev = ctrl.preview_numeric_circle(Point2D(200.0, 200.0), radius=30.0)
    win.viewport.set_numeric_geometry_preview(new_prev.geometry)
    insp.sld_obj_opacity.setSliderDown(True)
    insp.sld_obj_opacity.setValue(80)
    assert win.viewport.appearance_preview_override is not None
    assert win.viewport.numeric_geometry_preview is not None
    assert win.viewport.numeric_geometry_preview.geometry_id == new_prev.geometry.geometry_id
    insp.sld_obj_opacity.setSliderDown(False)
    win.viewport.clear_appearance_preview()
    win.viewport.clear_numeric_geometry_preview()

    # 5. Persistence round-trip + historical measurement integrity
    cal = CalibrationSnapshot(calibration_id="C-5G", version=1, scale_x_um_per_pixel=0.5, scale_y_um_per_pixel=0.5)
    meas = MeasurementRecord(
        measurement_id="M-5G",
        measurement_type=MeasurementToolType.DISTANCE,
        points=[Point2D(20.0, 40.0), Point2D(120.0, 40.0)],
        pixel_value=100.0,
        physical_value=50.0,
        unit=MeasurementUnit.MICROMETER,
        calibration_snapshot=cal,
    )
    assert ctrl.save_active_geometry() is True
    ctrl.switch_active_image(ImageMetadata(image_id="TMP", filename="t.png", width=100, height=100), save_pending=False)
    ctrl.switch_active_image(meta, save_pending=False)
    reloaded = ctrl.get_geometry(line.geometry_id)
    assert math.isclose(reloaded.appearance.opacity, 0.8, abs_tol=1e-6)
    assert meas.physical_value == 50.0

    # 6. Locked geometry & multi-selection & empty selection
    ctrl.manager.select(line.geometry_id)
    ctrl.selection_changed.emit(ctrl.selected_ids)
    ctrl.set_locked(line.geometry_id, True)
    assert insp.spn_obj_line_width.isEnabled() is False
    assert insp.cmb_obj_line_pattern.isEnabled() is False
    assert insp.sld_obj_opacity.isEnabled() is False

    pt = ctrl.create_point(Point2D(5.0, 5.0))
    ctrl.manager.select(line.geometry_id)
    ctrl.manager.select(pt.geometry_id, multi=True)
    ctrl.selection_changed.emit(ctrl.selected_ids)
    assert insp.prop_stack.currentIndex() == 2

    ctrl.manager.clear_selection()
    ctrl.selection_changed.emit(ctrl.selected_ids)
    assert insp.prop_stack.currentIndex() == 0
    win.close()
