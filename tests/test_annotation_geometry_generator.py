"""Unit, geometric-correctness, edge-case, and architecture tests for Phase 5C.4.3."""

from __future__ import annotations

import ast
import math
from pathlib import Path

import pytest

from core.geometry_overlay import (
    AnnotationGeometryGenerator,
    AnnotationGeometryStatus,
    AnnotationMarkerType,
    AnnotationPoint,
    AnnotationSegmentRole,
    CircleGeometry,
    DimensionStatus,
    GeometryCalculator,
    GeometryDimension,
    GeometryDimensionAnnotation,
    GeometryDimensionDefinition,
    GeometryDimensionType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    create_default_annotation,
)
from core.measurement.coordinate_transform import Point2D
from features.geometry import GeometryController


def _make_pair(
    geoms,
    dtype: GeometryDimensionType,
    calc_fn,
    *,
    ann_override: GeometryDimensionAnnotation | None = None,
):
    ids = tuple(g.geometry_id for g in geoms)
    defn = GeometryDimensionDefinition(dimension_type=dtype, source_geometry_ids=ids, label="Test")
    res = calc_fn()
    res = GeometryDimension(
        dimension_type=res.dimension_type,
        source_geometry_ids=res.source_geometry_ids,
        pixel_value=res.pixel_value,
        physical_value=res.physical_value,
        unit=res.unit,
        calibration_reference=res.calibration_reference,
        status=res.status,
        metadata=res.metadata,
        dimension_id=res.dimension_id,
        definition_id=defn.definition_id,
    )
    ann = ann_override or create_default_annotation(defn)
    if ann.definition_id != defn.definition_id:
        ann = GeometryDimensionAnnotation(
            annotation_id=ann.annotation_id,
            definition_id=defn.definition_id,
            offset_x=ann.offset_x,
            offset_y=ann.offset_y,
            text_offset_x=ann.text_offset_x,
            text_offset_y=ann.text_offset_y,
            leader_angle_deg=ann.leader_angle_deg,
        )
    return defn, res, ann


# ---------------------------------------------------------------------------
# All 14 Dimension Types & Geometric Correctness
# ---------------------------------------------------------------------------


def test_all_14_dimension_types_generate_valid_primitives() -> None:
    calc = GeometryCalculator()
    gen = AnnotationGeometryGenerator()

    p1 = PointGeometry(geometry_id="P1", position=Point2D(10.0, 20.0))
    p2 = PointGeometry(geometry_id="P2", position=Point2D(50.0, 20.0))
    l1 = LineGeometry(geometry_id="L1", start=Point2D(0.0, 10.0), end=Point2D(40.0, 10.0))
    l2_par = LineGeometry(geometry_id="L2P", start=Point2D(0.0, 30.0), end=Point2D(40.0, 30.0))
    l2_ang = LineGeometry(geometry_id="L2A", start=Point2D(0.0, 10.0), end=Point2D(40.0, 50.0))
    c1 = CircleGeometry(geometry_id="C1", center=Point2D(100.0, 100.0), radius=20.0)
    c2 = CircleGeometry(geometry_id="C2", center=Point2D(170.0, 100.0), radius=10.0)
    r1 = RectangleGeometry(geometry_id="R1", origin=Point2D(200.0, 50.0), width=60.0, height=40.0)

    cases = [
        ([p1, p2], GeometryDimensionType.POINT_TO_POINT_DISTANCE, lambda: calc.point_to_point_distance(p1, p2)),
        ([l1], GeometryDimensionType.LINE_LENGTH, lambda: calc.line_length(l1)),
        ([l2_ang], GeometryDimensionType.LINE_ORIENTATION, lambda: calc.line_orientation(l2_ang)),
        ([c1], GeometryDimensionType.CIRCLE_RADIUS, lambda: calc.circle_radius(c1)),
        ([c1], GeometryDimensionType.CIRCLE_DIAMETER, lambda: calc.circle_diameter(c1)),
        ([c1, c2], GeometryDimensionType.CIRCLE_CENTER_DISTANCE, lambda: calc.circle_center_distance(c1, c2)),
        ([c1, c2], GeometryDimensionType.CIRCLE_EDGE_CLEARANCE, lambda: calc.circle_edge_clearance(c1, c2)),
        ([p1, l1], GeometryDimensionType.POINT_TO_LINE_DISTANCE, lambda: calc.point_to_line_distance(p1, l1)),
        ([l1, l2_par], GeometryDimensionType.PARALLEL_LINE_SEPARATION, lambda: calc.parallel_line_separation(l1, l2_par)),
        ([l1, l2_ang], GeometryDimensionType.LINE_TO_LINE_ANGLE, lambda: calc.line_to_line_angle(l1, l2_ang)),
        ([r1], GeometryDimensionType.RECTANGLE_WIDTH, lambda: calc.rectangle_width(r1)),
        ([r1], GeometryDimensionType.RECTANGLE_HEIGHT, lambda: calc.rectangle_height(r1)),
        ([r1], GeometryDimensionType.RECTANGLE_AREA, lambda: calc.rectangle_area(r1)),
        ([r1], GeometryDimensionType.RECTANGLE_PERIMETER, lambda: calc.rectangle_perimeter(r1)),
    ]

    for geoms, dtype, fn in cases:
        defn, res, ann = _make_pair(geoms, dtype, fn)
        out = gen.generate(geoms, defn, res, ann)
        assert out.status == AnnotationGeometryStatus.VALID, f"Failed for {dtype}"
        assert out.annotation_id == ann.annotation_id
        assert out.definition_id == defn.definition_id
        assert out.text_anchor is not None
        # Deterministic output
        out2 = gen.generate(geoms, defn, res, ann)
        assert out == out2
        # Immutability
        with pytest.raises(Exception):
            out.status = AnnotationGeometryStatus.DEGENERATE  # type: ignore[misc]


def test_specific_geometric_constructions_and_placements() -> None:
    calc = GeometryCalculator()
    gen = AnnotationGeometryGenerator()

    # Circle edge clearance boundary points (separate, tangent, overlapping)
    c1 = CircleGeometry(geometry_id="C1", center=Point2D(0.0, 0.0), radius=10.0)
    c2_sep = CircleGeometry(geometry_id="C2S", center=Point2D(30.0, 0.0), radius=5.0)
    defn, res, ann = _make_pair(
        [c1, c2_sep],
        GeometryDimensionType.CIRCLE_EDGE_CLEARANCE,
        lambda: calc.circle_edge_clearance(c1, c2_sep),
    )
    out_sep = gen.generate([c1, c2_sep], defn, res, ann)
    dim_seg = next(s for s in out_sep.segments if s.role == AnnotationSegmentRole.DIMENSION_LINE)
    assert dim_seg.start == AnnotationPoint(10.0, 0.0)
    assert dim_seg.end == AnnotationPoint(25.0, 0.0)
    assert out_sep.metadata["relationship"] == "separate"

    c2_ovl = CircleGeometry(geometry_id="C2O", center=Point2D(12.0, 0.0), radius=5.0)
    defn_o, res_o, ann_o = _make_pair(
        [c1, c2_ovl],
        GeometryDimensionType.CIRCLE_EDGE_CLEARANCE,
        lambda: calc.circle_edge_clearance(c1, c2_ovl),
    )
    out_ovl = gen.generate([c1, c2_ovl], defn_o, res_o, ann_o)
    assert out_ovl.status == AnnotationGeometryStatus.VALID
    assert out_ovl.metadata["relationship"] == "overlapping"
    assert any(s.role == AnnotationSegmentRole.AUXILIARY_LINE for s in out_ovl.segments)

    # Point-to-line exterior projection -> extension line generated
    pt_ext = PointGeometry(geometry_id="PE", position=Point2D(60.0, 25.0))
    line = LineGeometry(geometry_id="L", start=Point2D(0.0, 10.0), end=Point2D(40.0, 10.0))
    defn_p, res_p, ann_p = _make_pair(
        [pt_ext, line],
        GeometryDimensionType.POINT_TO_LINE_DISTANCE,
        lambda: calc.point_to_line_distance(pt_ext, line),
    )
    out_p2l = gen.generate([pt_ext, line], defn_p, res_p, ann_p)
    assert out_p2l.metadata["projection_outside_segment"] is True
    assert any(s.role == AnnotationSegmentRole.EXTENSION_LINE for s in out_p2l.segments)
    assert any(
        m.marker_type == AnnotationMarkerType.PROJECTION and m.position == AnnotationPoint(60.0, 10.0)
        for m in out_p2l.markers
    )

    # Line-to-line intersection & acute arc
    la = LineGeometry(geometry_id="LA", start=Point2D(0.0, 0.0), end=Point2D(10.0, 0.0))
    lb = LineGeometry(geometry_id="LB", start=Point2D(20.0, 0.0), end=Point2D(30.0, 10.0))
    defn_a, res_a, ann_a = _make_pair(
        [la, lb],
        GeometryDimensionType.LINE_TO_LINE_ANGLE,
        lambda: calc.line_to_line_angle(la, lb),
    )
    out_ang = gen.generate([la, lb], defn_a, res_a, ann_a)
    assert out_ang.status == AnnotationGeometryStatus.VALID
    assert len(out_ang.arcs) == 1
    assert out_ang.arcs[0].center == AnnotationPoint(20.0, 0.0)
    assert out_ang.metadata["acute_span_deg"] == pytest.approx(45.0)

    # Custom leader angle & independent text offsets on Circle Radius
    ann_rad = GeometryDimensionAnnotation(
        definition_id="D", offset_x=5.0, offset_y=-5.0, text_offset_x=10.0, text_offset_y=-10.0, leader_angle_deg=0.0
    )
    defn_r, res_r, ann_r = _make_pair(
        [c1], GeometryDimensionType.CIRCLE_RADIUS, lambda: calc.circle_radius(c1), ann_override=ann_rad
    )
    out_rad = gen.generate([c1], defn_r, res_r, ann_r)
    assert out_rad.segments[0].end == AnnotationPoint(10.0, 0.0)
    assert out_rad.text_anchor == AnnotationPoint(20.0, -15.0)

    # Rectangle Area & Perimeter have no unnecessary dimension lines
    rect = RectangleGeometry(geometry_id="R", origin=Point2D(0.0, 0.0), width=50.0, height=30.0)
    defn_ar, res_ar, ann_ar = _make_pair(
        [rect],
        GeometryDimensionType.RECTANGLE_AREA,
        lambda: calc.rectangle_area(rect),
        ann_override=GeometryDimensionAnnotation(definition_id="D", offset_x=0.0, offset_y=0.0),
    )
    out_area = gen.generate([rect], defn_ar, res_ar, ann_ar)
    assert out_area.segments == ()


# ---------------------------------------------------------------------------
# Edge Cases, Degeneracies, Controller Integration & Architecture Isolation
# ---------------------------------------------------------------------------


def test_edge_cases_degeneracies_and_invalid_references() -> None:
    calc = GeometryCalculator()
    gen = AnnotationGeometryGenerator()

    p_same1 = PointGeometry(geometry_id="P1", position=Point2D(5.0, 5.0))
    p_same2 = PointGeometry(geometry_id="P2", position=Point2D(5.0, 5.0))
    l_zero = LineGeometry(geometry_id="LZ", start=Point2D(0.0, 0.0), end=Point2D(0.0, 0.0))
    l_h1 = LineGeometry(geometry_id="LH1", start=Point2D(0.0, 0.0), end=Point2D(10.0, 0.0))
    l_h2 = LineGeometry(geometry_id="LH2", start=Point2D(0.0, 20.0), end=Point2D(10.0, 20.0))
    l_skew = LineGeometry(geometry_id="LS", start=Point2D(0.0, 0.0), end=Point2D(10.0, 5.0))
    c_zero = CircleGeometry(geometry_id="CZ", center=Point2D(0.0, 0.0), radius=0.0)
    c_con1 = CircleGeometry(geometry_id="CC1", center=Point2D(10.0, 10.0), radius=5.0)
    c_con2 = CircleGeometry(geometry_id="CC2", center=Point2D(10.0, 10.0), radius=8.0)
    r_zero = RectangleGeometry(geometry_id="RZ", origin=Point2D(0.0, 0.0), width=0.0, height=10.0)

    # Coincident points
    d, r, a = _make_pair([p_same1, p_same2], GeometryDimensionType.POINT_TO_POINT_DISTANCE, lambda: calc.point_to_point_distance(p_same1, p_same2))
    assert gen.generate([p_same1, p_same2], d, r, a).status == AnnotationGeometryStatus.DEGENERATE

    # Zero-length line
    d, r, a = _make_pair([l_zero], GeometryDimensionType.LINE_LENGTH, lambda: calc.line_length(l_zero))
    assert gen.generate([l_zero], d, r, a).status == AnnotationGeometryStatus.DEGENERATE

    # Zero-radius circle
    d, r, a = _make_pair([c_zero], GeometryDimensionType.CIRCLE_RADIUS, lambda: calc.circle_radius(c_zero))
    assert gen.generate([c_zero], d, r, a).status == AnnotationGeometryStatus.DEGENERATE

    # Concentric circles edge clearance
    d, r, a = _make_pair([c_con1, c_con2], GeometryDimensionType.CIRCLE_EDGE_CLEARANCE, lambda: calc.circle_edge_clearance(c_con1, c_con2))
    assert gen.generate([c_con1, c_con2], d, r, a).status == AnnotationGeometryStatus.DEGENERATE

    # Non-parallel lines for PARALLEL_LINE_SEPARATION
    d, r, a = _make_pair([l_h1, l_skew], GeometryDimensionType.PARALLEL_LINE_SEPARATION, lambda: calc.parallel_line_separation(l_h1, l_skew))
    assert gen.generate([l_h1, l_skew], d, r, a).status == AnnotationGeometryStatus.NON_PARALLEL

    # Parallel lines for LINE_TO_LINE_ANGLE
    d, r, a = _make_pair([l_h1, l_h2], GeometryDimensionType.LINE_TO_LINE_ANGLE, lambda: calc.line_to_line_angle(l_h1, l_h2))
    assert gen.generate([l_h1, l_h2], d, r, a).status == AnnotationGeometryStatus.DEGENERATE

    # Degenerate rectangle
    d, r, a = _make_pair([r_zero], GeometryDimensionType.RECTANGLE_WIDTH, lambda: calc.rectangle_width(r_zero))
    assert gen.generate([r_zero], d, r, a).status == AnnotationGeometryStatus.DEGENERATE

    # Missing geometry -> INVALID_REFERENCE
    d_miss, r_miss, a_miss = _make_pair([p_same1, p_same2], GeometryDimensionType.POINT_TO_POINT_DISTANCE, lambda: calc.point_to_point_distance(p_same1, p_same2))
    assert gen.generate([p_same1], d_miss, r_miss, a_miss).status == AnnotationGeometryStatus.INVALID_REFERENCE


def test_controller_integration_and_qt_db_independence() -> None:
    ctrl = GeometryController()
    p1 = ctrl.create_point(Point2D(0.0, 0.0))
    p2 = ctrl.create_point(Point2D(30.0, 40.0))
    defn = ctrl.create_dimension_definition(
        GeometryDimensionType.POINT_TO_POINT_DISTANCE, (p1.geometry_id, p2.geometry_id)
    )
    generated = ctrl.generate_annotation_geometries()
    assert len(generated) == 1
    assert generated[0].definition_id == defn.definition_id
    assert generated[0].status == AnnotationGeometryStatus.VALID

    # Architecture check: zero Qt, DB, or UI imports
    forbidden = ("PySide6", "PyQt", "database", "ui")
    for path in (
        Path("core/geometry_overlay/annotation_geometry.py"),
        Path("core/geometry_overlay/annotation_geometry_generator.py"),
    ):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden)
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden)
