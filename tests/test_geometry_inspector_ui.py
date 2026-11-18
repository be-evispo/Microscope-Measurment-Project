"""UI & interaction tests for GeometryInspectorPanel and Ctrl+Click multi-selection (Phase 5C.3.2)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.calibration.calibration_profile import CalibrationProfile
from core.geometry_overlay import GeometryDimensionType, RectangleGeometry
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


def _vp_point(win: MainWindow, img_x: float, img_y: float) -> QPointF:
    vp = win.viewport.transform.image_to_viewport(img_x, img_y)
    return QPointF(vp.x, vp.y)


def _mouse_press(
    win: MainWindow,
    pos: QPointF,
    *,
    button: Qt.MouseButton = Qt.MouseButton.LeftButton,
    modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
) -> None:
    ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        pos,
        pos,
        button,
        button,
        modifiers,
    )
    win.viewport.mousePressEvent(ev)


def _mouse_move(win: MainWindow, pos: QPointF) -> None:
    ev = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        pos,
        pos,
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    win.viewport.mouseMoveEvent(ev)


def _mouse_release(
    win: MainWindow,
    pos: QPointF,
    *,
    modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
) -> None:
    ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        pos,
        pos,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        modifiers,
    )
    win.viewport.mouseReleaseEvent(ev)


def _key_press(win: MainWindow, key: Qt.Key) -> None:
    ev = QKeyEvent(QKeyEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
    win.viewport.keyPressEvent(ev)


def _new_window(tmp_path: Path, name: str = "insp.json") -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / name)
    win = MainWindow(config_manager=cfg)
    win.resize(1024, 720)
    win.viewport.resize(500, 400)
    win.viewport.set_image(np.zeros((400, 400, 3), dtype=np.uint8), fit=True)
    return win


# ---------------------------------------------------------------------------
# 1. Dock, Menu & Layout Invariants
# ---------------------------------------------------------------------------


def test_dock_menu_sync_and_layout_invariants(tmp_path: Path) -> None:
    win = _new_window(tmp_path, "dock.json")
    win.show()
    assert win.geometry_inspector_dock.isVisible() is False
    assert win.menu_bar.act_geometry_inspector.isChecked() is False
    assert win.inspection_dock.isVisible() is False
    assert win.right_toolbar.tabs.count() == 4

    # Menu toggles dock
    win.menu_bar.act_geometry_inspector.setChecked(True)
    assert win.geometry_inspector_dock.isVisible() is True
    assert win.inspection_dock.isVisible() is False

    # Dock close syncs menu action
    win.geometry_inspector_dock.setVisible(False)
    assert win.menu_bar.act_geometry_inspector.isChecked() is False
    win.close()


# ---------------------------------------------------------------------------
# 2. Object Properties, Locking, Color, Visibility
# ---------------------------------------------------------------------------


def test_inspector_object_properties_editing_and_locking(tmp_path: Path) -> None:
    win = _new_window(tmp_path, "props.json")
    insp = win.geometry_inspector

    # 0 selection
    assert insp.prop_stack.currentIndex() == 0
    assert insp.lbl_no_selection.text() == "Select a geometry object"

    # Single selection
    r1 = win.geometry_controller.create_rectangle(
        Point2D(20.0, 30.0), 40.0, 50.0, label="Box1", select=True
    )
    assert insp.prop_stack.currentIndex() == 1
    assert insp.txt_obj_name.text() == "Box1"
    assert insp.lbl_obj_type.text() == "Rectangle"

    # Name edit
    insp.txt_obj_name.setText("BoxRenamed")
    insp._on_name_editing_finished()
    assert win.geometry_controller.get_geometry(r1.geometry_id).label == "BoxRenamed"

    # Color edit via QColorDialog
    with patch("ui.geometry_inspector.QColorDialog.getColor", return_value=QColor("#10B981")):
        insp.btn_obj_color.click()
    assert win.geometry_controller.get_geometry(r1.geometry_id).color.lower() == "#10b981"

    # Lock disables name & color editing
    insp.chk_obj_locked.setChecked(True)
    assert win.geometry_controller.get_geometry(r1.geometry_id).locked is True
    assert insp.txt_obj_name.isEnabled() is False
    assert insp.btn_obj_color.isEnabled() is False

    # Unlock & hide
    insp.chk_obj_locked.setChecked(False)
    assert insp.txt_obj_name.isEnabled() is True
    insp.chk_obj_visible.setChecked(False)
    assert win.geometry_controller.get_geometry(r1.geometry_id).visible is False
    win.close()


# ---------------------------------------------------------------------------
# 3. Ctrl+Click Multi-Selection & Explicit Dimension Creation / Table States
# ---------------------------------------------------------------------------


def test_ctrl_click_multiselect_and_dimension_inspector_workflow(tmp_path: Path) -> None:
    win = _new_window(tmp_path, "multi.json")
    c1 = win.geometry_controller.create_circle(Point2D(80.0, 100.0), 20.0, label="C1")
    c2 = win.geometry_controller.create_circle(Point2D(180.0, 100.0), 15.0, label="C2")
    hidden_pt = win.geometry_controller.create_point(Point2D(300.0, 300.0), label="Hid")
    win.geometry_controller.set_visibility(hidden_pt.geometry_id, False)

    win.viewport.set_geometry_tool(GeometryToolMode.SELECT)
    insp = win.geometry_inspector

    # Plain click selects C1
    _mouse_press(win, _vp_point(win, 80.0, 100.0))
    _mouse_release(win, _vp_point(win, 80.0, 100.0))
    assert win.geometry_controller.selected_ids == [c1.geometry_id]

    # Ctrl+Click C2 adds C2 WITHOUT moving C2
    _mouse_press(
        win, _vp_point(win, 180.0, 100.0), modifiers=Qt.KeyboardModifier.ControlModifier
    )
    _mouse_move(win, _vp_point(win, 220.0, 140.0))
    _mouse_release(
        win, _vp_point(win, 220.0, 140.0), modifiers=Qt.KeyboardModifier.ControlModifier
    )
    assert win.geometry_controller.selected_ids == [c1.geometry_id, c2.geometry_id]
    assert win.geometry_controller.get_geometry(c2.geometry_id).center == Point2D(180.0, 100.0)

    # Inspector multi-selection exposes BOTH Center Distance and Edge Clearance explicitly
    assert insp.prop_stack.currentIndex() == 2
    combo_types = [insp.cmb_dim_type.itemData(i) for i in range(insp.cmb_dim_type.count())]
    assert GeometryDimensionType.CIRCLE_CENTER_DISTANCE in combo_types
    assert GeometryDimensionType.CIRCLE_EDGE_CLEARANCE in combo_types

    # Explicitly select Edge Clearance and create
    ec_idx = combo_types.index(GeometryDimensionType.CIRCLE_EDGE_CLEARANCE)
    insp.cmb_dim_type.setCurrentIndex(ec_idx)
    insp.txt_dim_label.setText("Gap1")
    insp.btn_create_dim.click()

    assert insp.dim_table.rowCount() == 1
    assert insp.dim_table.item(0, 0).text() == "Gap1"
    assert insp.dim_table.item(0, 4).text() == "Uncalibrated"

    # Inline rename in table
    insp.dim_table.item(0, 0).setText("GapRenamed")
    assert win.geometry_controller.list_dimension_definitions()[0].label == "GapRenamed"

    # Anisotropic calibration shows Ambiguous on circle edge clearance
    aniso = CalibrationSnapshot(
        calibration_id="CSNAP-AN",
        scale_x_um_per_pixel=1.0,
        scale_y_um_per_pixel=2.0,
        calibration_status=CalibrationStatus.VALID.value,
    )
    win.geometry_controller.on_calibration_changed(aniso, MeasurementUnit.MICROMETER)
    assert insp.dim_table.item(0, 6).text() == "Anisotropic"

    # Valid isotropic calibration shows physical value
    cal = CalibrationProfile(
        profile_id="CAL-UI",
        profile_name="2um",
        reference_distance=20.0,
        pixel_distance=10.0,
        unit=MeasurementUnit.MICROMETER,
    )
    win.calibration_engine.register_profile(cal, set_active=True, save=False)
    win.calibration_controller._recalculate_and_sync_all()
    assert insp.dim_table.item(0, 6).text() == "Valid"
    assert float(insp.dim_table.item(0, 4).text()) == pytest.approx(130.0)

    # Ctrl+Click C1 removes C1 from selection; Ctrl+Click empty space preserves C2
    _mouse_press(
        win, _vp_point(win, 80.0, 100.0), modifiers=Qt.KeyboardModifier.ControlModifier
    )
    _mouse_release(
        win, _vp_point(win, 80.0, 100.0), modifiers=Qt.KeyboardModifier.ControlModifier
    )
    assert win.geometry_controller.selected_ids == [c2.geometry_id]

    _mouse_press(
        win, _vp_point(win, 10.0, 10.0), modifiers=Qt.KeyboardModifier.ControlModifier
    )
    _mouse_release(
        win, _vp_point(win, 10.0, 10.0), modifiers=Qt.KeyboardModifier.ControlModifier
    )
    assert win.geometry_controller.selected_ids == [c2.geometry_id]

    # Escape clears selection
    _key_press(win, Qt.Key.Key_Escape)
    assert win.geometry_controller.selected_ids == []

    # Hidden point excluded from selection
    _mouse_press(win, _vp_point(win, 300.0, 300.0))
    _mouse_release(win, _vp_point(win, 300.0, 300.0))
    assert win.geometry_controller.selected_ids == []

    # Delete C2 -> table shows Invalid Reference
    win.geometry_controller.delete_geometry(c2.geometry_id)
    assert insp.dim_table.item(0, 6).text() == "Invalid Ref" or insp.dim_table.item(0, 6).text() == "Invalid Reference"

    # Image switch clears inspector cleanly
    win.geometry_controller.switch_active_image(
        ImageMetadata(image_id="IMG-NEW", filename="new.png", width=400, height=400),
        save_pending=False,
    )
    assert insp.dim_table.rowCount() == 0
    assert insp.prop_stack.currentIndex() == 0
    win.close()
