"""Application-level integration tests for GeometryController (Phase 4)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_engine import CalibrationEngine
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.calibration.calibration_profile import CalibrationProfile
from core.edge_detection.edge_detection_engine import EdgeDetectionEngine
from core.edge_detection.edge_snap_models import EdgeSnapConfig
from core.geometry_overlay import (
    CircleGeometry,
    DimensionStatus,
    GeometryDimensionType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.imaging.image_manager import ImageManager
from core.imaging.image_metadata import ImageMetadata
from core.inspection import InspectionEngine
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_engine import MeasurementEngine
from database.database import DatabaseSessionManager
from features.geometry import GeometryController


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_image(image_id: str, width: int = 800, height: int = 600, content_hash: str = "h1") -> ImageMetadata:
    return ImageMetadata(
        image_id=image_id,
        filename=f"{image_id}.png",
        width=width,
        height=height,
        extra_attributes={"content_hash": content_hash},
    )


# ---------------------------------------------------------------------------
# A. Controller Operations
# ---------------------------------------------------------------------------


def test_controller_operations_and_dimensions(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseSessionManager(tmp_path / "ctrl_ops.db")
    ctrl = GeometryController(db_manager=db)
    ctrl.switch_active_image(_make_image("IMG-1"))

    p1 = ctrl.create_point(Point2D(0.0, 0.0), label="Origin")
    p2 = ctrl.create_point(Point2D(3.0, 4.0), label="Target")
    l1 = ctrl.create_line(Point2D(0.0, 0.0), Point2D(10.0, 0.0), label="Base")
    c1 = ctrl.create_circle(Point2D(50.0, 50.0), 12.0, label="Hole")
    r1 = ctrl.create_rectangle(Point2D(10.0, 10.0), 20.0, 30.0, label="Box")

    assert len(ctrl.list_geometries()) == 5
    assert ctrl.has_unsaved_changes() is True

    # Move, resize, properties, visibility, lock
    moved = ctrl.move_geometry(p1.geometry_id, 0.0, 0.0)
    assert isinstance(moved, PointGeometry)
    resized = ctrl.resize_geometry(c1.geometry_id, 1, Point2D(70.0, 50.0))
    assert isinstance(resized, CircleGeometry) and resized.radius == pytest.approx(20.0)

    ctrl.update_properties(r1.geometry_id, label="Box-Edited", color="#10B981")
    assert ctrl.get_geometry(r1.geometry_id).label == "Box-Edited"

    ctrl.set_visibility(l1.geometry_id, False)
    assert len(ctrl.list_geometries(include_hidden=False)) == 4
    ctrl.set_locked(r1.geometry_id, True)
    assert ctrl.get_geometry(r1.geometry_id).locked is True

    # Dimension retrieval
    dim = ctrl.calculate_dimension(
        GeometryDimensionType.POINT_TO_POINT_DISTANCE,
        (p1.geometry_id, p2.geometry_id),
    )
    assert dim.pixel_value == pytest.approx(5.0)
    assert dim.physical_value is None

    # Delete
    assert ctrl.delete_geometry(p2.geometry_id) is True
    assert len(ctrl.list_geometries()) == 4
    db.close()


# ---------------------------------------------------------------------------
# B. Persistence Coordination & Dirty State
# ---------------------------------------------------------------------------


def test_dirty_state_undo_no_unnecessary_writes_and_save_failure(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseSessionManager(tmp_path / "ctrl_persist.db")
    ctrl = GeometryController(db_manager=db)
    img = _make_image("IMG-P1")
    ctrl.switch_active_image(img)

    assert ctrl.has_unsaved_changes() is False
    pt = ctrl.create_point(Point2D(10.0, 20.0), label="A")
    assert ctrl.has_unsaved_changes() is True

    # Undo back to initial saved (empty) state clears dirty state
    assert ctrl.undo() is True
    assert ctrl.has_unsaved_changes() is False

    # Redo makes it dirty again
    assert ctrl.redo() is True
    assert ctrl.has_unsaved_changes() is True

    # Save clears dirty state
    assert ctrl.save_active_geometry() is True
    assert ctrl.has_unsaved_changes() is False

    # No unnecessary DB writes when clean
    assert ctrl.geometry_repo is not None
    with patch.object(ctrl.geometry_repo, "replace_image_geometry_state") as mock_replace:
        assert ctrl.save_active_geometry() is True
        mock_replace.assert_not_called()

    # Mutate -> dirty; simulate DB save failure -> dirty state preserved
    ctrl.move_geometry(pt.geometry_id, 5.0, 5.0)
    assert ctrl.has_unsaved_changes() is True
    with patch.object(
        ctrl.geometry_repo,
        "replace_image_geometry_state",
        side_effect=RuntimeError("Disk full"),
    ):
        assert ctrl.save_active_geometry() is False
    assert ctrl.has_unsaved_changes() is True

    # Discard unsaved changes restores last persisted position (10, 20)
    assert ctrl.discard_unsaved_changes() is True
    assert ctrl.has_unsaved_changes() is False
    restored = ctrl.get_geometry(pt.geometry_id)
    assert isinstance(restored, PointGeometry)
    assert restored.position == Point2D(10.0, 20.0)
    db.close()


# ---------------------------------------------------------------------------
# C. Image Lifecycle & Safe Switching
# ---------------------------------------------------------------------------


def test_safe_image_switching_isolation_and_failure_protection(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseSessionManager(tmp_path / "ctrl_switch.db")
    ctrl = GeometryController(db_manager=db)

    img_a = _make_image("IMG-A", content_hash="ha")
    img_b = _make_image("IMG-B", content_hash="hb")

    ctrl.switch_active_image(img_a)
    pt_a = ctrl.create_point(Point2D(11.0, 22.0), label="On A")
    assert ctrl.has_unsaved_changes() is True

    # Switching to B automatically saves pending A and loads empty B
    assert ctrl.switch_active_image(img_b, save_pending=True) is True
    assert ctrl.active_image_id == "IMG-B"
    assert ctrl.list_geometries() == []
    assert ctrl.has_unsaved_changes() is False

    c_b = ctrl.create_circle(Point2D(40.0, 40.0), 10.0, label="On B")
    assert ctrl.save_active_geometry() is True

    # Switch back to A -> restores pt_a without c_b
    assert ctrl.switch_active_image(img_a) is True
    geoms_a = ctrl.list_geometries()
    assert len(geoms_a) == 1
    assert geoms_a[0].geometry_id == pt_a.geometry_id

    # Database failure during pending save aborts switch and preserves in-memory state
    ctrl.move_geometry(pt_a.geometry_id, 3.0, 4.0)
    assert ctrl.geometry_repo is not None
    with patch.object(
        ctrl.geometry_repo,
        "replace_image_geometry_state",
        side_effect=RuntimeError("DB locked"),
    ):
        assert ctrl.switch_active_image(img_b, save_pending=True) is False
    assert ctrl.active_image_id == "IMG-A"
    assert ctrl.has_unsaved_changes() is True

    # Image identity mismatch (wrong dimensions for IMG-B) refuses silent load & preserves DB
    ctrl.save_active_geometry()
    img_b_wrong = _make_image("IMG-B", width=320, height=240, content_hash="hb")
    assert ctrl.switch_active_image(img_b_wrong) is True
    assert ctrl.list_geometries() == []
    assert ctrl.last_identity_validation is not None
    assert ctrl.last_identity_validation.is_valid is False
    assert len(ctrl.geometry_repo.list_by_image("IMG-B")) == 1  # DB preserved
    assert c_b.geometry_id == ctrl.geometry_repo.list_by_image("IMG-B")[0].geometry_id
    db.close()


# ---------------------------------------------------------------------------
# D. Calibration Integration & Historical Protection
# ---------------------------------------------------------------------------


def test_calibration_recalculation_anisotropic_invalid_and_historical_protection(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseSessionManager(tmp_path / "ctrl_cal.db")
    cal_engine = CalibrationEngine()
    meas_engine = MeasurementEngine()
    ctrl = GeometryController(db_manager=db, calibration_engine=cal_engine)
    ctrl.switch_active_image(_make_image("IMG-CAL"))

    # Historical MeasurementRecord & InspectionEngine record
    p_iso = CalibrationProfile(
        profile_id="CAL-1",
        profile_name="2um/px",
        reference_distance=20.0,
        pixel_distance=10.0,
        unit=MeasurementUnit.MICROMETER,
    )
    cal_engine.register_profile(p_iso, set_active=True, save=False)

    hist_meas = MeasurementEngine.compute_measurement(
        MeasurementToolType.DISTANCE,
        [Point2D(0.0, 0.0), Point2D(10.0, 0.0)],
        calibration_profile=p_iso,
        target_unit=MeasurementUnit.MICROMETER,
    )
    assert hist_meas.physical_value == pytest.approx(20.0)

    insp_engine = InspectionEngine()
    _, ver = insp_engine.create_profile(
        "QC-1",
        "Test",
        characteristics=[
            {
                "characteristic_code": "W1",
                "characteristic_name": "Width",
                "measurement_type": MeasurementToolType.DISTANCE,
                "nominal_value": 20.0,
                "lower_tolerance": -1.0,
                "upper_tolerance": 1.0,
                "unit": MeasurementUnit.MICROMETER,
                "required": True,
            }
        ],
    )
    _, _, sessions = insp_engine.create_batch("B-1", ver.id, sample_count=1)
    sess = sessions[0]
    char_id = ver.characteristics[0].id
    _, ev_hist = insp_engine.associate_measurement_attempt(sess.id, char_id, hist_meas)
    completed_sess = insp_engine.complete_session(sess.id)
    assert ev_hist.actual_value_snapshot == pytest.approx(20.0)

    # Create geometry under 2 um/px calibration
    line = ctrl.create_line(Point2D(0.0, 0.0), Point2D(3.0, 4.0))
    circle = ctrl.create_circle(Point2D(20.0, 20.0), 10.0)
    dims_iso = ctrl.on_calibration_changed()
    line_len_iso = next(d for d in dims_iso if d.dimension_type == GeometryDimensionType.LINE_LENGTH)
    circle_diam_iso = next(d for d in dims_iso if d.dimension_type == GeometryDimensionType.CIRCLE_DIAMETER)
    assert line_len_iso.pixel_value == pytest.approx(5.0)
    assert line_len_iso.physical_value == pytest.approx(10.0)
    assert circle_diam_iso.physical_value == pytest.approx(40.0)

    # Switch to anisotropic calibration -> physical dimensions update, pixel coordinates stay identical
    aniso_snap = CalibrationSnapshot(
        calibration_id="CSNAP-ANISO",
        scale_x_um_per_pixel=2.0,
        scale_y_um_per_pixel=4.0,
        calibration_status=CalibrationStatus.VALID.value,
    )
    dims_aniso = ctrl.on_calibration_changed(aniso_snap, MeasurementUnit.MICROMETER)
    line_len_aniso = next(d for d in dims_aniso if d.dimension_type == GeometryDimensionType.LINE_LENGTH)
    circle_diam_aniso = next(d for d in dims_aniso if d.dimension_type == GeometryDimensionType.CIRCLE_DIAMETER)
    assert line_len_aniso.physical_value == pytest.approx(float(np.hypot(6.0, 16.0)))
    assert circle_diam_aniso.status == DimensionStatus.ANISOTROPIC_AMBIGUOUS
    assert circle_diam_aniso.physical_value is None

    # Coordinates did not change
    line_after = ctrl.get_geometry(line.geometry_id)
    assert isinstance(line_after, LineGeometry)
    assert line_after.start == Point2D(0.0, 0.0)
    assert line_after.end == Point2D(3.0, 4.0)

    # Invalid calibration -> geometry stays editable, physical values unavailable
    cal_engine.invalidate_calibration("Zoom changed")
    dims_inv = ctrl.on_calibration_changed()
    line_len_inv = next(d for d in dims_inv if d.dimension_type == GeometryDimensionType.LINE_LENGTH)
    assert line_len_inv.pixel_value == pytest.approx(5.0)
    assert line_len_inv.physical_value is None
    assert ctrl.move_geometry(circle.geometry_id, 1.0, 2.0) is not None

    # Historical measurement & inspection session untouched
    assert hist_meas.physical_value == pytest.approx(20.0)
    assert ev_hist.actual_value_snapshot == pytest.approx(20.0)
    assert str(completed_sess.overall_result).upper() == "PASS"
    db.close()


# ---------------------------------------------------------------------------
# E. Snapping Integration
# ---------------------------------------------------------------------------


def test_snapping_enabled_disabled_and_unavailable(tmp_path: Path) -> None:
    _ensure_qapp()
    img_mgr = ImageManager()
    # Synthetic image with a sharp vertical step edge at x = 50
    arr = np.zeros((100, 100, 3), dtype=np.uint8)
    arr[:, 50:] = 255
    img_mgr.set_source_image(arr, _make_image("IMG-SNAP", width=100, height=100))

    class _MockSnapCtrl:
        def __init__(self, enabled: bool) -> None:
            self.engine = EdgeDetectionEngine()
            self.measurement_config = EdgeSnapConfig(enabled=enabled, search_radius_px=8, min_confidence=0.2)

    # 1. Snapping enabled -> snaps near x=50 and records provenance
    snap_ctrl_on = _MockSnapCtrl(enabled=True)
    ctrl_on = GeometryController(image_manager=img_mgr, edge_snap_controller=snap_ctrl_on)
    pt_snapped = ctrl_on.create_point(Point2D(48.0, 50.0), snap=True)
    assert pt_snapped.snap_provenance.get("snapped") is True
    assert abs(pt_snapped.position.x - 49.5) < 1.5

    # 2. Snapping disabled -> keeps exact clicked coordinates
    snap_ctrl_off = _MockSnapCtrl(enabled=False)
    ctrl_off = GeometryController(image_manager=img_mgr, edge_snap_controller=snap_ctrl_off)
    pt_raw = ctrl_off.create_point(Point2D(48.0, 50.0), snap=True)
    assert pt_raw.position == Point2D(48.0, 50.0)
    assert pt_raw.snap_provenance.get("snapped") is False

    # 3. Snapping unavailable -> still creates geometry cleanly
    ctrl_none = GeometryController(image_manager=img_mgr, edge_snap_controller=None)
    pt_no_snap = ctrl_none.create_point(Point2D(48.0, 50.0), snap=True)
    assert pt_no_snap.position == Point2D(48.0, 50.0)
