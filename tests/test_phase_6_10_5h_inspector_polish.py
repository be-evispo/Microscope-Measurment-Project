"""Phase 6.10.5H.2 tests: Geometry Inspector Layout & Interaction Refinement."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QApplication, QScrollArea, QTabWidget

from app.configuration import ConfigurationManager
from app.constants import MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.geometry_overlay import GeometryType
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
    cfg = ConfigurationManager(config_path=tmp_path / "phase_6_10_5h.json")
    win = MainWindow(config_manager=cfg)
    win.resize(1280, 760)
    win.viewport.resize(600, 480)
    win.viewport.set_image(np.zeros((480, 600, 3), dtype=np.uint8), fit=False)
    meta = ImageMetadata(
        image_id="IMG-5H-1",
        filename="5h.png",
        width=600,
        height=480,
        extra_attributes={"content_hash": "h-5h-1"},
    )
    win.geometry_controller.switch_active_image(meta, save_pending=False)
    return win


def test_h01_four_tabs_scroll_areas_and_backward_compatible_attributes(tmp_path: Path) -> None:
    win = _new_window(tmp_path)
    insp = win.geometry_inspector

    assert isinstance(insp.tabs, QTabWidget)
    assert insp.tabs.count() == 4
    tab_names = [insp.tabs.tabText(i) for i in range(4)]
    assert tab_names == ["Object", "Construct", "Reference", "Dimensions"]

    for i in range(4):
        w = insp.tabs.widget(i)
        assert isinstance(w, QScrollArea)
        assert w.widgetResizable() is True

    # Verify section placement & backward-compatible public attributes
    assert insp.tab_object.isAncestorOf(insp.txt_obj_name)
    assert insp.tab_object.isAncestorOf(insp.spn_obj_line_width)
    assert insp.tab_object.isAncestorOf(insp.cmb_obj_line_pattern)
    assert insp.tab_object.isAncestorOf(insp.sld_obj_opacity)

    assert insp.tab_construct.isAncestorOf(insp.cmb_const_type)
    assert insp.tab_construct.isAncestorOf(insp.btn_const_apply)
    assert insp.tab_construct.isAncestorOf(insp.btn_ref_apply)

    assert insp.tab_reference.isAncestorOf(insp.btn_refdim_assign)
    assert insp.tab_reference.isAncestorOf(insp.txt_refdim_value)

    assert insp.tab_dimensions.isAncestorOf(insp.dim_table)
    assert insp.tab_dimensions.isAncestorOf(insp.grp_annotation)
    win.close()


def test_h02_h03_selection_change_and_undo_redo_clear_stale_previews(tmp_path: Path) -> None:
    win = _new_window(tmp_path)
    ctrl = win.geometry_controller
    insp = win.geometry_inspector

    l1 = ctrl.create_line(Point2D(20.0, 40.0), Point2D(100.0, 40.0), label="L1", select=True)
    l2 = ctrl.create_line(Point2D(20.0, 90.0), Point2D(120.0, 90.0), label="L2", select=False)

    # Start both a refinement preview AND an appearance preview on L1
    insp.txt_ref_line_length.setText("160.0")
    insp.btn_ref_preview.click()
    insp.sld_obj_opacity.setSliderDown(True)
    insp.sld_obj_opacity.setValue(45)
    assert win.viewport._geometry_preview_override is not None
    assert win.viewport.appearance_preview_override is not None
    assert win._last_ref_preview_result is not None

    # H-02: Changing selection to L2 clears both stale previews without adding Undo entries
    undo_before = len(ctrl.manager._undo_stack)
    ctrl.select_geometry(l2.geometry_id)
    insp.sld_obj_opacity.setSliderDown(False)
    assert win.viewport._geometry_preview_override is None
    assert win.viewport.appearance_preview_override is None
    assert win._last_ref_preview_result is None
    assert len(ctrl.manager._undo_stack) == undo_before

    # H-03: Undo clears stale refinement & appearance previews while restoring committed state
    insp.txt_ref_line_length.setText("200.0")
    insp.btn_ref_preview.click()
    insp.sld_obj_opacity.setSliderDown(True)
    insp.sld_obj_opacity.setValue(30)
    assert win.viewport._geometry_preview_override is not None
    assert win.viewport.appearance_preview_override is not None
    assert ctrl.undo() is True
    assert win.viewport._geometry_preview_override is None
    assert win.viewport.appearance_preview_override is None
    assert win._last_ref_preview_result is None

    # Redo also clears any stale preview
    assert ctrl.redo() is True
    assert win.viewport._geometry_preview_override is None
    assert win.viewport.appearance_preview_override is None
    win.close()


def test_h04_single_viewport_sync_and_h05_toolbar_sync(tmp_path: Path) -> None:
    win = _new_window(tmp_path)
    ctrl = win.geometry_controller
    insp = win.geometry_inspector

    # H-04: 1 geometry mutation triggers _sync_geometry_overlays_to_viewport ONCE (not twice)
    sync_calls = 0
    orig_sync = win._sync_geometry_overlays_to_viewport

    def _counting_sync(*args, **kwargs):
        nonlocal sync_calls
        sync_calls += 1
        return orig_sync(*args, **kwargs)

    win._sync_geometry_overlays_to_viewport = _counting_sync  # type: ignore[method-assign]
    ctrl.create_line(Point2D(10.0, 10.0), Point2D(90.0, 10.0))
    assert sync_calls == 1

    # Calibration update still triggers dimension recalculation & sync
    cal = CalibrationSnapshot(
        calibration_id="CAL-5H",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.VALID.value,
    )
    win.calibration_engine._active_snapshot = cal
    win.calibration_engine._status = CalibrationStatus.VALID
    win.calibration_controller.calibration_changed.emit(cal, MeasurementUnit.MICROMETER)
    assert sync_calls == 2

    # H-05: Toolbar geometry tool selection syncs Inspector without recursive loops
    mode_signals = 0
    insp.construction_mode_changed.connect(lambda *_a: None)

    def _count_mode(*_args):
        nonlocal mode_signals
        mode_signals += 1

    insp.construction_mode_changed.connect(_count_mode)
    win.viewport.set_geometry_tool(GeometryToolMode.CIRCLE)
    assert insp.cmb_const_type.currentData() == GeometryType.CIRCLE
    # Phase 6.10.5J.1 (J-02): toolbar tool selection preserves deliberate Numeric mode
    assert insp.cmb_const_mode.currentData() == "numeric"
    assert mode_signals == 0  # Guarded by _updating_ui -> zero recursive signals!
    win.close()
