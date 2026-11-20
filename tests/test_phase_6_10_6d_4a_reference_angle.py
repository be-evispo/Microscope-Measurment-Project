"""Phase 6.10.6D.4a — Reference-Based Angle Construction (Domain, Controller, Persistence) Tests.

Covers all 28 required scenarios:
- Domain (1–11): Parallel forward/reverse, Perpendicular CW/CCW, positive/negative/beyond-360
  relative offsets, endpoint-reversal invariance, horizontal/vertical/diagonal references,
  zero-length and NaN/Inf rejection.
- Calibration (12–19): Isotropic & anisotropic physical angles, physical perpendicularity
  under anisotropic scaling, px length + physical angle, physical length + image angle,
  missing/invalid/singular calibration rejections.
- Integration & Persistence (20–28): Snapshot creation, deleted/modified/cross-image
  rejection, independent anchor vs angular provenance, SQLite round-trip, legacy
  deserialization compatibility, Undo/Redo preservation, and preview/commit parity.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from app.constants import MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.drafting_assistance.ortho_models import DraftingPointResolution, OrthoResult
from core.drafting_assistance.snap_models import SnapMode, SnapResult
from core.geometry_overlay import (
    ConstructionStatus,
    GeometryConstructionEngine,
    GeometryConstructionError,
    GeometryDefinitionSpec,
    GeometryInputMode,
    GeometryType,
    LineAngleRelationship,
    LineGeometry,
    PointGeometry,
    compute_reference_line_angle,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from database.database import DatabaseSessionManager
from database.geometry_repository import (
    GeometryRepository,
    _deserialize_definition_spec,
    _serialize_definition_spec,
)
from database.repositories import ImageRecordRepository, ProjectRepository
from features.geometry.geometry_controller import GeometryController


def _iso_cal() -> CalibrationSnapshot:
    return CalibrationSnapshot(
        calibration_id="CAL-ISO-D4A",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.VALID.value,
    )


def _aniso_cal() -> CalibrationSnapshot:
    return CalibrationSnapshot(
        calibration_id="CAL-ANISO-D4A",
        version=2,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=1.0,
        calibration_status=CalibrationStatus.VALID.value,
    )


def _invalid_cal() -> CalibrationSnapshot:
    return CalibrationSnapshot(
        calibration_id="CAL-INV-D4A",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.INVALID.value,
    )


def _singular_cal() -> CalibrationSnapshot:
    return CalibrationSnapshot(
        calibration_id="CAL-SING-D4A",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        transformation_matrix=((1.0, 2.0, 0.0), (2.0, 4.0, 0.0), (0.0, 0.0, 1.0)),
        calibration_status=CalibrationStatus.VALID.value,
    )


def test_domain_reference_angle_relationships_normalization_and_validation() -> None:
    """Scenarios 1–11: Pure Qt-independent angle calculations & rejections."""
    # Horizontal (0 deg), Vertical (90 deg), Diagonal (45 deg)
    l_horiz = LineGeometry(start=Point2D(0.0, 0.0), end=Point2D(100.0, 0.0))
    l_vert = LineGeometry(start=Point2D(0.0, 0.0), end=Point2D(0.0, 100.0))
    l_diag = LineGeometry(start=Point2D(0.0, 0.0), end=Point2D(100.0, 100.0))
    l_diag_rev = LineGeometry(start=Point2D(100.0, 100.0), end=Point2D(0.0, 0.0))

    # 1 & 7 & 8 & 9. Parallel forward & reverse
    assert compute_reference_line_angle(l_horiz, LineAngleRelationship.PARALLEL, direction=1).resulting_angle_deg == 0.0
    assert compute_reference_line_angle(l_horiz, LineAngleRelationship.PARALLEL, direction=-1).resulting_angle_deg == 180.0
    assert compute_reference_line_angle(l_vert, LineAngleRelationship.PARALLEL, direction=1).resulting_angle_deg == 90.0
    assert compute_reference_line_angle(l_diag, LineAngleRelationship.PARALLEL, direction=1).resulting_angle_deg == 45.0

    # 6. Endpoint reversal invariance (A->B vs B->A yield identical orientation & resulting angle)
    r_fwd = compute_reference_line_angle(l_diag, LineAngleRelationship.PARALLEL, direction=1)
    r_rev = compute_reference_line_angle(l_diag_rev, LineAngleRelationship.PARALLEL, direction=1)
    assert math.isclose(r_fwd.reference_orientation_deg, r_rev.reference_orientation_deg, abs_tol=1e-12)
    assert math.isclose(r_fwd.resulting_angle_deg, r_rev.resulting_angle_deg, abs_tol=1e-12)

    # 2. Perpendicular clockwise (+1 -> +90 deg) and counterclockwise (-1 -> -90 deg) in Y-down image space
    p_cw = compute_reference_line_angle(l_diag, LineAngleRelationship.PERPENDICULAR, direction=1)
    p_ccw = compute_reference_line_angle(l_diag, LineAngleRelationship.PERPENDICULAR, direction=-1)
    assert math.isclose(p_cw.resulting_angle_deg, 135.0, abs_tol=1e-12)
    assert math.isclose(p_ccw.resulting_angle_deg, 315.0, abs_tol=1e-12)

    # 3, 4, 5. Relative angles: positive, negative, beyond ±360 deg
    assert math.isclose(
        compute_reference_line_angle(l_diag, LineAngleRelationship.RELATIVE_ANGLE, angular_offset_deg=30.0).resulting_angle_deg,
        75.0,
        abs_tol=1e-12,
    )
    assert math.isclose(
        compute_reference_line_angle(l_diag, LineAngleRelationship.RELATIVE_ANGLE, angular_offset_deg=-60.0).resulting_angle_deg,
        345.0,
        abs_tol=1e-12,
    )
    assert math.isclose(
        compute_reference_line_angle(l_diag, LineAngleRelationship.RELATIVE_ANGLE, angular_offset_deg=750.0).resulting_angle_deg,
        75.0,
        abs_tol=1e-12,
    )
    assert math.isclose(
        compute_reference_line_angle(l_diag, LineAngleRelationship.RELATIVE_ANGLE, angular_offset_deg=-780.0).resulting_angle_deg,
        345.0,
        abs_tol=1e-12,
    )

    # 10. Zero-length reference rejection
    l_zero = LineGeometry(start=Point2D(10.0, 10.0), end=Point2D(10.0, 10.0))
    with pytest.raises(GeometryConstructionError) as exc_zero:
        compute_reference_line_angle(l_zero, LineAngleRelationship.PARALLEL)
    assert exc_zero.value.status == ConstructionStatus.INVALID_PARAMETER

    # 11. NaN / Inf rejection
    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(GeometryConstructionError) as exc_bad:
            compute_reference_line_angle(l_diag, LineAngleRelationship.RELATIVE_ANGLE, angular_offset_deg=bad)
        assert exc_bad.value.status == ConstructionStatus.INVALID_PARAMETER


def test_calibration_isotropic_anisotropic_pixel_and_physical_angle_combinations() -> None:
    """Scenarios 12–19: All 4 (length unit × angle space) combinations + calibration rejections."""
    eng = GeometryConstructionEngine()
    iso = _iso_cal()
    aniso = _aniso_cal()
    inv = _invalid_cal()
    sing = _singular_cal()

    # Diagonal reference line: (0,0) -> (100,100)
    # In image space: 45 deg. In anisotropic physical space (sx=0.5, sy=1.0): dx_um=50, dy_um=100 -> ~63.4349 deg.
    ref_line = LineGeometry(start=Point2D(0.0, 0.0), end=Point2D(100.0, 100.0))

    # 12. Isotropic physical-angle construction
    a_iso = compute_reference_line_angle(
        ref_line, LineAngleRelationship.PERPENDICULAR, direction=1, angle_in_physical_space=True, calibration=iso
    )
    assert math.isclose(a_iso.reference_orientation_deg, 45.0, abs_tol=1e-12)
    assert math.isclose(a_iso.resulting_angle_deg, 135.0, abs_tol=1e-12)

    # 13 & 14. Anisotropic physical-angle construction & exact physical perpendicularity (dot product == 0 in um!)
    a_aniso = compute_reference_line_angle(
        ref_line, LineAngleRelationship.PERPENDICULAR, direction=1, angle_in_physical_space=True, calibration=aniso
    )
    res_aniso = eng.construct_line(
        Point2D(10.0, 20.0),
        length=50.0,
        angle_deg=a_aniso.resulting_angle_deg,
        unit=MeasurementUnit.MICROMETER,
        calibration=aniso,
        angle_in_physical_space=True,
    )
    l_aniso = res_aniso.geometry
    assert isinstance(l_aniso, LineGeometry)
    # Physical dot product between ref_line and constructed perpendicular line must be 0
    ref_v = Point2D(
        aniso.point_to_physical_um(ref_line.end).x - aniso.point_to_physical_um(ref_line.start).x,
        aniso.point_to_physical_um(ref_line.end).y - aniso.point_to_physical_um(ref_line.start).y,
    )
    new_v = Point2D(
        aniso.point_to_physical_um(l_aniso.end).x - aniso.point_to_physical_um(l_aniso.start).x,
        aniso.point_to_physical_um(l_aniso.end).y - aniso.point_to_physical_um(l_aniso.start).y,
    )
    dot_um = ref_v.x * new_v.x + ref_v.y * new_v.y
    assert math.isclose(dot_um, 0.0, abs_tol=1e-9)
    assert math.isclose(math.hypot(new_v.x, new_v.y), 50.0, abs_tol=1e-9)

    # 15. Pixel length + Physical angle under anisotropic calibration (NEVER silently ignored!)
    res_px_phys = eng.construct_line(
        Point2D(10.0, 20.0),
        length=100.0,
        angle_deg=a_aniso.resulting_angle_deg,
        unit=MeasurementUnit.PIXEL,
        calibration=aniso,
        angle_in_physical_space=True,
    )
    l_px_phys = res_px_phys.geometry
    assert isinstance(l_px_phys, LineGeometry)
    # Exact pixel length == 100.0 px AND physically perpendicular to ref_line!
    assert math.isclose(l_px_phys.start.distance_to(l_px_phys.end), 100.0, abs_tol=1e-9)
    new_v2 = Point2D(
        aniso.point_to_physical_um(l_px_phys.end).x - aniso.point_to_physical_um(l_px_phys.start).x,
        aniso.point_to_physical_um(l_px_phys.end).y - aniso.point_to_physical_um(l_px_phys.start).y,
    )
    assert math.isclose(ref_v.x * new_v2.x + ref_v.y * new_v2.y, 0.0, abs_tol=1e-9)

    # 16. Physical length + Image angle under anisotropic calibration
    res_phys_img = eng.construct_line(
        Point2D(0.0, 0.0),
        length=50.0,
        angle_deg=135.0,
        unit=MeasurementUnit.MICROMETER,
        calibration=aniso,
        angle_in_physical_space=False,
    )
    l_pi = res_phys_img.geometry
    assert isinstance(l_pi, LineGeometry)
    img_ang = math.degrees(math.atan2(l_pi.end.y - l_pi.start.y, l_pi.end.x - l_pi.start.x)) % 360.0
    assert math.isclose(img_ang, 135.0, abs_tol=1e-9)
    assert math.isclose(aniso.distance_between_points(l_pi.start, l_pi.end, MeasurementUnit.MICROMETER), 50.0, abs_tol=1e-9)

    # 17, 18, 19. Missing, invalid, and singular calibration rejections for physical-space angle
    for bad_cal, expected_status in (
        (None, ConstructionStatus.CALIBRATION_REQUIRED),
        (inv, ConstructionStatus.CALIBRATION_REQUIRED),
        (sing, ConstructionStatus.ANISOTROPIC_CALIBRATION_UNSUPPORTED),
    ):
        with pytest.raises(GeometryConstructionError) as exc:
            compute_reference_line_angle(
                ref_line, LineAngleRelationship.PARALLEL, angle_in_physical_space=True, calibration=bad_cal
            )
        assert exc.value.status == expected_status
        with pytest.raises(GeometryConstructionError) as exc2:
            eng.construct_line(
                Point2D(0.0, 0.0), 50.0, 45.0, unit=MeasurementUnit.PIXEL, calibration=bad_cal, angle_in_physical_space=True
            )
        assert exc2.value.status == expected_status


def test_controller_snapshot_validation_provenance_persistence_and_undo(tmp_path: Path) -> None:
    """Scenarios 20–28: Snapshots, deleted/modified/cross-image rejection, provenance separation, SQLite & Undo/Redo."""
    db = DatabaseSessionManager(tmp_path / "d4a_ref_angle.db")
    try:
        proj = ProjectRepository(db).create_project("D4a Test")
        p1 = tmp_path / "img1.png"
        p2 = tmp_path / "img2.png"
        p1.write_bytes(b"img1")
        p2.write_bytes(b"img2")
        meta1 = ImageMetadata(image_id="IMG-D4A-1", filename="img1.png", file_path=p1, width=600, height=500)
        meta2 = ImageMetadata(image_id="IMG-D4A-2", filename="img2.png", file_path=p2, width=600, height=500)
        ImageRecordRepository(db).upsert(meta1, project_id=proj.project_id)
        ImageRecordRepository(db).upsert(meta2, project_id=proj.project_id)

        ctrl = GeometryController(db_manager=db)
        ctrl.switch_active_image(meta1, save_pending=False)

        ref_line = ctrl.create_line(Point2D(20.0, 30.0), Point2D(120.0, 130.0), label="RefDiag")
        other_pt = ctrl.create_point(Point2D(50.0, 50.0), label="NotALine")

        # 20. Snapshot creation (and non-line rejection)
        snap = ctrl.capture_reference_line_snapshot(ref_line.geometry_id)
        assert snap.geometry_id == ref_line.geometry_id
        assert snap.image_id == meta1.image_id
        assert snap.start == Point2D(20.0, 30.0) and snap.end == Point2D(120.0, 130.0)
        assert math.isclose(snap.reference_orientation_deg, 45.0, abs_tol=1e-12)

        with pytest.raises(GeometryConstructionError) as exc_nonline:
            ctrl.capture_reference_line_snapshot(other_pt.geometry_id)
        assert exc_nonline.value.status == ConstructionStatus.UNSUPPORTED_GEOMETRY_TYPE

        # 24 & 28. Preview/commit parity + independent anchor provenance (snap_provenance) vs angular provenance (definition_spec.metadata)
        anchor_pt = Point2D(200.0, 100.0)
        anchor_res = DraftingPointResolution(
            original_position=Point2D(201.0, 101.0),
            resolved_position=anchor_pt,
            snap_result=SnapResult(
                snapped=True,
                original_position=Point2D(201.0, 101.0),
                resolved_position=anchor_pt,
                snap_mode=SnapMode.ENDPOINT,
                geometry_id=other_pt.geometry_id,
                distance_viewport_px=1.4,
            ),
            ortho_result=OrthoResult.inactive(Point2D(201.0, 101.0)),
            tracking_result=None,
        )
        cal = _iso_cal()
        preview = ctrl.preview_numeric_line_from_reference(
            anchor_pt,
            length=50.0,
            reference=snap,
            relationship=LineAngleRelationship.PERPENDICULAR,
            direction=1,
            unit=MeasurementUnit.MICROMETER,
            calibration=cal,
            start_resolution=anchor_res,
            angle_in_physical_space=True,
        )
        committed = ctrl.commit_construction(preview)
        assert isinstance(committed, LineGeometry)
        assert committed.start == preview.geometry.start == anchor_pt
        assert committed.end == preview.geometry.end
        # Anchor provenance strictly in snap_provenance["start"]
        assert committed.snap_provenance["start"]["source"] == "osnap"
        assert committed.snap_provenance["start"]["snap_mode"] == "endpoint"
        # Angular reference provenance strictly in definition_spec.metadata["angle_reference"]
        assert committed.definition_spec is not None
        ang_ref = committed.definition_spec.metadata["angle_reference"]
        assert ang_ref["reference_geometry_id"] == ref_line.geometry_id
        assert ang_ref["image_id"] == meta1.image_id
        assert ang_ref["relationship"] == "perpendicular"
        assert ang_ref["direction"] == 1
        assert ang_ref["angle_space"] == "physical"
        assert ang_ref["calibration_id"] == cal.calibration_id

        # 25. SQLite save/load round-trip preserves definition_spec.metadata["angle_reference"]
        assert ctrl.save_active_geometry() is True
        reloaded = GeometryRepository(db).load_for_image_verified(meta1)
        reloaded_line = next(g for g in reloaded.geometries if g.geometry_id == committed.geometry_id)
        assert isinstance(reloaded_line, LineGeometry)
        assert reloaded_line.definition_spec is not None
        assert reloaded_line.definition_spec.metadata["angle_reference"] == ang_ref
        assert reloaded_line.snap_provenance == committed.snap_provenance

        # 26. Legacy definition_spec JSON without "metadata" deserializes cleanly
        legacy_dict = _serialize_definition_spec(GeometryDefinitionSpec(input_mode=GeometryInputMode.NUMERIC, unit=MeasurementUnit.PIXEL, parameters={"length": 50.0, "angle_deg": 0.0}))
        assert "metadata" not in legacy_dict
        deser_legacy = _deserialize_definition_spec(legacy_dict, GeometryType.LINE)
        assert deser_legacy.metadata == {}

        # 27. Undo / Redo preserves angular provenance and does not mutate historical committed line
        assert ctrl.undo() is True
        assert all(g.geometry_id != committed.geometry_id for g in ctrl.list_geometries())
        assert ctrl.redo() is True
        redone = ctrl.get_geometry(committed.geometry_id)
        assert redone.definition_spec is not None
        assert redone.definition_spec.metadata["angle_reference"] == ang_ref

        # 22. Modified reference rejection (does NOT silently substitute latest geometry!)
        ctrl.move_geometry(ref_line.geometry_id, 10.0, 0.0)
        with pytest.raises(GeometryConstructionError) as exc_mod:
            ctrl.preview_numeric_line_from_reference(anchor_pt, 40.0, snap, LineAngleRelationship.PARALLEL)
        assert exc_mod.value.status == ConstructionStatus.INVALID_PARAMETER
        # Committed line remains unaffected by later modification of reference line
        assert ctrl.get_geometry(committed.geometry_id).end == committed.end

        # 21. Deleted reference rejection
        snap2 = ctrl.capture_reference_line_snapshot(ref_line.geometry_id)
        ctrl.delete_geometry(ref_line.geometry_id)
        with pytest.raises(GeometryConstructionError) as exc_del:
            ctrl.preview_numeric_line_from_reference(anchor_pt, 40.0, snap2, LineAngleRelationship.PARALLEL)
        assert exc_del.value.status == ConstructionStatus.INVALID_PARAMETER

        # 23. Cross-image reference rejection
        ctrl.switch_active_image(meta2, save_pending=False)
        with pytest.raises(GeometryConstructionError) as exc_ximg:
            ctrl.preview_numeric_line_from_reference(anchor_pt, 40.0, snap, LineAngleRelationship.PARALLEL)
        assert exc_ximg.value.status == ConstructionStatus.INVALID_PARAMETER
    finally:
        db.close()
