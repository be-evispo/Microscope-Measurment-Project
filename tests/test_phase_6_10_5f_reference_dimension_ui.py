"""Phase 6.10.5F tests: Reference Dimension Assignment UI & Pipeline."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.geometry_overlay import (
    CircleGeometry,
    GeometryAppearance,
    GeometryLinePattern,
    GeometryLockedError,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    ReferenceDimensionAssignment,
    ReferenceDimensionProperty,
)
from core.imaging.image_metadata import ImageMetadata
from core.inspection.inspection_models import (
    CharacteristicEvaluation,
    EvaluationResult,
    MeasurementAttempt,
)
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_models import MeasurementRecord
from database.geometry_repository import deserialize_geometry_object
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _new_window(tmp_path: Path) -> tuple[MainWindow, ImageMetadata]:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "phase_6_10_5f.json")
    win = MainWindow(config_manager=cfg)
    win.resize(1024, 720)
    win.viewport.resize(500, 400)
    img_path = tmp_path / "refdim.png"
    img_path.write_bytes(b"img-bytes-5f")
    win.viewport.set_image(np.zeros((400, 500, 3), dtype=np.uint8), fit=False)
    meta = ImageMetadata(
        image_id="IMG-REFDIM-1",
        filename="refdim.png",
        file_path=img_path,
        width=500,
        height=400,
        extra_attributes={"content_hash": "h-refdim-1"},
    )
    proj = win.project_controller.project_repo.create_project("Phase 6.10.5F")
    win.project_controller.image_repo.upsert(meta, project_id=proj.project_id)
    win.geometry_controller.switch_active_image(meta, save_pending=False)
    return win, meta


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


# ---------------------------------------------------------------------------
# A & B. Geometry/Property Compatibility + Validation
# ---------------------------------------------------------------------------


def test_supported_geometry_property_combinations_and_rejections(tmp_path: Path) -> None:
    win, _meta = _new_window(tmp_path)
    ctrl = win.geometry_controller
    insp = win.geometry_inspector

    pt = ctrl.create_point(Point2D(10.0, 20.0), select=True)
    assert insp.refdim_stack.currentIndex() == 0  # Point unsupported in UI
    with pytest.raises(ValueError):
        ctrl.assign_reference_dimension(
            pt.geometry_id,
            ReferenceDimensionAssignment(
                assigned_value=10.0,
                unit=MeasurementUnit.MICROMETER,
                dimension_property=ReferenceDimensionProperty.LENGTH,
            ),
        )

    line = ctrl.create_line(Point2D(0.0, 0.0), Point2D(50.0, 0.0), select=True)
    assert insp.refdim_stack.currentIndex() == 1
    assert insp.cmb_refdim_property.count() == 1
    assert insp.cmb_refdim_property.itemData(0) == ReferenceDimensionProperty.LENGTH

    # Incompatible property rejected (e.g. radius on line, missing property on circle)
    with pytest.raises(ValueError):
        ctrl.assign_reference_dimension(
            line.geometry_id,
            ReferenceDimensionAssignment(
                assigned_value=25.0,
                unit=MeasurementUnit.MICROMETER,
                dimension_property=ReferenceDimensionProperty.RADIUS,
            ),
        )

    circle = ctrl.create_circle(Point2D(50.0, 50.0), 20.0, select=True)
    with pytest.raises(ValueError):
        ctrl.assign_reference_dimension(
            circle.geometry_id,
            ReferenceDimensionAssignment(assigned_value=25.0, unit=MeasurementUnit.MICROMETER),
        )
    assert {insp.cmb_refdim_property.itemData(i) for i in range(insp.cmb_refdim_property.count())} == {
        ReferenceDimensionProperty.DIAMETER,
        ReferenceDimensionProperty.RADIUS,
    }

    rect = ctrl.create_rectangle(Point2D(10.0, 10.0), 40.0, 20.0, select=True)
    assert {insp.cmb_refdim_property.itemData(i) for i in range(insp.cmb_refdim_property.count())} == {
        ReferenceDimensionProperty.WIDTH,
        ReferenceDimensionProperty.HEIGHT,
    }

    # Invalid UI inputs rejected without mutating geometry
    insp.txt_refdim_value.setText("-5.0")
    insp.btn_refdim_assign.click()
    assert not insp.lbl_refdim_error.isHidden()
    assert ctrl.get_geometry(rect.geometry_id).reference_dimension is None

    insp.txt_refdim_value.setText("100.0")
    insp.txt_refdim_uncertainty.setText("-0.1")
    insp.btn_refdim_assign.click()
    assert not insp.lbl_refdim_error.isHidden()
    assert ctrl.get_geometry(rect.geometry_id).reference_dimension is None
    win.close()


# ---------------------------------------------------------------------------
# C, D, E, F, G, H, I, J. Full Workflow, Undo/Redo, Persistence, Integrity
# ---------------------------------------------------------------------------


def test_assign_edit_clear_undo_redo_persistence_and_integrity(tmp_path: Path) -> None:
    win, meta = _new_window(tmp_path)
    ctrl = win.geometry_controller
    insp = win.geometry_inspector

    # 1. Assign without active calibration -> allowed, calibration_id is None
    _set_calibration(win, None)
    custom_app = GeometryAppearance(line_width_px=2.5, line_pattern=GeometryLinePattern.DASHED, opacity=0.8)
    circle = ctrl.create_circle(Point2D(100.0, 100.0), 25.0, label="Pin", color="#FF5500", select=True)
    ctrl.update_properties(circle.geometry_id, appearance=custom_app)

    _select_combo_by_data(insp.cmb_refdim_property, ReferenceDimensionProperty.DIAMETER)
    insp.txt_refdim_value.setText("500.0")
    _select_combo_by_data(insp.cmb_refdim_unit, MeasurementUnit.MICROMETER)
    insp.txt_refdim_id.setText("STD-PIN-500")
    insp.txt_refdim_desc.setText("Certified pin gauge")
    insp.txt_refdim_source.setText("NIST Lab")
    insp.txt_refdim_cert.setText("CERT-2026-001")
    insp.txt_refdim_uncertainty.setText("0.5")
    insp.txt_refdim_operator.setText("qa-eng")
    insp.btn_refdim_assign.click()

    c_assigned = ctrl.get_geometry(circle.geometry_id)
    assert isinstance(c_assigned, CircleGeometry)
    assert c_assigned.center == Point2D(100.0, 100.0)
    assert c_assigned.radius == 25.0  # Geometry coordinates untouched!
    assert c_assigned.appearance == custom_app
    assert c_assigned.reference_dimension is not None
    assert c_assigned.reference_dimension.assigned_value == 500.0
    assert c_assigned.reference_dimension.dimension_property == ReferenceDimensionProperty.DIAMETER
    assert c_assigned.reference_dimension.certificate_reference == "CERT-2026-001"
    assert c_assigned.reference_dimension.calibration_id is None
    assert "no active calibration" in insp.lbl_refdim_status.text().lower()
    assert insp.btn_refdim_assign.text() == "Edit Assignment"

    # No-op edit must create zero undo entries
    undo_before = len(ctrl.manager._undo_stack)
    insp.btn_refdim_assign.click()
    assert len(ctrl.manager._undo_stack) == undo_before

    # 2. Edit with active valid calibration -> captures calibration ID/version without mutating calibration
    cal = CalibrationSnapshot(
        calibration_id="CAL-5F",
        version=3,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.VALID.value,
    )
    _set_calibration(win, cal)

    meas = MeasurementRecord(
        measurement_id="M-5F",
        measurement_type=MeasurementToolType.DIAMETER,
        points=[Point2D(75.0, 100.0), Point2D(125.0, 100.0)],
        pixel_value=50.0,
        physical_value=25.0,
        unit=MeasurementUnit.MICROMETER,
        calibration_snapshot=cal,
    )
    attempt = MeasurementAttempt(
        inspection_session_id="S-5F",
        characteristic_id="CH-5F",
        measurement_record_id=meas.measurement_id,
        attempt_number=1,
        actual_value=25.0,
        unit="µm",
    )
    eval_rec = CharacteristicEvaluation(
        inspection_session_id="S-5F",
        characteristic_id="CH-5F",
        selected_attempt_id=attempt.id,
        nominal_value_snapshot=25.0,
        lower_tolerance_snapshot=-1.0,
        upper_tolerance_snapshot=1.0,
        lower_limit_snapshot=24.0,
        upper_limit_snapshot=26.0,
        actual_value_snapshot=25.0,
        deviation_snapshot=0.0,
        unit_snapshot="µm",
        result=EvaluationResult.PASS,
    )

    insp.txt_refdim_value.setText("505.0")
    insp.btn_refdim_assign.click()
    c_edited = ctrl.get_geometry(circle.geometry_id)
    assert c_edited.reference_dimension is not None
    assert c_edited.reference_dimension.assigned_value == 505.0
    assert c_edited.reference_dimension.calibration_id == "CAL-5F"
    assert c_edited.reference_dimension.calibration_version == 3
    assert win.calibration_engine.active_snapshot == cal  # Calibration unchanged!
    assert meas.physical_value == 25.0
    assert eval_rec.result == EvaluationResult.PASS

    # 3. Undo/Redo: 1 Undo restores 500.0, 1 Redo restores 505.0
    assert ctrl.undo() is True
    assert ctrl.get_geometry(circle.geometry_id).reference_dimension.assigned_value == 500.0
    assert ctrl.redo() is True
    assert ctrl.get_geometry(circle.geometry_id).reference_dimension.assigned_value == 505.0

    # 4. Save -> Reload SQLite persistence
    assert ctrl.save_active_geometry() is True
    ctrl.switch_active_image(ImageMetadata(image_id="TMP", filename="t.png", width=100, height=100), save_pending=False)
    ctrl.switch_active_image(meta, save_pending=False)
    reloaded = ctrl.get_geometry(circle.geometry_id)
    assert reloaded.reference_dimension is not None
    assert reloaded.reference_dimension.assigned_value == 505.0
    assert reloaded.reference_dimension.dimension_property == ReferenceDimensionProperty.DIAMETER
    assert reloaded.reference_dimension.certificate_reference == "CERT-2026-001"
    assert reloaded.reference_dimension.calibration_id == "CAL-5F"

    # 5. Locked geometry rejects edit/clear; multi-selection hides single-object UI
    ctrl.manager.select(circle.geometry_id)
    ctrl.selection_changed.emit(ctrl.selected_ids)
    ctrl.set_locked(circle.geometry_id, True)
    assert insp.btn_refdim_assign.isEnabled() is False
    assert insp.btn_refdim_clear.isEnabled() is False
    with pytest.raises(GeometryLockedError):
        ctrl.clear_reference_dimension(circle.geometry_id)

    line2 = ctrl.create_line(Point2D(0.0, 0.0), Point2D(20.0, 0.0))
    ctrl.manager.select(circle.geometry_id)
    ctrl.manager.select(line2.geometry_id, multi=True)
    ctrl.selection_changed.emit(ctrl.selected_ids)
    assert insp.refdim_stack.currentIndex() == 0

    # 6. Unlock + Clear Assignment + Undo + Save/Reload
    ctrl.manager.select(circle.geometry_id)
    ctrl.selection_changed.emit(ctrl.selected_ids)
    ctrl.set_locked(circle.geometry_id, False)
    insp.btn_refdim_clear.click()
    assert ctrl.get_geometry(circle.geometry_id).reference_dimension is None
    assert ctrl.undo() is True
    assert ctrl.get_geometry(circle.geometry_id).reference_dimension is not None
    assert ctrl.redo() is True
    assert ctrl.get_geometry(circle.geometry_id).reference_dimension is None

    # 7. Legacy record compatibility (no reference_dimension key)
    legacy = deserialize_geometry_object(
        geometry_id="GEO-LEG-5F",
        geometry_type="line",
        geometry_data={"start": {"x": 0.0, "y": 0.0}, "end": {"x": 10.0, "y": 0.0}},
    )
    assert legacy.reference_dimension is None
    win.close()
