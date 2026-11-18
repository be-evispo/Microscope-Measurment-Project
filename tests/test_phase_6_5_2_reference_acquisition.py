"""Focused unit and controller tests for Phase 6.5.2 — Reference Acquisition Domain."""

from __future__ import annotations

import json
import math
import pytest

from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_profile import CalibrationProfile
from core.drafting_assistance import (
    SUPPORTED_GEOMETRY_SNAP_MODES,
    UNSUPPORTED_GEOMETRY_SNAP_MODES,
    AcquiredGeometryReference,
    ConstraintPipeline,
    GeometryObjectSnapshot,
    GeometryReferenceEligibilityError,
    GeometryReferenceError,
    GeometryReferenceIdentityError,
    GeometryReferenceImageError,
    GeometryReferenceSnapshot,
    ObjectSnapEngine,
    OrthoSettings,
    ReferenceAcquisitionContext,
    SnapCandidate,
    SnapMode,
    SnapSettings,
    TrackingSettings,
    acquire_geometry_reference,
    generate_reference_candidates,
    is_geometry_snap_mode_supported,
    list_eligible_reference_geometries,
    resolve_geometry_reference,
)
from core.geometry_overlay import (
    CircleGeometry,
    GeometryManager,
    GeometryType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from core.measurement.measurement_engine import MeasurementEngine
from features.geometry.geometry_controller import GeometryController


def _make_image_meta(image_id: str = "IMG-TEST-01", width: int = 1920, height: int = 1080) -> ImageMetadata:
    return ImageMetadata(
        image_id=image_id,
        filename=f"{image_id.lower()}.tif",
        width=width,
        height=height,
        channels=3,
    )


# ----------------------------------------------------------------------
# 1. Reference Representation & Snapshot Immutability
# ----------------------------------------------------------------------


def test_reference_serialization_deserialization_and_deep_copy() -> None:
    """Verify JSON round-trip and strict deep-copy immutability of reference snapshots."""
    circle = CircleGeometry(
        geometry_id="CIR-A",
        center=Point2D(250.375, 412.875),
        radius=48.125,
        label="Bore A",
        color="#22D3EE",
        locked=True,
    )
    cand = SnapCandidate(
        position=Point2D(250.375, 412.875),
        snap_mode=SnapMode.CENTER,
        geometry_id="CIR-A",
        distance_px=1.25,
        source_geometry_type=GeometryType.CIRCLE,
        metadata={"matched_via": "rim"},
    )

    ref = acquire_geometry_reference(
        cand,
        [circle],
        active_image_id="IMG-001",
        provenance={"raw_cursor": {"x": 251.0, "y": 413.0}},
    )

    assert ref.reference_id.startswith("GREF-")
    assert ref.source_geometry_id == "CIR-A"
    assert ref.geometry_id == "CIR-A"
    assert ref.source_image_id == "IMG-001"
    assert ref.image_id == "IMG-001"
    assert ref.geometry_type == GeometryType.CIRCLE
    assert ref.snap_mode == SnapMode.CENTER
    assert ref.acquired_point == Point2D(250.375, 412.875)
    assert ref.source_geometry_snapshot.locked is True
    assert ref.source_geometry_snapshot.label == "Bore A"

    # Mutating returned dicts must not mutate internal snapshot state
    defn_copy = ref.original_geometry_definition
    defn_copy["center"]["x"] = -9999.0
    defn_copy["radius"] = 0.0
    meta_copy = ref.metadata
    meta_copy["matched_via"] = "corrupted"
    prov_copy = ref.provenance
    prov_copy["raw_cursor"]["x"] = -1.0

    assert ref.original_geometry_definition["center"]["x"] == pytest.approx(250.375)
    assert ref.original_geometry_definition["radius"] == pytest.approx(48.125)
    assert ref.metadata["matched_via"] == "rim"
    assert ref.provenance["raw_cursor"]["x"] == pytest.approx(251.0)

    # Full JSON serialization and deserialization round-trip
    payload_str = json.dumps(ref.to_dict())
    restored = AcquiredGeometryReference.from_dict(json.loads(payload_str))
    assert restored == ref
    assert restored.acquired_point == Point2D(250.375, 412.875)
    assert restored.original_geometry_definition == {
        "center": {"x": 250.375, "y": 412.875},
        "radius": 48.125,
    }


def test_source_geometry_modification_and_deletion_do_not_affect_snapshot() -> None:
    """Modifying or deleting the original geometry must not alter an acquired snapshot."""
    controller = GeometryController()
    img = _make_image_meta("IMG- SNAP-01")
    controller.switch_active_image(img, save_pending=False)

    circle = controller.create_circle(
        Point2D(120.5, 340.25),
        60.0,
        label="Original Bore",
    )
    settings = SnapSettings(enabled=True)
    ref = controller.resolve_geometry_reference(
        Point2D(121.0, 340.0),
        settings,
    )
    assert ref is not None
    assert ref.source_geometry_id == circle.geometry_id
    assert ref.snap_mode == SnapMode.CENTER
    assert ref.acquired_point == Point2D(120.5, 340.25)

    # 1. Move, resize, and rename original geometry in GeometryController
    controller.move_geometry(circle.geometry_id, 50.0, -30.0)
    controller.resize_geometry(circle.geometry_id, 1, Point2D(270.5, 310.25))
    controller.update_properties(circle.geometry_id, label="Renamed Bore")

    # Snapshot must still reflect exact original coordinates, radius, and label
    assert ref.acquired_point == Point2D(120.5, 340.25)
    assert ref.original_geometry_definition == {
        "center": {"x": 120.5, "y": 340.25},
        "radius": 60.0,
    }
    assert ref.source_geometry_snapshot.label == "Original Bore"

    # 2. Delete original geometry completely
    assert controller.delete_geometry(circle.geometry_id) is True
    assert controller.list_geometries() == []

    # Snapshot remains valid, serializable, and able to reconstruct the original geometry
    reconstructed = ref.source_geometry_snapshot.to_geometry_object()
    assert isinstance(reconstructed, CircleGeometry)
    assert reconstructed.center == Point2D(120.5, 340.25)
    assert reconstructed.radius == pytest.approx(60.0)
    assert GeometryReferenceSnapshot.from_dict(ref.to_dict()) == ref.snapshot


# ----------------------------------------------------------------------
# 2. Read-Only Reference Access & Protection
# ----------------------------------------------------------------------


def test_read_only_access_excludes_hidden_includes_locked_and_protects_internals() -> None:
    """Verify hidden exclusion, locked inclusion, and protection against external mutation."""
    controller = GeometryController()
    controller.switch_active_image(_make_image_meta("IMG-RO-01"), save_pending=False)

    p_vis = controller.create_point(Point2D(10.0, 20.0), label="Visible Point")
    p_hid = controller.create_point(Point2D(30.0, 40.0), label="Hidden Point")
    controller.set_visibility(p_hid.geometry_id, False)

    c_lock = controller.create_circle(Point2D(100.0, 100.0), 25.0, label="Locked Circle")
    controller.set_locked(c_lock.geometry_id, True)

    refs = controller.list_reference_geometries()
    assert isinstance(refs, tuple)
    ref_ids = {g.geometry_id for g in refs}
    assert p_vis.geometry_id in ref_ids
    assert c_lock.geometry_id in ref_ids
    assert p_hid.geometry_id not in ref_ids

    # Mutating a returned GeometryObject must not affect GeometryController/GeometryManager
    for g in refs:
        if isinstance(g, PointGeometry):
            g.position = Point2D(-500.0, -500.0)
            g.label = "Hacked"
    stored_pt = controller.get_geometry(p_vis.geometry_id)
    assert isinstance(stored_pt, PointGeometry)
    assert stored_pt.position == Point2D(10.0, 20.0)
    assert stored_pt.label == "Visible Point"

    # Locked geometry is eligible for snapping by default (exclude_locked=False)
    settings = SnapSettings(enabled=True, exclude_locked=False)
    locked_ref = controller.resolve_geometry_reference(Point2D(101.0, 99.5), settings)
    assert locked_ref is not None
    assert locked_ref.source_geometry_id == c_lock.geometry_id
    assert locked_ref.snap_mode == SnapMode.CENTER

    # When SnapSettings explicitly sets exclude_locked=True, locked geometry is skipped
    strict_settings = SnapSettings(enabled=True, exclude_locked=True)
    assert controller.resolve_geometry_reference(Point2D(101.0, 99.5), strict_settings) is None

    # Attempting to directly acquire a hidden geometry candidate is rejected
    hidden_cand = SnapCandidate(
        position=Point2D(30.0, 40.0),
        snap_mode=SnapMode.ENDPOINT,
        geometry_id=p_hid.geometry_id,
        distance_px=0.0,
        source_geometry_type=GeometryType.POINT,
        metadata={"sub": "point"},
    )
    with pytest.raises(GeometryReferenceEligibilityError):
        controller.acquire_geometry_reference(hidden_cand)


# ----------------------------------------------------------------------
# 3. Coordinate Integrity Across Pan, Zoom & Fractional Coordinates
# ----------------------------------------------------------------------


def test_coordinate_integrity_across_pan_zoom_and_subpixel_values() -> None:
    """Pan, zoom, and viewport scaling must never alter acquired source-image coordinates."""
    controller = GeometryController()
    controller.switch_active_image(_make_image_meta("IMG-COORD-01"), save_pending=False)

    exact_center = Point2D(512.15625, 384.84375)
    exact_radius = 73.53125
    circle = controller.create_circle(exact_center, exact_radius)
    settings = SnapSettings(enabled=True, tolerance_px=12.0)

    transforms = [
        CoordinateTransform(zoom=1.0, pan_x=0.0, pan_y=0.0),
        CoordinateTransform(zoom=0.5, pan_x=120.0, pan_y=-45.0),
        CoordinateTransform(zoom=4.25, pan_x=-800.5, pan_y=310.25),
        CoordinateTransform(zoom=16.0, pan_x=-3200.0, pan_y=-2400.0),
    ]
    for tf in transforms:
        ref = controller.resolve_geometry_reference(
            Point2D(exact_center.x + 0.2, exact_center.y - 0.15),
            settings,
            transform=tf,
        )
        assert ref is not None
        assert ref.source_geometry_id == circle.geometry_id
        assert ref.acquired_point.x == exact_center.x
        assert ref.acquired_point.y == exact_center.y


# ----------------------------------------------------------------------
# 4. Eligibility & Metadata Validation
# ----------------------------------------------------------------------


def test_supported_snap_modes_across_all_geometry_types() -> None:
    """Verify all supported geometry/snap-mode combinations can be generated and acquired."""
    pt_geom = PointGeometry(geometry_id="PT-1", position=Point2D(25.5, 35.5))
    line_geom = LineGeometry(
        geometry_id="LN-1",
        start=Point2D(100.0, 100.0),
        end=Point2D(200.0, 100.0),
    )
    line_cross = LineGeometry(
        geometry_id="LN-2",
        start=Point2D(150.0, 50.0),
        end=Point2D(150.0, 150.0),
    )
    circle_geom = CircleGeometry(
        geometry_id="CR-1",
        center=Point2D(300.0, 300.0),
        radius=50.0,
    )
    rect_geom = RectangleGeometry(
        geometry_id="RC-1",
        origin=Point2D(400.0, 100.0),
        width=80.0,
        height=40.0,
    )
    geoms = [pt_geom, line_geom, line_cross, circle_geom, rect_geom]
    all_modes = {mode: True for mode in SnapMode}
    settings = SnapSettings(enabled=True, enabled_modes=all_modes, tolerance_px=20.0)

    cands = generate_reference_candidates(
        geoms,
        cursor_img=Point2D(140.0, 105.0),
        settings=settings,
        reference_point=Point2D(200.0, 300.0),
    )
    assert len(cands) > 0

    # Every candidate generated by ObjectSnapEngine must be valid and acquirable
    for cand in cands:
        ref = acquire_geometry_reference(cand, geoms, active_image_id="IMG-ELIG")
        assert ref.source_geometry_id == cand.geometry_id
        assert ref.snap_mode == cand.snap_mode
        assert ref.acquired_point == cand.position
        if cand.snap_mode == SnapMode.INTERSECTION:
            assert ref.secondary_geometry_snapshot is not None
            assert ref.secondary_geometry_id == cand.metadata["other_geometry_id"]


def test_unsupported_geometry_snap_combinations_and_invalid_metadata_rejected() -> None:
    """Verify unsupported geometry/snap combinations and malformed candidate metadata fail safely."""
    pt_geom = PointGeometry(geometry_id="PT-1", position=Point2D(10.0, 10.0))
    line_geom = LineGeometry(
        geometry_id="LN-1",
        start=Point2D(0.0, 0.0),
        end=Point2D(100.0, 0.0),
    )
    circle_geom = CircleGeometry(
        geometry_id="CR-1",
        center=Point2D(50.0, 50.0),
        radius=25.0,
    )
    rect_geom = RectangleGeometry(
        geometry_id="RC-1",
        origin=Point2D(10.0, 10.0),
        width=40.0,
        height=20.0,
    )
    geoms_by_type = {
        GeometryType.POINT: pt_geom,
        GeometryType.LINE: line_geom,
        GeometryType.CIRCLE: circle_geom,
        GeometryType.RECTANGLE: rect_geom,
    }
    geoms = list(geoms_by_type.values())

    # 1. Every unsupported combination in UNSUPPORTED_GEOMETRY_SNAP_MODES must be rejected
    for gtype, unsupported_modes in UNSUPPORTED_GEOMETRY_SNAP_MODES.items():
        geom = geoms_by_type[gtype]
        for bad_mode in unsupported_modes:
            assert is_geometry_snap_mode_supported(gtype, bad_mode) is False
            bad_cand = SnapCandidate(
                position=Point2D(10.0, 10.0),
                snap_mode=bad_mode,
                geometry_id=geom.geometry_id,
                distance_px=0.0,
                source_geometry_type=gtype,
            )
            with pytest.raises(GeometryReferenceEligibilityError):
                acquire_geometry_reference(bad_cand, geoms, active_image_id="IMG-01")

    # 2. Missing or invalid angle_deg on Circle QUADRANT
    for bad_meta in ({}, {"angle_deg": 45}, {"angle_deg": True}, {"angle_deg": "north"}):
        cand_q = SnapCandidate(
            position=Point2D(75.0, 50.0),
            snap_mode=SnapMode.QUADRANT,
            geometry_id="CR-1",
            distance_px=0.0,
            source_geometry_type=GeometryType.CIRCLE,
            metadata=bad_meta,
        )
        with pytest.raises(GeometryReferenceEligibilityError):
            acquire_geometry_reference(cand_q, geoms, active_image_id="IMG-01")

    # 3. Missing, self-referential, or PointGeometry other_geometry_id on INTERSECTION
    for bad_inter_meta, expected_err in (
        ({}, GeometryReferenceEligibilityError),
        ({"other_geometry_id": ""}, GeometryReferenceEligibilityError),
        ({"other_geometry_id": "LN-1"}, GeometryReferenceEligibilityError),
        ({"other_geometry_id": "PT-1"}, GeometryReferenceEligibilityError),
        ({"other_geometry_id": "MISSING-99"}, GeometryReferenceIdentityError),
    ):
        cand_inter = SnapCandidate(
            position=Point2D(25.0, 0.0),
            snap_mode=SnapMode.INTERSECTION,
            geometry_id="LN-1",
            distance_px=0.0,
            source_geometry_type=GeometryType.LINE,
            metadata=bad_inter_meta,
        )
        with pytest.raises(expected_err):
            acquire_geometry_reference(cand_inter, geoms, active_image_id="IMG-01")

    # 4. Geometry type mismatch or coordinate mismatch (no silent reassignment)
    type_mismatch_cand = SnapCandidate(
        position=Point2D(50.0, 50.0),
        snap_mode=SnapMode.CENTER,
        geometry_id="CR-1",
        distance_px=0.0,
        source_geometry_type=GeometryType.RECTANGLE,
    )
    with pytest.raises(GeometryReferenceIdentityError):
        acquire_geometry_reference(type_mismatch_cand, geoms, active_image_id="IMG-01")

    coord_mismatch_cand = SnapCandidate(
        position=Point2D(999.0, 999.0),
        snap_mode=SnapMode.CENTER,
        geometry_id="CR-1",
        distance_px=0.0,
        source_geometry_type=GeometryType.CIRCLE,
    )
    with pytest.raises(GeometryReferenceIdentityError):
        acquire_geometry_reference(coord_mismatch_cand, geoms, active_image_id="IMG-01")


# ----------------------------------------------------------------------
# 5. Image Identity & Temporary Acquisition Context Lifecycle
# ----------------------------------------------------------------------


def test_image_switching_invalidates_context_and_rejects_foreign_references() -> None:
    """Switching images must invalidate temporary context while preserving existing snapshots."""
    controller = GeometryController()

    # No active image initially -> rejected
    with pytest.raises(GeometryReferenceImageError):
        controller.begin_reference_acquisition()
    with pytest.raises(GeometryReferenceImageError):
        controller.list_reference_geometries()

    img1 = _make_image_meta("IMG-A")
    img2 = _make_image_meta("IMG-B")
    controller.switch_active_image(img1, save_pending=False)
    c1 = controller.create_circle(Point2D(100.0, 200.0), 30.0, label="ImgA Circle")

    ctx_a = controller.begin_reference_acquisition()
    assert ctx_a.is_valid is True
    assert ctx_a.image_id == "IMG-A"

    settings = SnapSettings(enabled=True)
    cands_a = ctx_a.generate_candidates(Point2D(100.0, 200.0), settings)
    center_cand_a = next(c for c in cands_a if c.snap_mode == SnapMode.CENTER)
    ref_a = ctx_a.acquire_reference(center_cand_a)
    assert ref_a.source_image_id == "IMG-A"

    # Rejects explicit foreign image_id query while on IMG-A
    with pytest.raises(GeometryReferenceImageError):
        controller.list_reference_geometries(image_id="IMG-B")
    with pytest.raises(GeometryReferenceImageError):
        controller.acquire_geometry_reference(center_cand_a, image_id="IMG-B")

    # Switch to IMG-B
    controller.switch_active_image(img2, save_pending=False)
    assert ctx_a.is_valid is False

    # Old context and old image candidates cannot be acquired after switching
    with pytest.raises(GeometryReferenceImageError):
        ctx_a.list_eligible_geometries()
    with pytest.raises(GeometryReferenceImageError):
        ctx_a.acquire_reference(center_cand_a)
    with pytest.raises(GeometryReferenceImageError):
        controller.acquire_geometry_reference(center_cand_a, image_id="IMG-A")
    with pytest.raises(GeometryReferenceIdentityError):
        # Even without image_id filter, c1 does not exist on IMG-B
        controller.acquire_geometry_reference(center_cand_a)

    # Already-created snapshot from IMG-A remains completely valid
    assert ref_a.source_image_id == "IMG-A"
    assert ref_a.source_geometry_id == c1.geometry_id
    assert ref_a.acquired_point == Point2D(100.0, 200.0)
    assert AcquiredGeometryReference.from_dict(ref_a.to_dict()) == ref_a


# ----------------------------------------------------------------------
# 6. Regression Checks (Measurement, Calibration, Drafting Assistance)
# ----------------------------------------------------------------------


def test_existing_measurement_calibration_and_drafting_unchanged() -> None:
    """Confirm MeasurementEngine, CalibrationProfile, and ConstraintPipeline behave identically."""
    engine = MeasurementEngine()
    prof = CalibrationProfile(
        profile_id="CAL-REG",
        profile_name="10x Objective",
        reference_distance=100.0,
        pixel_distance=200.0,
        unit=MeasurementUnit.MICROMETER,
    )
    rec = engine.create_and_add(
        MeasurementToolType.DISTANCE,
        [Point2D(10.0, 20.0), Point2D(210.0, 20.0)],
        calibration_profile=prof,
    )
    assert rec.pixel_value == pytest.approx(200.0)
    assert rec.physical_value == pytest.approx(100.0)
    assert "geometry_references" not in rec.parameters

    # ConstraintPipeline still resolves OSNAP for geometry overlays unchanged
    circle = CircleGeometry(geometry_id="C-1", center=Point2D(50.0, 50.0), radius=20.0)
    res = ConstraintPipeline.resolve_point(
        Point2D(51.0, 49.0),
        reference_point=None,
        geometries=[circle],
        transform=CoordinateTransform(zoom=1.0),
        osnap_settings=SnapSettings(enabled=True),
        ortho_settings=OrthoSettings(enabled=False),
        tracking_references=(),
        tracking_settings=TrackingSettings(enabled=False),
    )
    assert res.snapped is True
    assert res.resolved_position == Point2D(50.0, 50.0)
