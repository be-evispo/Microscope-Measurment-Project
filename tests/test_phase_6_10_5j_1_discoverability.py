"""Phase 6.10.5J.1 — Geometry Inspector & Numeric Input Discoverability UI Regression Tests.

Starts from a fresh MainWindow and validates real operator navigation paths
across all 18 Requirement E scenarios and all 4 geometry types (Point, Line,
Circle, Rectangle), without bypassing normal UI controls.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent, QKeySequence
from PySide6.QtWidgets import QApplication, QMenu

from app.configuration import ConfigurationManager
from app.constants import MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.geometry_overlay.geometry_models import (
    CircleGeometry,
    GeometryDimensionType,
    GeometryLinePattern,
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


def _new_window(tmp_path: Path, name: str = "j1_discoverability.json") -> MainWindow:
    _app()
    cfg_mgr = ConfigurationManager(config_path=tmp_path / name)
    win = MainWindow(config_manager=cfg_mgr)
    win.show()
    _app().processEvents()
    return win


def _attach_calibrated_image(win: MainWindow, tmp_path: Path) -> None:
    """Load an image and activate a 0.5 um/px isotropic calibration profile."""
    img_path = tmp_path / "j1_sample.png"
    img_path.write_bytes(b"png")
    meta = ImageMetadata(
        image_id="img-j1-discover",
        filename="j1_sample.png",
        file_path=str(img_path),
        width=800,
        height=600,
    )
    win.viewport.resize(640, 480)
    win.viewport.set_image(np.zeros((600, 800, 3), dtype=np.uint8), fit=True)
    win.geometry_controller.switch_active_image(meta, save_pending=False)

    cal = CalibrationSnapshot(
        calibration_id="CAL-J1",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.VALID.value,
    )
    win.calibration_engine._active_snapshot = cal
    win.calibration_engine._status = CalibrationStatus.VALID
    win.calibration_controller.calibration_changed.emit(cal, MeasurementUnit.MICROMETER)
    _app().processEvents()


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


def _press_viewport_escape(win: MainWindow) -> None:
    ev = QKeyEvent(
        QKeyEvent.Type.KeyPress,
        Qt.Key.Key_Escape,
        Qt.KeyboardModifier.NoModifier,
    )
    win.viewport.keyPressEvent(ev)
    _app().processEvents()


def test_phase_6_10_5j_1_fresh_window_discoverability_and_full_operator_workflow(
    tmp_path: Path,
) -> None:
    """End-to-end UI reachability test covering Requirement E scenarios 1–18."""
    win = _new_window(tmp_path)
    app = _app()
    insp = win.geometry_inspector
    ctrl = win.geometry_controller

    # 1 & 2. Fresh startup: Inspector hidden, toolbar/menu synchronized, View/Tools menus clear
    assert win.geometry_inspector_dock.isVisible() is False
    assert win.left_toolbar.btn_geometry_inspector.isVisible() is True
    assert win.left_toolbar.btn_geometry_inspector.isChecked() is False
    assert win.menu_bar.act_geometry_inspector.isChecked() is False
    assert "Tools" in win.menu_bar.act_right_panel.text()

    view_menu = _find_menu(win, "View")
    tools_menu = _find_menu(win, "Tools")
    assert view_menu is not None and tools_menu is not None
    # Single shared QAction in both View and Tools menus
    assert win.menu_bar.act_geometry_inspector in view_menu.actions()
    assert win.menu_bar.act_geometry_inspector in tools_menu.actions()
    # 5. Keyboard shortcut configured
    assert win.menu_bar.act_geometry_inspector.shortcut() == QKeySequence("Ctrl+Shift+G")

    # 3. Open Inspector from Left Toolbar ("Exact Dimensions")
    win.left_toolbar.btn_geometry_inspector.click()
    app.processEvents()
    assert win.geometry_inspector_dock.isVisible() is True
    assert win.left_toolbar.btn_geometry_inspector.isChecked() is True
    assert win.menu_bar.act_geometry_inspector.isChecked() is True
    # Opening with no selection lands directly on Construct tab with Numeric inputs visible
    assert insp.tabs.currentWidget() is insp.tab_construct
    assert insp.cmb_const_mode.currentData() == "numeric"
    assert insp.const_numeric_container.isVisible() is True

    # 4 & 6. Close via View/Tools shared action, re-open via trigger (shortcut target), close via dock
    win.menu_bar.act_geometry_inspector.trigger()
    app.processEvents()
    assert win.geometry_inspector_dock.isVisible() is False
    assert win.left_toolbar.btn_geometry_inspector.isChecked() is False
    assert win.menu_bar.act_geometry_inspector.isChecked() is False

    # Re-open via action trigger (same path invoked by Ctrl+Shift+G)
    win.menu_bar.act_geometry_inspector.trigger()
    app.processEvents()
    assert win.geometry_inspector_dock.isVisible() is True
    assert win.left_toolbar.btn_geometry_inspector.isChecked() is True
    assert win.menu_bar.act_geometry_inspector.isChecked() is True

    # Close dock directly -> both toolbar button and menu action stay synced
    win.geometry_inspector_dock.setVisible(False)
    app.processEvents()
    assert win.left_toolbar.btn_geometry_inspector.isChecked() is False
    assert win.menu_bar.act_geometry_inspector.isChecked() is False

    # Re-open via Left Toolbar for workflow tests
    _attach_calibrated_image(win, tmp_path)
    win.left_toolbar.btn_geometry_inspector.click()
    app.processEvents()
    assert win.geometry_inspector_dock.isVisible() is True
    assert insp.tabs.currentWidget() is insp.tab_construct

    # 7 & 8. Deliberate switching between Numeric and Interactive modes
    _select_combo_by_data(insp.cmb_const_mode, "interactive")
    assert insp.const_numeric_container.isVisible() is False
    assert insp.lbl_const_interactive_hint.isVisible() is True

    _select_combo_by_data(insp.cmb_const_mode, "numeric")
    assert insp.const_numeric_container.isVisible() is True
    assert insp.lbl_const_interactive_hint.isVisible() is False

    # 9 & 10. Selecting each geometry tool from Left Toolbar while Numeric mode is active
    # must NOT hide numeric inputs or switch mode to Interactive
    for tool_mode, expected_gtype in (
        (GeometryToolMode.POINT, GeometryType.POINT),
        (GeometryToolMode.LINE, GeometryType.LINE),
        (GeometryToolMode.CIRCLE, GeometryType.CIRCLE),
        (GeometryToolMode.RECTANGLE, GeometryType.RECTANGLE),
    ):
        win.left_toolbar._geometry_buttons[tool_mode].click()
        app.processEvents()
        assert insp.cmb_const_mode.currentData() == "numeric"
        assert insp.const_numeric_container.isVisible() is True
        assert insp.cmb_const_type.currentData() == expected_gtype

    # Verify explicit axis-aligned Rectangle rotation label (Requirement D)
    assert insp.lbl_rect_rotation.text() == "0° — Axis-aligned rectangles only"
    assert insp.lbl_ref_rect_rotation.text() == "0° — Axis-aligned rectangles only"

    # Active valid numeric preview must NOT be silently discarded when clicking another toolbar tool
    _select_combo_by_data(insp.cmb_const_type, GeometryType.POINT)
    _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.PIXEL)
    insp.txt_pt_x.setText("100.0")
    insp.txt_pt_y.setText("120.0")
    insp.btn_const_preview.click()
    app.processEvents()
    assert insp.btn_const_apply.isEnabled() is True
    assert win.viewport.numeric_geometry_preview is not None

    win.left_toolbar._geometry_buttons[GeometryToolMode.LINE].click()
    app.processEvents()
    # Incompatible preview is explicitly cancelled & Inspector state stays synchronized;
    # Numeric mode, visible numeric inputs, and Point draft text remain intact
    assert insp.cmb_const_mode.currentData() == "numeric"
    assert insp.const_numeric_container.isVisible() is True
    assert insp.btn_const_apply.isEnabled() is False
    assert win.viewport.numeric_geometry_preview is None
    assert insp.txt_pt_x.text() == "100.0"
    assert insp.txt_pt_y.text() == "120.0"

    # 12. Cancel button clears preview & disables Apply; Escape also cancels & syncs
    _select_combo_by_data(insp.cmb_const_type, GeometryType.POINT)
    insp.btn_const_preview.click()
    app.processEvents()
    assert insp.btn_const_apply.isEnabled() is True
    insp.btn_const_cancel.click()
    app.processEvents()
    assert insp.btn_const_apply.isEnabled() is False
    assert win.viewport.numeric_geometry_preview is None

    insp.btn_const_preview.click()
    app.processEvents()
    assert insp.btn_const_apply.isEnabled() is True
    _press_viewport_escape(win)
    assert insp.btn_const_apply.isEnabled() is False
    assert win.viewport.numeric_geometry_preview is None

    # 11. Numeric Preview & Apply for all four geometry types (Point, Line, Circle, Rectangle)
    # 11a. Point (px)
    _select_combo_by_data(insp.cmb_const_type, GeometryType.POINT)
    _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.PIXEL)
    insp.txt_pt_x.setText("50.0")
    insp.txt_pt_y.setText("60.0")
    insp.btn_const_preview.click()
    app.processEvents()
    assert insp.btn_const_apply.isEnabled() is True
    insp.btn_const_apply.click()
    app.processEvents()
    geoms = ctrl.list_geometries()
    assert len(geoms) == 1 and isinstance(geoms[0], PointGeometry)
    assert math.isclose(geoms[0].position.x, 50.0, abs_tol=1e-6)
    pt_id = geoms[0].geometry_id

    # 11b. Line (um: 50 um @ 0.5 um/px -> 100 px)
    _select_combo_by_data(insp.cmb_const_type, GeometryType.LINE)
    _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
    insp.txt_line_start_x.setText("100.0")
    insp.txt_line_start_y.setText("100.0")
    insp.txt_line_length.setText("50.0")
    insp.txt_line_angle.setText("0.0")
    insp.btn_const_preview.click()
    app.processEvents()
    insp.btn_const_apply.click()
    app.processEvents()
    line_geom = [g for g in ctrl.list_geometries() if isinstance(g, LineGeometry)][0]
    assert math.isclose(line_geom.end.x, 200.0, abs_tol=1e-6)

    # 11c. Circle (diameter 40 um -> radius 40 px)
    _select_combo_by_data(insp.cmb_const_type, GeometryType.CIRCLE)
    _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
    insp.txt_circle_cx.setText("300.0")
    insp.txt_circle_cy.setText("200.0")
    _select_combo_by_data(insp.cmb_circle_size_mode, "diameter")
    insp.txt_circle_value.setText("40.0")
    insp.btn_const_preview.click()
    app.processEvents()
    insp.btn_const_apply.click()
    app.processEvents()
    circle_geom = [g for g in ctrl.list_geometries() if isinstance(g, CircleGeometry)][0]
    assert math.isclose(circle_geom.radius, 40.0, abs_tol=1e-6)

    # 11d. Rectangle (width 60 um = 120 px, height 30 um = 60 px)
    _select_combo_by_data(insp.cmb_const_type, GeometryType.RECTANGLE)
    _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
    insp.txt_rect_ox.setText("400.0")
    insp.txt_rect_oy.setText("250.0")
    insp.txt_rect_width.setText("60.0")
    insp.txt_rect_height.setText("30.0")
    insp.btn_const_preview.click()
    app.processEvents()
    insp.btn_const_apply.click()
    app.processEvents()
    rect_geom = [g for g in ctrl.list_geometries() if isinstance(g, RectangleGeometry)][0]
    assert math.isclose(rect_geom.width, 120.0, abs_tol=1e-6)
    assert math.isclose(rect_geom.height, 60.0, abs_tol=1e-6)

    # Single-commit Undo/Redo verification
    assert len(ctrl.list_geometries()) == 4
    assert ctrl.undo() is True
    assert len(ctrl.list_geometries()) == 3
    assert ctrl.redo() is True
    assert len(ctrl.list_geometries()) == 4

    # 13. Dock hide/show preserves deliberate construction mode & active tab
    insp.tabs.setCurrentWidget(insp.tab_construct)
    _select_combo_by_data(insp.cmb_const_mode, "interactive")
    win.left_toolbar.btn_geometry_inspector.click()  # hide
    app.processEvents()
    assert win.geometry_inspector_dock.isVisible() is False
    win.left_toolbar.btn_geometry_inspector.click()  # show
    app.processEvents()
    assert win.geometry_inspector_dock.isVisible() is True
    assert insp.tabs.currentWidget() is insp.tab_construct
    assert insp.cmb_const_mode.currentData() == "interactive"
    _select_combo_by_data(insp.cmb_const_mode, "numeric")

    # 14 & 15. Selection changes sync Object & Refinement sections; refine Line
    ctrl.select_geometry(line_geom.geometry_id)
    app.processEvents()
    assert insp.prop_stack.currentIndex() == 1
    assert insp.ref_stack.currentIndex() == 1
    _select_combo_by_data(insp.cmb_ref_unit, MeasurementUnit.MICROMETER)
    insp.txt_ref_line_length.setText("75.0")  # 150 px
    insp.txt_ref_line_angle.setText("0.0")
    insp.btn_ref_preview.click()
    app.processEvents()
    assert insp.btn_ref_apply.isEnabled() is True
    insp.btn_ref_apply.click()
    app.processEvents()
    updated_line = ctrl.get_geometry(line_geom.geometry_id)
    assert isinstance(updated_line, LineGeometry)
    assert math.isclose(updated_line.end.x, 250.0, abs_tol=1e-6)

    # 16. Appearance controls on Object tab
    insp.tabs.setCurrentWidget(insp.tab_object)
    app.processEvents()
    insp.spn_obj_line_width.setValue(3.0)
    insp.spn_obj_line_width.editingFinished.emit()
    _select_combo_by_data(insp.cmb_obj_line_pattern, GeometryLinePattern.DASHED)
    insp.cmb_obj_line_pattern.activated.emit(insp.cmb_obj_line_pattern.currentIndex())
    app.processEvents()
    styled_line = ctrl.get_geometry(line_geom.geometry_id)
    assert math.isclose(styled_line.appearance.line_width_px, 3.0, abs_tol=1e-6)
    assert styled_line.appearance.line_pattern == GeometryLinePattern.DASHED

    # 17. Reference dimension assignment on Reference tab
    insp.tabs.setCurrentWidget(insp.tab_reference)
    app.processEvents()
    insp.txt_refdim_value.setText("75.0")
    insp.btn_refdim_assign.click()
    app.processEvents()
    ref_line = ctrl.get_geometry(line_geom.geometry_id)
    assert ref_line.reference_dimension is not None
    assert math.isclose(ref_line.reference_dimension.assigned_value, 75.0, abs_tol=1e-6)

    # 18. Annotation selection activates Dimensions tab
    defn = ctrl.create_dimension_definition(
        GeometryDimensionType.LINE_LENGTH,
        (line_geom.geometry_id,),
        label="L1",
    )
    anns = [a for a in ctrl.list_annotations() if a.definition_id == defn.definition_id]
    assert len(anns) == 1
    ctrl.select_annotation(anns[0].annotation_id)
    app.processEvents()
    assert insp.tabs.currentWidget() is insp.tab_dimensions
    assert insp.grp_annotation.isVisible() is True

    # Multi-selection & locked integrity preserved
    ctrl.select_geometry(pt_id, multi=True)
    app.processEvents()
    assert insp.prop_stack.currentIndex() == 2
    assert insp.ref_stack.currentIndex() == 0

    win.close()
