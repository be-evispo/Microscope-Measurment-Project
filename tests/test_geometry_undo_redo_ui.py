"""Focused UI integration tests for Geometry Undo/Redo exposure and state synchronization.

Starts from a fresh MainWindow and exercises normal operator UI actions across
all 15 required scenarios, verifying immediate enabled-state synchronization,
preview cleanup, and strict isolation from Measurement Undo/Redo.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeySequence, QMouseEvent
from PySide6.QtWidgets import QApplication, QMenu

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.geometry_overlay.geometry_models import (
    GeometryLinePattern,
    GeometryType,
    LineGeometry,
    PointGeometry,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from ui.geometry_overlay_renderer import GeometryToolMode
from ui.main_window import MainWindow


def _app() -> QApplication:
    inst = QApplication.instance()
    return inst if isinstance(inst, QApplication) else QApplication([])


def _find_menu(win: MainWindow, title_fragment: str) -> QMenu | None:
    for menu in win.menu_bar.findChildren(QMenu):
        if title_fragment.lower() in menu.title().replace("&", "").lower():
            return menu
    return None


def _select_combo_by_data(cmb, target_data) -> None:
    for i in range(cmb.count()):
        if cmb.itemData(i) == target_data:
            cmb.setCurrentIndex(i)
            _app().processEvents()
            return
    raise AssertionError(f"Combo item {target_data!r} not found")


def _click_img(win: MainWindow, x: float, y: float) -> None:
    vp = win.viewport.transform.image_to_viewport(x, y)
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


def _assert_undo_redo_sync(win: MainWindow, *, can_undo: bool, can_redo: bool) -> None:
    assert win.geometry_controller.can_undo is can_undo
    assert win.geometry_controller.can_redo is can_redo
    assert win.geometry_inspector.btn_geom_undo.isEnabled() is can_undo
    assert win.geometry_inspector.btn_geom_redo.isEnabled() is can_redo
    assert win.menu_bar.act_geometry_undo.isEnabled() is can_undo
    assert win.menu_bar.act_geometry_redo.isEnabled() is can_redo


def test_geometry_undo_redo_ui_end_to_end_and_measurement_isolation(tmp_path: Path) -> None:
    """Verify all 15 Geometry Undo/Redo UI scenarios from a fresh MainWindow."""
    app = _app()
    win = MainWindow(config_manager=ConfigurationManager(config_path=tmp_path / "undo_ui.json"))
    try:
        win.show()
        app.processEvents()

        insp = win.geometry_inspector
        ctrl = win.geometry_controller

        # 1. Initial Undo/Redo disabled states & shared QActions across Edit + Tools -> Geometry Overlay
        _assert_undo_redo_sync(win, can_undo=False, can_redo=False)

        edit_menu = _find_menu(win, "Edit")
        geom_menu = _find_menu(win, "Geometry Overlay")
        assert edit_menu is not None and geom_menu is not None
        assert win.menu_bar.act_geometry_undo in edit_menu.actions()
        assert win.menu_bar.act_geometry_redo in edit_menu.actions()
        assert win.menu_bar.act_geometry_undo in geom_menu.actions()
        assert win.menu_bar.act_geometry_redo in geom_menu.actions()

        # 6. Shortcuts configured without conflicting with any other menu shortcut
        assert win.menu_bar.act_geometry_undo.shortcut() == QKeySequence("Ctrl+Alt+Z")
        assert win.menu_bar.act_geometry_redo.shortcut() == QKeySequence("Ctrl+Alt+Y")
        all_shortcuts: list[str] = []
        seen_actions: set[int] = set()
        for menu in win.menu_bar.findChildren(QMenu):
            for act in menu.actions():
                if id(act) in seen_actions:
                    continue
                seen_actions.add(id(act))
                seq = act.shortcut().toString()
                if seq:
                    all_shortcuts.append(seq)
        assert len(all_shortcuts) == len(set(all_shortcuts)), f"Duplicate shortcuts: {all_shortcuts}"

        # Load two images + valid isotropic calibration (0.5 um/px)
        p1 = tmp_path / "img1.png"
        p2 = tmp_path / "img2.png"
        p1.write_bytes(b"img1")
        p2.write_bytes(b"img2")
        meta1 = ImageMetadata(image_id="IMG-U1", filename="img1.png", file_path=p1, width=600, height=500)
        meta2 = ImageMetadata(image_id="IMG-U2", filename="img2.png", file_path=p2, width=600, height=500)
        win.viewport.resize(600, 500)
        win.viewport.set_image(np.zeros((500, 600, 3), dtype=np.uint8), fit=True)
        ctrl.switch_active_image(meta1, save_pending=False)

        cal = CalibrationSnapshot(
            calibration_id="CAL-UNDO",
            version=1,
            scale_x_um_per_pixel=0.5,
            scale_y_um_per_pixel=0.5,
            calibration_status=CalibrationStatus.VALID.value,
        )
        win.calibration_engine._active_snapshot = cal
        win.calibration_engine._status = CalibrationStatus.VALID
        win.calibration_controller.calibration_changed.emit(cal, MeasurementUnit.MICROMETER)
        app.processEvents()
        _assert_undo_redo_sync(win, can_undo=False, can_redo=False)

        # Open Geometry Inspector via Left Toolbar ("Exact Dimensions")
        win.left_toolbar.btn_geometry_inspector.click()
        app.processEvents()
        assert insp.btn_geom_undo.isVisible() is True
        assert insp.btn_geom_redo.isVisible() is True

        # 2. Preview and Cancel do not enable Undo
        _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
        _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.PIXEL)
        insp.txt_line_start_x.setText("50.0")
        insp.txt_line_start_y.setText("50.0")
        insp.txt_line_length.setText("100.0")
        insp.txt_line_angle.setText("0.0")
        insp.btn_const_preview.click()
        app.processEvents()
        _assert_undo_redo_sync(win, can_undo=False, can_redo=False)
        insp.btn_const_cancel.click()
        app.processEvents()
        _assert_undo_redo_sync(win, can_undo=False, can_redo=False)

        # 3. Numeric construction Apply enables Undo (1 entry)
        insp.btn_const_preview.click()
        app.processEvents()
        insp.btn_const_apply.click()
        app.processEvents()
        assert len(ctrl.list_geometries()) == 1
        assert len(ctrl.manager._undo_stack) == 1
        _assert_undo_redo_sync(win, can_undo=True, can_redo=False)

        # 4. Inspector Undo and Redo work (also clears active transient preview without pushing history)
        insp.txt_line_length.setText("200.0")
        insp.btn_const_preview.click()
        app.processEvents()
        assert win.viewport.numeric_geometry_preview is not None
        assert insp.btn_const_apply.isEnabled() is True

        insp.btn_geom_undo.click()
        app.processEvents()
        assert win.viewport.numeric_geometry_preview is None
        assert insp.btn_const_apply.isEnabled() is False
        assert len(ctrl.list_geometries()) == 0
        assert "Undid" in win.status_bar.currentMessage()
        _assert_undo_redo_sync(win, can_undo=False, can_redo=True)

        insp.btn_geom_redo.click()
        app.processEvents()
        assert len(ctrl.list_geometries()) == 1
        assert "Redid" in win.status_bar.currentMessage()
        _assert_undo_redo_sync(win, can_undo=True, can_redo=False)

        # 5. Menu Undo and Redo actions work (same target invoked by Ctrl+Alt+Z / Ctrl+Alt+Y)
        win.menu_bar.act_geometry_undo.trigger()
        app.processEvents()
        assert len(ctrl.list_geometries()) == 0
        _assert_undo_redo_sync(win, can_undo=False, can_redo=True)

        win.menu_bar.act_geometry_redo.trigger()
        app.processEvents()
        assert len(ctrl.list_geometries()) == 1
        _assert_undo_redo_sync(win, can_undo=True, can_redo=False)

        line_id = ctrl.list_geometries()[0].geometry_id

        # 7. Numeric refinement creates exactly one history entry
        before_depth = len(ctrl.manager._undo_stack)
        ctrl.select_geometry(line_id)
        app.processEvents()
        _select_combo_by_data(insp.cmb_ref_unit, MeasurementUnit.PIXEL)
        insp.txt_ref_line_length.setText("150.0")
        insp.txt_ref_line_angle.setText("0.0")
        insp.btn_ref_preview.click()
        app.processEvents()
        insp.btn_ref_apply.click()
        app.processEvents()
        assert len(ctrl.manager._undo_stack) == before_depth + 1
        refined = ctrl.get_geometry(line_id)
        assert isinstance(refined, LineGeometry) and math.isclose(refined.end.x, 200.0, abs_tol=1e-6)
        _assert_undo_redo_sync(win, can_undo=True, can_redo=False)

        # 8. Appearance modification creates exactly one history entry
        before_depth = len(ctrl.manager._undo_stack)
        insp.tabs.setCurrentWidget(insp.tab_object)
        app.processEvents()
        # Buttons remain visible across tabs
        assert insp.btn_geom_undo.isVisible() is True
        insp.spn_obj_line_width.setValue(3.0)
        insp.spn_obj_line_width.editingFinished.emit()
        app.processEvents()
        assert len(ctrl.manager._undo_stack) == before_depth + 1
        _select_combo_by_data(insp.cmb_obj_line_pattern, GeometryLinePattern.DASHED)
        insp.cmb_obj_line_pattern.activated.emit(insp.cmb_obj_line_pattern.currentIndex())
        app.processEvents()
        assert len(ctrl.manager._undo_stack) == before_depth + 2
        _assert_undo_redo_sync(win, can_undo=True, can_redo=False)

        # 9. Reference dimension assignment creates exactly one history entry
        before_depth = len(ctrl.manager._undo_stack)
        insp.tabs.setCurrentWidget(insp.tab_reference)
        app.processEvents()
        insp.txt_refdim_value.setText("75.0")
        insp.btn_refdim_assign.click()
        app.processEvents()
        assert len(ctrl.manager._undo_stack) == before_depth + 1
        assert ctrl.get_geometry(line_id).reference_dimension is not None
        _assert_undo_redo_sync(win, can_undo=True, can_redo=False)

        # 10. Interactive geometry creation creates exactly one history entry
        before_depth = len(ctrl.manager._undo_stack)
        win.left_toolbar._geometry_buttons[GeometryToolMode.POINT].click()
        app.processEvents()
        _click_img(win, 250.0, 250.0)
        assert len(ctrl.list_geometries()) == 2
        assert len(ctrl.manager._undo_stack) == before_depth + 1
        pt_geom = [g for g in ctrl.list_geometries() if isinstance(g, PointGeometry)][0]
        _assert_undo_redo_sync(win, can_undo=True, can_redo=False)

        # 11. Deletion creates exactly one history entry
        before_depth = len(ctrl.manager._undo_stack)
        win.viewport.geometry_delete_requested.emit(pt_geom.geometry_id)
        app.processEvents()
        assert len(ctrl.list_geometries()) == 1
        assert len(ctrl.manager._undo_stack) == before_depth + 1
        insp.btn_geom_undo.click()
        app.processEvents()
        assert len(ctrl.list_geometries()) == 2
        _assert_undo_redo_sync(win, can_undo=True, can_redo=True)

        # 14 & 15. Strict isolation between Geometry Undo/Redo and Measurement Undo/Redo
        meas_rec = win.measurement_controller._on_viewport_points_completed(
            MeasurementToolType.DISTANCE,
            [Point2D(10.0, 10.0), Point2D(110.0, 10.0)],
        )
        assert meas_rec is not None
        assert len(win.measurement_engine.records) == 1
        geom_count_before = len(ctrl.list_geometries())

        # Geometry Undo must NOT touch measurement records
        insp.btn_geom_undo.click()
        app.processEvents()
        assert len(ctrl.list_geometries()) == geom_count_before - 1
        assert len(win.measurement_engine.records) == 1

        # Geometry Redo must NOT touch measurement records
        insp.btn_geom_redo.click()
        app.processEvents()
        assert len(ctrl.list_geometries()) == geom_count_before
        assert len(win.measurement_engine.records) == 1

        # Measurement Undo (Edit -> Undo / Ctrl+Z) must NOT touch geometry
        win.menu_bar.undo_requested.emit()
        app.processEvents()
        assert len(win.measurement_engine.records) == 0
        assert len(ctrl.list_geometries()) == geom_count_before

        # Measurement Redo (Edit -> Redo / Ctrl+Y) must NOT touch geometry
        win.menu_bar.redo_requested.emit()
        app.processEvents()
        assert len(win.measurement_engine.records) == 1
        assert len(ctrl.list_geometries()) == geom_count_before

        # 13. Saving preserves active-session history
        depth_before_save = len(ctrl.manager._undo_stack)
        assert ctrl.save_active_geometry() is True
        assert len(ctrl.manager._undo_stack) == depth_before_save
        _assert_undo_redo_sync(win, can_undo=True, can_redo=True)

        # 12. Image switching resets history controls to disabled
        ctrl.switch_active_image(meta2, save_pending=False)
        app.processEvents()
        _assert_undo_redo_sync(win, can_undo=False, can_redo=False)
    finally:
        win.close()
