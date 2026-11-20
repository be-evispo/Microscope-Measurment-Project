"""Phase 6.10.5H.3: End-to-End Geometry Inspector Integration & Cross-Subsystem Validation."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QScrollArea

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.drafting_assistance import OrthoSettings, SnapSettings, TrackingSettings
from core.geometry_overlay import (
    CircleGeometry,
    GeometryAppearance,
    GeometryDimensionType,
    GeometryLinePattern,
    GeometryType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    ReferenceDimensionProperty,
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


def _select_combo_by_data(cmb, target_data) -> None:
    for idx in range(cmb.count()):
        if cmb.itemData(idx) == target_data:
            cmb.setCurrentIndex(idx)
            return
    raise AssertionError(f"ComboBox missing {target_data!r}")


def _new_window_with_project(tmp_path: Path) -> tuple[MainWindow, ImageMetadata, ImageMetadata]:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "phase_6_10_5h3.json")
    win = MainWindow(config_manager=cfg)
    win.resize(1280, 760)
    win.viewport.resize(600, 480)

    img1_path = tmp_path / "img1.png"
    img1_path.write_bytes(b"img-1-payload")
    img2_path = tmp_path / "img2.png"
    img2_path.write_bytes(b"img-2-payload")

    win.viewport.set_image(np.zeros((480, 600, 3), dtype=np.uint8), fit=False)
    meta1 = ImageMetadata(
        image_id="IMG-5H3-1",
        filename="img1.png",
        file_path=img1_path,
        width=600,
        height=480,
        extra_attributes={"content_hash": "h-5h3-1"},
    )
    meta2 = ImageMetadata(
        image_id="IMG-5H3-2",
        filename="img2.png",
        file_path=img2_path,
        width=600,
        height=480,
        extra_attributes={"content_hash": "h-5h3-2"},
    )
    proj = win.project_controller.project_repo.create_project("Phase 6.10.5H.3")
    win.project_controller.image_repo.upsert(meta1, project_id=proj.project_id)
    win.project_controller.image_repo.upsert(meta2, project_id=proj.project_id)
    win.geometry_controller.switch_active_image(meta1, save_pending=False)
    return win, meta1, meta2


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


def test_end_to_end_four_tabs_workflows_cross_subsystem_and_persistence(tmp_path: Path) -> None:
    win, meta1, meta2 = _new_window_with_project(tmp_path)
    ctrl = win.geometry_controller
    insp = win.geometry_inspector

    # Set valid isotropic calibration (0.5 um/px)
    cal = CalibrationSnapshot(
        calibration_id="CAL-5H3",
        version=2,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.VALID.value,
    )
    win.calibration_engine._active_snapshot = cal
    win.calibration_engine._status = CalibrationStatus.VALID
    win.calibration_controller.calibration_changed.emit(cal, MeasurementUnit.MICROMETER)

    # 1. Verify 4-tab structure & state preservation across tab switching
    assert [insp.tabs.tabText(i) for i in range(4)] == ["Object", "Construct", "Reference", "Dimensions"]
    for i in range(4):
        assert isinstance(insp.tabs.widget(i), QScrollArea)
        assert insp.tabs.widget(i).widgetResizable() is True

    # Workflow A: Interactive geometry creation with OSNAP + Ortho + OST enabled
    win.viewport.set_osnap_settings(SnapSettings(enabled=True))
    win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
    win.viewport.set_tracking_settings(TrackingSettings(enabled=True))
    win.viewport.set_geometry_tool(GeometryToolMode.LINE)
    # Phase 6.10.5J.1 (J-02): toolbar selection syncs geometry type without forcing Interactive mode
    assert insp.cmb_const_mode.currentData() == "numeric"
    assert insp.cmb_const_type.currentData() == GeometryType.LINE
    _click_img(win, 40.0, 40.0)
    _click_img(win, 140.0, 42.0)  # Ortho constrains to horizontal (y=40.0)
    assert len(ctrl.list_geometries()) == 1
    interactive_line = ctrl.list_geometries()[0]
    assert isinstance(interactive_line, LineGeometry)
    assert math.isclose(interactive_line.end.y, 40.0, abs_tol=1e-6)
    assert ctrl.selected_ids == [interactive_line.geometry_id]

    # Workflow B: Numeric construction (Point + Circle + Rectangle) + tab switch state preservation
    _select_combo_by_data(insp.cmb_const_mode, "numeric")
    _select_combo_by_data(insp.cmb_const_type, GeometryType.CIRCLE)
    _select_combo_by_data(insp.cmb_const_unit, MeasurementUnit.MICROMETER)
    insp.txt_circle_cx.setText("200.0")
    insp.txt_circle_cy.setText("200.0")
    _select_combo_by_data(insp.cmb_circle_size_mode, "diameter")
    insp.txt_circle_value.setText("40.0")  # 40 um -> 80 px diameter -> 40 px radius
    insp.tabs.setCurrentIndex(0)
    insp.tabs.setCurrentIndex(1)
    assert insp.txt_circle_value.text() == "40.0"
    insp.btn_const_preview.click()
    assert win.viewport.numeric_geometry_preview is not None
    insp.btn_const_apply.click()
    assert len(ctrl.list_geometries()) == 2
    circle = ctrl.list_geometries()[1]
    assert isinstance(circle, CircleGeometry)
    assert math.isclose(circle.radius, 40.0, rel_tol=1e-9)

    # Workflow C: Numeric refinement + anchor preservation + Undo/Redo
    ctrl.select_geometry(interactive_line.geometry_id)
    _select_combo_by_data(insp.cmb_ref_unit, MeasurementUnit.MICROMETER)
    insp.txt_ref_line_length.setText("60.0")  # 60 um -> 120 px
    insp.txt_ref_line_angle.setText("0.0")
    insp.btn_ref_preview.click()
    insp.btn_ref_apply.click()
    refined_line = ctrl.get_geometry(interactive_line.geometry_id)
    assert isinstance(refined_line, LineGeometry)
    assert refined_line.start == Point2D(40.0, 40.0)
    assert math.isclose(refined_line.end.x, 160.0, rel_tol=1e-9)

    # Workflow D: Appearance adjustment (1 Undo per edit, no coordinate mutation)
    undo_before_app = len(ctrl.manager._undo_stack)
    insp.spn_obj_line_width.setValue(3.2)
    insp.spn_obj_line_width.editingFinished.emit()
    insp.cmb_obj_line_pattern.setCurrentIndex(1)
    insp.cmb_obj_line_pattern.activated.emit(1)
    insp.sld_obj_opacity.setSliderDown(True)
    insp.sld_obj_opacity.setValue(65)
    insp.sld_obj_opacity.setSliderDown(False)
    assert len(ctrl.manager._undo_stack) == undo_before_app + 3
    app_line = ctrl.get_geometry(interactive_line.geometry_id)
    assert app_line.appearance == GeometryAppearance(
        line_width_px=3.2,
        line_pattern=GeometryLinePattern.DASHED,
        opacity=0.65,
    )
    assert app_line.end == Point2D(160.0, 40.0)

    # Workflow E: Reference dimension assignment
    _select_combo_by_data(insp.cmb_refdim_property, ReferenceDimensionProperty.LENGTH)
    insp.txt_refdim_value.setText("60.0")
    _select_combo_by_data(insp.cmb_refdim_unit, MeasurementUnit.MICROMETER)
    insp.txt_refdim_cert.setText("CERT-5H3-99")
    insp.txt_refdim_uncertainty.setText("0.2")
    insp.btn_refdim_assign.click()
    ref_line = ctrl.get_geometry(interactive_line.geometry_id)
    assert ref_line.reference_dimension is not None
    assert ref_line.reference_dimension.certificate_reference == "CERT-5H3-99"
    assert ref_line.reference_dimension.calibration_id == "CAL-5H3"

    # Workflow F: Derived dimension + annotation selection auto-switches to Dimensions tab
    pt_a = ctrl.create_point(Point2D(40.0, 40.0))
    pt_b = ctrl.create_point(Point2D(160.0, 40.0))
    defn = ctrl.create_dimension_definition(
        GeometryDimensionType.POINT_TO_POINT_DISTANCE,
        (pt_a.geometry_id, pt_b.geometry_id),
        label="Span",
    )
    anns = ctrl.list_annotations()
    ann = next(a for a in anns if a.definition_id == defn.definition_id)
    insp.tabs.setCurrentIndex(0)
    ctrl.select_annotation(ann.annotation_id)
    assert insp.tabs.currentWidget() is insp.tab_dimensions
    assert insp.grp_annotation.isVisibleTo(insp) is True

    # Cross-subsystem integrity: committed measurement unaffected by subsequent geometry refinement/deletion
    meas_rec = win.measurement_engine.create_and_add(
        MeasurementToolType.DISTANCE,
        [Point2D(40.0, 40.0), Point2D(160.0, 40.0)],
        calibration_snapshot=cal,
        target_unit=MeasurementUnit.MICROMETER,
    )
    assert math.isclose(meas_rec.physical_value or 0.0, 60.0, rel_tol=1e-9)

    ctrl.refine_geometry(interactive_line.geometry_id, length=80.0, angle_deg=0.0, unit=MeasurementUnit.MICROMETER, calibration=cal)
    assert math.isclose(meas_rec.physical_value or 0.0, 60.0, rel_tol=1e-9)
    assert win.calibration_engine.active_snapshot == cal

    # Persistence + Image isolation (switch to img2 and back to img1)
    assert ctrl.save_active_geometry() is True
    ctrl.switch_active_image(meta2, save_pending=False)
    assert len(ctrl.list_geometries()) == 0
    ctrl.switch_active_image(meta1, save_pending=False)
    reloaded = ctrl.get_geometry(interactive_line.geometry_id)
    assert isinstance(reloaded, LineGeometry)
    assert reloaded.appearance == GeometryAppearance(
        line_width_px=3.2,
        line_pattern=GeometryLinePattern.DASHED,
        opacity=0.65,
    )
    assert reloaded.reference_dimension is not None
    assert reloaded.reference_dimension.certificate_reference == "CERT-5H3-99"
    assert len(ctrl.list_dimension_definitions()) == 1

    # Signal efficiency: 1 mutation -> 1 viewport sync
    sync_count = 0
    orig_sync = win._sync_geometry_overlays_to_viewport

    def _count_sync(*args, **kwargs):
        nonlocal sync_count
        sync_count += 1
        return orig_sync(*args, **kwargs)

    win._sync_geometry_overlays_to_viewport = _count_sync  # type: ignore[method-assign]
    ctrl.create_rectangle(Point2D(10.0, 10.0), 30.0, 20.0)
    assert sync_count == 1
    win.close()
