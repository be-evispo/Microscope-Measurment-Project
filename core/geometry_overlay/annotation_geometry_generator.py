"""Stateless, deterministic generator for dimension annotation geometry.

Produces source-image primitives (``GeneratedAnnotationGeometry``) from
``GeometryObject``s, ``GeometryDimensionDefinition``, ``GeometryDimension``,
and ``GeometryDimensionAnnotation`` without mutating inputs or depending on Qt,
calibration, viewport scale, or database layers.
"""

from __future__ import annotations

import math
from typing import Mapping, Sequence

from core.geometry_overlay.annotation_geometry import (
    AnnotationArc,
    AnnotationArcRole,
    AnnotationGeometryStatus,
    AnnotationMarker,
    AnnotationMarkerType,
    AnnotationPoint,
    AnnotationSegment,
    AnnotationSegmentRole,
    GeneratedAnnotationGeometry,
)
from core.geometry_overlay.geometry_calculator import GeometryCalculator
from core.geometry_overlay.geometry_models import (
    CircleGeometry,
    DimensionStatus,
    GeometryDimension,
    GeometryDimensionAnnotation,
    GeometryDimensionDefinition,
    GeometryDimensionType,
    GeometryObject,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    normalize_dimension_geometries,
    validate_dimension_compatibility,
)
from core.measurement.coordinate_transform import Point2D
from core.measurement.geometry import euclidean_distance, parallel_line_distance

_TOL = GeometryCalculator.DEGENERATE_LENGTH_TOL
_PAR_TOL_SIN = math.sin(GeometryCalculator.DEFAULT_PARALLEL_ANGLE_TOL_RAD)


def _pt(p: Point2D) -> AnnotationPoint:
    return AnnotationPoint(p.x, p.y)


def _is_finite_pt(p: Point2D) -> bool:
    return math.isfinite(p.x) and math.isfinite(p.y)


def _is_finite_annotation(ann: GeometryDimensionAnnotation) -> bool:
    vals = (ann.offset_x, ann.offset_y, ann.text_offset_x, ann.text_offset_y)
    if not all(math.isfinite(v) for v in vals):
        return False
    if ann.leader_angle_deg is not None and not math.isfinite(ann.leader_angle_deg):
        return False
    return True


def _point_on_segment_param(p: Point2D, a: Point2D, b: Point2D) -> float:
    dx = b.x - a.x
    dy = b.y - a.y
    len2 = dx * dx + dy * dy
    if len2 <= _TOL * _TOL:
        return 0.0
    return ((p.x - a.x) * dx + (p.y - a.y) * dy) / len2


class AnnotationGeometryGenerator:
    """Stateless generator converting dimension definitions & placements into primitives."""

    DEFAULT_ANGLE_ARC_RADIUS: float = 28.0

    def generate(
        self,
        geometry_objects: Sequence[GeometryObject] | Mapping[str, GeometryObject],
        dimension_definition: GeometryDimensionDefinition,
        dimension_result: GeometryDimension,
        annotation: GeometryDimensionAnnotation,
    ) -> GeneratedAnnotationGeometry:
        """Generate deterministic source-image annotation primitives."""
        by_id: dict[str, GeometryObject] = (
            dict(geometry_objects)
            if isinstance(geometry_objects, Mapping)
            else {g.geometry_id: g for g in geometry_objects}
        )

        def _invalid(status: AnnotationGeometryStatus, reason: str) -> GeneratedAnnotationGeometry:
            return GeneratedAnnotationGeometry(
                annotation_id=annotation.annotation_id,
                definition_id=dimension_definition.definition_id,
                dimension_type=dimension_definition.dimension_type,
                status=status,
                metadata={"reason": reason},
            )

        if annotation.definition_id != dimension_definition.definition_id:
            return _invalid(
                AnnotationGeometryStatus.INVALID_REFERENCE,
                "Annotation definition_id does not match dimension_definition.",
            )
        if (
            dimension_result.definition_id is not None
            and dimension_result.definition_id != dimension_definition.definition_id
        ):
            return _invalid(
                AnnotationGeometryStatus.INVALID_REFERENCE,
                "Dimension result definition_id does not match dimension_definition.",
            )
        if dimension_result.dimension_type != dimension_definition.dimension_type:
            return _invalid(
                AnnotationGeometryStatus.INVALID_REFERENCE,
                "Dimension result dimension_type does not match dimension_definition.",
            )
        if dimension_result.status == DimensionStatus.INVALID_REFERENCE:
            return _invalid(
                AnnotationGeometryStatus.INVALID_REFERENCE,
                "Dimension result reports INVALID_REFERENCE.",
            )
        if not _is_finite_annotation(annotation):
            return _invalid(AnnotationGeometryStatus.DEGENERATE, "Non-finite annotation offsets.")

        missing = [gid for gid in dimension_definition.source_geometry_ids if gid not in by_id]
        if missing:
            return _invalid(
                AnnotationGeometryStatus.INVALID_REFERENCE,
                f"Missing referenced geometry: {missing}",
            )

        raw_objs = [by_id[gid] for gid in dimension_definition.source_geometry_ids]
        ok, reason = validate_dimension_compatibility(dimension_definition.dimension_type, raw_objs)
        if not ok:
            return _invalid(AnnotationGeometryStatus.INVALID_REFERENCE, reason)

        objs = normalize_dimension_geometries(dimension_definition.dimension_type, raw_objs)
        dtype = dimension_definition.dimension_type

        if dtype == GeometryDimensionType.POINT_TO_POINT_DISTANCE:
            p1, p2 = objs[0], objs[1]
            assert isinstance(p1, PointGeometry) and isinstance(p2, PointGeometry)
            return self._gen_linear_span(
                annotation, dimension_definition, p1.position, p2.position, is_circle_centers=False
            )

        if dtype == GeometryDimensionType.LINE_LENGTH:
            line = objs[0]
            assert isinstance(line, LineGeometry)
            return self._gen_linear_span(
                annotation, dimension_definition, line.start, line.end, is_circle_centers=False
            )

        if dtype == GeometryDimensionType.LINE_ORIENTATION:
            line = objs[0]
            assert isinstance(line, LineGeometry)
            return self._gen_line_orientation(annotation, dimension_definition, line)

        if dtype == GeometryDimensionType.CIRCLE_RADIUS:
            circle = objs[0]
            assert isinstance(circle, CircleGeometry)
            return self._gen_circle_radius(annotation, dimension_definition, circle)

        if dtype == GeometryDimensionType.CIRCLE_DIAMETER:
            circle = objs[0]
            assert isinstance(circle, CircleGeometry)
            return self._gen_circle_diameter(annotation, dimension_definition, circle)

        if dtype == GeometryDimensionType.CIRCLE_CENTER_DISTANCE:
            c1, c2 = objs[0], objs[1]
            assert isinstance(c1, CircleGeometry) and isinstance(c2, CircleGeometry)
            return self._gen_linear_span(
                annotation, dimension_definition, c1.center, c2.center, is_circle_centers=True
            )

        if dtype == GeometryDimensionType.CIRCLE_EDGE_CLEARANCE:
            c1, c2 = objs[0], objs[1]
            assert isinstance(c1, CircleGeometry) and isinstance(c2, CircleGeometry)
            return self._gen_circle_edge_clearance(annotation, dimension_definition, c1, c2)

        if dtype == GeometryDimensionType.POINT_TO_LINE_DISTANCE:
            pt, line = objs[0], objs[1]
            assert isinstance(pt, PointGeometry) and isinstance(line, LineGeometry)
            return self._gen_point_to_line(
                annotation, dimension_definition, dimension_result, pt, line
            )

        if dtype == GeometryDimensionType.PARALLEL_LINE_SEPARATION:
            l1, l2 = objs[0], objs[1]
            assert isinstance(l1, LineGeometry) and isinstance(l2, LineGeometry)
            return self._gen_parallel_lines(
                annotation, dimension_definition, dimension_result, l1, l2
            )

        if dtype == GeometryDimensionType.LINE_TO_LINE_ANGLE:
            l1, l2 = objs[0], objs[1]
            assert isinstance(l1, LineGeometry) and isinstance(l2, LineGeometry)
            return self._gen_line_to_line_angle(annotation, dimension_definition, l1, l2)

        if dtype == GeometryDimensionType.RECTANGLE_WIDTH:
            rect = objs[0]
            assert isinstance(rect, RectangleGeometry)
            p1 = rect.origin
            p2 = Point2D(rect.origin.x + rect.width, rect.origin.y)
            return self._gen_linear_span(
                annotation, dimension_definition, p1, p2, is_circle_centers=False
            )

        if dtype == GeometryDimensionType.RECTANGLE_HEIGHT:
            rect = objs[0]
            assert isinstance(rect, RectangleGeometry)
            p1 = rect.origin
            p2 = Point2D(rect.origin.x, rect.origin.y + rect.height)
            return self._gen_linear_span(
                annotation, dimension_definition, p1, p2, is_circle_centers=False
            )

        if dtype == GeometryDimensionType.RECTANGLE_AREA:
            rect = objs[0]
            assert isinstance(rect, RectangleGeometry)
            return self._gen_rectangle_area(annotation, dimension_definition, rect)

        if dtype == GeometryDimensionType.RECTANGLE_PERIMETER:
            rect = objs[0]
            assert isinstance(rect, RectangleGeometry)
            return self._gen_rectangle_perimeter(annotation, dimension_definition, rect)

        return _invalid(
            AnnotationGeometryStatus.UNSUPPORTED,
            f"Unsupported dimension_type: {dtype.value}",
        )

    # ------------------------------------------------------------------
    # Primitive Builders per Dimension Type
    # ------------------------------------------------------------------

    def _gen_linear_span(
        self,
        ann: GeometryDimensionAnnotation,
        defn: GeometryDimensionDefinition,
        a: Point2D,
        b: Point2D,
        *,
        is_circle_centers: bool,
    ) -> GeneratedAnnotationGeometry:
        if not (_is_finite_pt(a) and _is_finite_pt(b)):
            return GeneratedAnnotationGeometry(
                annotation_id=ann.annotation_id,
                definition_id=defn.definition_id,
                dimension_type=defn.dimension_type,
                status=AnnotationGeometryStatus.DEGENERATE,
                metadata={"reason": "non_finite_coordinates"},
            )
        dist = euclidean_distance(a, b)
        if dist <= _TOL:
            anchor = AnnotationPoint(
                a.x + ann.offset_x + ann.text_offset_x,
                a.y + ann.offset_y + ann.text_offset_y,
            )
            mtype = AnnotationMarkerType.CENTER if is_circle_centers else AnnotationMarkerType.ENDPOINT
            return GeneratedAnnotationGeometry(
                annotation_id=ann.annotation_id,
                definition_id=defn.definition_id,
                dimension_type=defn.dimension_type,
                markers=(AnnotationMarker(_pt(a), mtype),),
                text_anchor=anchor,
                status=AnnotationGeometryStatus.DEGENERATE,
                metadata={"reason": "coincident_or_zero_length"},
            )

        oa = AnnotationPoint(a.x + ann.offset_x, a.y + ann.offset_y)
        ob = AnnotationPoint(b.x + ann.offset_x, b.y + ann.offset_y)
        segments: list[AnnotationSegment] = []
        if abs(ann.offset_x) > _TOL or abs(ann.offset_y) > _TOL:
            segments.append(AnnotationSegment(_pt(a), oa, AnnotationSegmentRole.EXTENSION_LINE))
            segments.append(AnnotationSegment(_pt(b), ob, AnnotationSegmentRole.EXTENSION_LINE))
        segments.append(AnnotationSegment(oa, ob, AnnotationSegmentRole.DIMENSION_LINE))

        ang_ab = math.degrees(math.atan2(b.y - a.y, b.x - a.x))
        ang_ba = (ang_ab + 180.0) % 360.0
        mtype = AnnotationMarkerType.CENTER if is_circle_centers else AnnotationMarkerType.ENDPOINT
        markers = (
            AnnotationMarker(_pt(a), mtype),
            AnnotationMarker(_pt(b), mtype),
            AnnotationMarker(oa, AnnotationMarkerType.ARROW, angle_deg=ang_ba),
            AnnotationMarker(ob, AnnotationMarkerType.ARROW, angle_deg=ang_ab),
        )
        text_anchor = AnnotationPoint(
            0.5 * (oa.x + ob.x) + ann.text_offset_x,
            0.5 * (oa.y + ob.y) + ann.text_offset_y,
        )
        return GeneratedAnnotationGeometry(
            annotation_id=ann.annotation_id,
            definition_id=defn.definition_id,
            dimension_type=defn.dimension_type,
            segments=tuple(segments),
            markers=markers,
            text_anchor=text_anchor,
            status=AnnotationGeometryStatus.VALID,
        )

    def _gen_line_orientation(
        self,
        ann: GeometryDimensionAnnotation,
        defn: GeometryDimensionDefinition,
        line: LineGeometry,
    ) -> GeneratedAnnotationGeometry:
        dx = line.end.x - line.start.x
        dy = line.end.y - line.start.y
        length = math.hypot(dx, dy)
        if length <= _TOL:
            return GeneratedAnnotationGeometry(
                annotation_id=ann.annotation_id,
                definition_id=defn.definition_id,
                dimension_type=defn.dimension_type,
                status=AnnotationGeometryStatus.DEGENERATE,
                metadata={"reason": "zero_length_line"},
            )

        angle_deg = math.degrees(math.atan2(dy, dx)) % 180.0
        if angle_deg >= 180.0 or math.isclose(angle_deg, 180.0, abs_tol=1e-12):
            angle_deg = 0.0

        origin = line.start
        arc_r = min(max(length * 0.4, 18.0), length)
        ref_end = AnnotationPoint(origin.x + arc_r, origin.y)
        segments = (
            AnnotationSegment(_pt(origin), ref_end, AnnotationSegmentRole.REFERENCE_LINE),
        )
        arcs = (
            AnnotationArc(
                center=_pt(origin),
                radius=arc_r,
                start_angle_deg=0.0,
                end_angle_deg=angle_deg,
                clockwise=False,  # +Y is down, so +angle rotates clockwise visually from +X
                role=AnnotationArcRole.ORIENTATION_ARC,
            ),
        )
        bisector = math.radians(angle_deg * 0.5)
        text_anchor = AnnotationPoint(
            origin.x + (arc_r + 12.0) * math.cos(bisector) + ann.offset_x + ann.text_offset_x,
            origin.y + (arc_r + 12.0) * math.sin(bisector) + ann.offset_y + ann.text_offset_y,
        )
        return GeneratedAnnotationGeometry(
            annotation_id=ann.annotation_id,
            definition_id=defn.definition_id,
            dimension_type=defn.dimension_type,
            segments=segments,
            arcs=arcs,
            markers=(AnnotationMarker(_pt(origin), AnnotationMarkerType.ORIGIN),),
            text_anchor=text_anchor,
            status=AnnotationGeometryStatus.VALID,
            metadata={"orientation_deg": angle_deg},
        )

    def _gen_circle_radius(
        self,
        ann: GeometryDimensionAnnotation,
        defn: GeometryDimensionDefinition,
        circle: CircleGeometry,
    ) -> GeneratedAnnotationGeometry:
        if circle.radius <= _TOL:
            return GeneratedAnnotationGeometry(
                annotation_id=ann.annotation_id,
                definition_id=defn.definition_id,
                dimension_type=defn.dimension_type,
                markers=(AnnotationMarker(_pt(circle.center), AnnotationMarkerType.CENTER),),
                text_anchor=AnnotationPoint(
                    circle.center.x + ann.offset_x + ann.text_offset_x,
                    circle.center.y + ann.offset_y + ann.text_offset_y,
                ),
                status=AnnotationGeometryStatus.DEGENERATE,
                metadata={"reason": "zero_radius_circle"},
            )

        ang_deg = 45.0 if ann.leader_angle_deg is None else float(ann.leader_angle_deg)
        rad = math.radians(ang_deg)
        rim = AnnotationPoint(
            circle.center.x + circle.radius * math.cos(rad),
            circle.center.y + circle.radius * math.sin(rad),
        )
        c_pt = _pt(circle.center)
        return GeneratedAnnotationGeometry(
            annotation_id=ann.annotation_id,
            definition_id=defn.definition_id,
            dimension_type=defn.dimension_type,
            segments=(AnnotationSegment(c_pt, rim, AnnotationSegmentRole.DIMENSION_LINE),),
            markers=(
                AnnotationMarker(c_pt, AnnotationMarkerType.CENTER),
                AnnotationMarker(rim, AnnotationMarkerType.ENDPOINT),
                AnnotationMarker(rim, AnnotationMarkerType.ARROW, angle_deg=ang_deg),
            ),
            text_anchor=AnnotationPoint(
                0.5 * (c_pt.x + rim.x) + ann.offset_x + ann.text_offset_x,
                0.5 * (c_pt.y + rim.y) + ann.offset_y + ann.text_offset_y,
            ),
            status=AnnotationGeometryStatus.VALID,
        )

    def _gen_circle_diameter(
        self,
        ann: GeometryDimensionAnnotation,
        defn: GeometryDimensionDefinition,
        circle: CircleGeometry,
    ) -> GeneratedAnnotationGeometry:
        if circle.radius <= _TOL:
            return GeneratedAnnotationGeometry(
                annotation_id=ann.annotation_id,
                definition_id=defn.definition_id,
                dimension_type=defn.dimension_type,
                markers=(AnnotationMarker(_pt(circle.center), AnnotationMarkerType.CENTER),),
                text_anchor=AnnotationPoint(
                    circle.center.x + ann.offset_x + ann.text_offset_x,
                    circle.center.y + ann.offset_y + ann.text_offset_y,
                ),
                status=AnnotationGeometryStatus.DEGENERATE,
                metadata={"reason": "zero_radius_circle"},
            )

        ang_deg = 45.0 if ann.leader_angle_deg is None else float(ann.leader_angle_deg)
        rad = math.radians(ang_deg)
        dx = circle.radius * math.cos(rad)
        dy = circle.radius * math.sin(rad)
        p1 = AnnotationPoint(circle.center.x - dx, circle.center.y - dy)
        p2 = AnnotationPoint(circle.center.x + dx, circle.center.y + dy)
        c_pt = _pt(circle.center)
        return GeneratedAnnotationGeometry(
            annotation_id=ann.annotation_id,
            definition_id=defn.definition_id,
            dimension_type=defn.dimension_type,
            segments=(AnnotationSegment(p1, p2, AnnotationSegmentRole.DIMENSION_LINE),),
            markers=(
                AnnotationMarker(c_pt, AnnotationMarkerType.CENTER),
                AnnotationMarker(p1, AnnotationMarkerType.ENDPOINT),
                AnnotationMarker(p2, AnnotationMarkerType.ENDPOINT),
                AnnotationMarker(p1, AnnotationMarkerType.ARROW, angle_deg=(ang_deg + 180.0) % 360.0),
                AnnotationMarker(p2, AnnotationMarkerType.ARROW, angle_deg=ang_deg),
            ),
            text_anchor=AnnotationPoint(
                c_pt.x + ann.offset_x + ann.text_offset_x,
                c_pt.y + ann.offset_y + ann.text_offset_y,
            ),
            status=AnnotationGeometryStatus.VALID,
        )

    def _gen_circle_edge_clearance(
        self,
        ann: GeometryDimensionAnnotation,
        defn: GeometryDimensionDefinition,
        c1: CircleGeometry,
        c2: CircleGeometry,
    ) -> GeneratedAnnotationGeometry:
        if c1.radius <= _TOL or c2.radius <= _TOL:
            return GeneratedAnnotationGeometry(
                annotation_id=ann.annotation_id,
                definition_id=defn.definition_id,
                dimension_type=defn.dimension_type,
                markers=(
                    AnnotationMarker(_pt(c1.center), AnnotationMarkerType.CENTER),
                    AnnotationMarker(_pt(c2.center), AnnotationMarkerType.CENTER),
                ),
                text_anchor=AnnotationPoint(
                    0.5 * (c1.center.x + c2.center.x) + ann.offset_x + ann.text_offset_x,
                    0.5 * (c1.center.y + c2.center.y) + ann.offset_y + ann.text_offset_y,
                ),
                status=AnnotationGeometryStatus.DEGENERATE,
                metadata={"reason": "zero_radius_circle"},
            )

        d = euclidean_distance(c1.center, c2.center)
        if d <= _TOL:
            return GeneratedAnnotationGeometry(
                annotation_id=ann.annotation_id,
                definition_id=defn.definition_id,
                dimension_type=defn.dimension_type,
                markers=(AnnotationMarker(_pt(c1.center), AnnotationMarkerType.CENTER),),
                text_anchor=AnnotationPoint(
                    c1.center.x + ann.offset_x + ann.text_offset_x,
                    c1.center.y + ann.offset_y + ann.text_offset_y,
                ),
                status=AnnotationGeometryStatus.DEGENERATE,
                metadata={"reason": "concentric_circles"},
            )

        ux = (c2.center.x - c1.center.x) / d
        uy = (c2.center.y - c1.center.y) / d
        b1 = AnnotationPoint(c1.center.x + ux * c1.radius, c1.center.y + uy * c1.radius)
        b2 = AnnotationPoint(c2.center.x - ux * c2.radius, c2.center.y - uy * c2.radius)
        clearance = d - c1.radius - c2.radius
        ang_12 = math.degrees(math.atan2(uy, ux))
        ang_21 = (ang_12 + 180.0) % 360.0

        ob1 = AnnotationPoint(b1.x + ann.offset_x, b1.y + ann.offset_y)
        ob2 = AnnotationPoint(b2.x + ann.offset_x, b2.y + ann.offset_y)
        segments: list[AnnotationSegment] = []
        if abs(ann.offset_x) > _TOL or abs(ann.offset_y) > _TOL:
            segments.append(AnnotationSegment(b1, ob1, AnnotationSegmentRole.EXTENSION_LINE))
            segments.append(AnnotationSegment(b2, ob2, AnnotationSegmentRole.EXTENSION_LINE))

        if clearance < -_TOL:
            rel = "overlapping"
            # Overlapping: auxiliary segment between crossing boundary points, inward arrows
            segments.append(AnnotationSegment(ob2, ob1, AnnotationSegmentRole.AUXILIARY_LINE))
            arrow1_ang, arrow2_ang = ang_12, ang_21
        elif math.isclose(clearance, 0.0, abs_tol=_TOL):
            rel = "externally_tangent"
            segments.append(AnnotationSegment(ob1, ob2, AnnotationSegmentRole.DIMENSION_LINE))
            arrow1_ang, arrow2_ang = ang_21, ang_12
        else:
            rel = "separate"
            segments.append(AnnotationSegment(ob1, ob2, AnnotationSegmentRole.DIMENSION_LINE))
            arrow1_ang, arrow2_ang = ang_21, ang_12

        markers = (
            AnnotationMarker(_pt(c1.center), AnnotationMarkerType.CENTER),
            AnnotationMarker(_pt(c2.center), AnnotationMarkerType.CENTER),
            AnnotationMarker(b1, AnnotationMarkerType.ENDPOINT),
            AnnotationMarker(b2, AnnotationMarkerType.ENDPOINT),
            AnnotationMarker(ob1, AnnotationMarkerType.ARROW, angle_deg=arrow1_ang),
            AnnotationMarker(ob2, AnnotationMarkerType.ARROW, angle_deg=arrow2_ang),
        )
        text_anchor = AnnotationPoint(
            0.5 * (ob1.x + ob2.x) + ann.text_offset_x,
            0.5 * (ob1.y + ob2.y) + ann.text_offset_y,
        )
        return GeneratedAnnotationGeometry(
            annotation_id=ann.annotation_id,
            definition_id=defn.definition_id,
            dimension_type=defn.dimension_type,
            segments=tuple(segments),
            markers=markers,
            text_anchor=text_anchor,
            status=AnnotationGeometryStatus.VALID,
            metadata={"relationship": rel, "clearance_px": clearance},
        )

    def _gen_point_to_line(
        self,
        ann: GeometryDimensionAnnotation,
        defn: GeometryDimensionDefinition,
        dim_res: GeometryDimension,
        pt: PointGeometry,
        line: LineGeometry,
    ) -> GeneratedAnnotationGeometry:
        if euclidean_distance(line.start, line.end) <= _TOL:
            return GeneratedAnnotationGeometry(
                annotation_id=ann.annotation_id,
                definition_id=defn.definition_id,
                dimension_type=defn.dimension_type,
                status=AnnotationGeometryStatus.DEGENERATE,
                metadata={"reason": "zero_length_line"},
            )

        _, computed_foot = parallel_line_distance(line.start, line.end, pt.position)
        foot = computed_foot
        raw_foot = dim_res.metadata.get("foot")
        if (
            isinstance(raw_foot, (tuple, list))
            and len(raw_foot) == 2
            and math.isfinite(float(raw_foot[0]))
            and math.isfinite(float(raw_foot[1]))
        ):
            cand = Point2D(float(raw_foot[0]), float(raw_foot[1]))
            if euclidean_distance(cand, computed_foot) <= 1e-6:
                foot = cand

        t_param = _point_on_segment_param(foot, line.start, line.end)
        outside_segment = t_param < 0.0 or t_param > 1.0
        segments: list[AnnotationSegment] = [
            AnnotationSegment(_pt(pt.position), _pt(foot), AnnotationSegmentRole.DIMENSION_LINE)
        ]
        if outside_segment:
            nearest_end = line.start if t_param < 0.0 else line.end
            segments.append(
                AnnotationSegment(_pt(nearest_end), _pt(foot), AnnotationSegmentRole.EXTENSION_LINE)
            )

        text_anchor = AnnotationPoint(
            0.5 * (pt.position.x + foot.x) + ann.offset_x + ann.text_offset_x,
            0.5 * (pt.position.y + foot.y) + ann.offset_y + ann.text_offset_y,
        )
        markers = (
            AnnotationMarker(_pt(pt.position), AnnotationMarkerType.ENDPOINT),
            AnnotationMarker(_pt(foot), AnnotationMarkerType.PROJECTION),
        )
        return GeneratedAnnotationGeometry(
            annotation_id=ann.annotation_id,
            definition_id=defn.definition_id,
            dimension_type=defn.dimension_type,
            segments=tuple(segments),
            markers=markers,
            text_anchor=text_anchor,
            status=AnnotationGeometryStatus.VALID,
            metadata={"projection_outside_segment": outside_segment, "t_param": t_param},
        )

    def _gen_parallel_lines(
        self,
        ann: GeometryDimensionAnnotation,
        defn: GeometryDimensionDefinition,
        dim_res: GeometryDimension,
        l1: LineGeometry,
        l2: LineGeometry,
    ) -> GeneratedAnnotationGeometry:
        dx1, dy1 = l1.end.x - l1.start.x, l1.end.y - l1.start.y
        dx2, dy2 = l2.end.x - l2.start.x, l2.end.y - l2.start.y
        len1, len2 = math.hypot(dx1, dy1), math.hypot(dx2, dy2)
        if len1 <= _TOL or len2 <= _TOL:
            return GeneratedAnnotationGeometry(
                annotation_id=ann.annotation_id,
                definition_id=defn.definition_id,
                dimension_type=defn.dimension_type,
                status=AnnotationGeometryStatus.DEGENERATE,
                metadata={"reason": "zero_length_line"},
            )

        sin_theta = abs((dx1 * dy2 - dy1 * dx2) / (len1 * len2))
        if sin_theta > _PAR_TOL_SIN:
            return GeneratedAnnotationGeometry(
                annotation_id=ann.annotation_id,
                definition_id=defn.definition_id,
                dimension_type=defn.dimension_type,
                status=AnnotationGeometryStatus.NON_PARALLEL,
                metadata={"reason": "lines_not_parallel"},
            )

        _, computed_foot = parallel_line_distance(l1.start, l1.end, l2.start)
        foot = computed_foot
        raw_foot = dim_res.metadata.get("foot")
        if (
            isinstance(raw_foot, (tuple, list))
            and len(raw_foot) == 2
            and math.isfinite(float(raw_foot[0]))
            and math.isfinite(float(raw_foot[1]))
        ):
            cand = Point2D(float(raw_foot[0]), float(raw_foot[1]))
            if euclidean_distance(cand, computed_foot) <= 1e-6:
                foot = cand

        t_param = _point_on_segment_param(foot, l1.start, l1.end)
        outside_segment = t_param < 0.0 or t_param > 1.0
        segments: list[AnnotationSegment] = [
            AnnotationSegment(_pt(l2.start), _pt(foot), AnnotationSegmentRole.DIMENSION_LINE)
        ]
        if outside_segment:
            nearest_end = l1.start if t_param < 0.0 else l1.end
            segments.append(
                AnnotationSegment(_pt(nearest_end), _pt(foot), AnnotationSegmentRole.EXTENSION_LINE)
            )

        text_anchor = AnnotationPoint(
            0.5 * (l2.start.x + foot.x) + ann.offset_x + ann.text_offset_x,
            0.5 * (l2.start.y + foot.y) + ann.offset_y + ann.text_offset_y,
        )
        markers = (
            AnnotationMarker(_pt(l2.start), AnnotationMarkerType.ENDPOINT),
            AnnotationMarker(_pt(foot), AnnotationMarkerType.PROJECTION),
        )
        return GeneratedAnnotationGeometry(
            annotation_id=ann.annotation_id,
            definition_id=defn.definition_id,
            dimension_type=defn.dimension_type,
            segments=tuple(segments),
            markers=markers,
            text_anchor=text_anchor,
            status=AnnotationGeometryStatus.VALID,
            metadata={"projection_outside_segment": outside_segment},
        )

    def _gen_line_to_line_angle(
        self,
        ann: GeometryDimensionAnnotation,
        defn: GeometryDimensionDefinition,
        l1: LineGeometry,
        l2: LineGeometry,
    ) -> GeneratedAnnotationGeometry:
        dx1, dy1 = l1.end.x - l1.start.x, l1.end.y - l1.start.y
        dx2, dy2 = l2.end.x - l2.start.x, l2.end.y - l2.start.y
        len1, len2 = math.hypot(dx1, dy1), math.hypot(dx2, dy2)
        if len1 <= _TOL or len2 <= _TOL:
            return GeneratedAnnotationGeometry(
                annotation_id=ann.annotation_id,
                definition_id=defn.definition_id,
                dimension_type=defn.dimension_type,
                status=AnnotationGeometryStatus.DEGENERATE,
                metadata={"reason": "zero_length_line"},
            )

        denom = dx1 * dy2 - dy1 * dx2
        sin_theta = abs(denom) / (len1 * len2)
        if sin_theta <= _PAR_TOL_SIN:
            m1x = 0.5 * (l1.start.x + l1.end.x)
            m1y = 0.5 * (l1.start.y + l1.end.y)
            m2x = 0.5 * (l2.start.x + l2.end.x)
            m2y = 0.5 * (l2.start.y + l2.end.y)
            return GeneratedAnnotationGeometry(
                annotation_id=ann.annotation_id,
                definition_id=defn.definition_id,
                dimension_type=defn.dimension_type,
                text_anchor=AnnotationPoint(
                    0.5 * (m1x + m2x) + ann.offset_x + ann.text_offset_x,
                    0.5 * (m1y + m2y) + ann.offset_y + ann.text_offset_y,
                ),
                status=AnnotationGeometryStatus.DEGENERATE,
                metadata={"reason": "parallel_lines_no_intersection"},
            )

        # Infinite line intersection I = l1.start + t * (dx1, dy1)
        rx, ry = l2.start.x - l1.start.x, l2.start.y - l1.start.y
        t = (rx * dy2 - ry * dx2) / denom
        ix = l1.start.x + t * dx1
        iy = l1.start.y + t * dy1
        inter = AnnotationPoint(ix, iy)

        # Orient unit vectors to represent the acute [0, 90] sector
        u1x, u1y = dx1 / len1, dy1 / len1
        u2x, u2y = dx2 / len2, dy2 / len2
        if u1x * u2x + u1y * u2y < 0.0:
            u2x, u2y = -u2x, -u2y

        a1 = math.degrees(math.atan2(u1y, u1x)) % 360.0
        a2 = math.degrees(math.atan2(u2y, u2x)) % 360.0
        diff = (a2 - a1) % 360.0
        if diff > 180.0:
            a1, a2 = a2, a1
            diff = 360.0 - diff
        mid_rad = math.radians((a1 + diff * 0.5) % 360.0)
        arc_r = self.DEFAULT_ANGLE_ARC_RADIUS

        segments: list[AnnotationSegment] = []
        # Add auxiliary extension lines from each line's midpoint/nearest endpoint to I
        for line in (l1, l2):
            d_start = math.hypot(line.start.x - ix, line.start.y - iy)
            d_end = math.hypot(line.end.x - ix, line.end.y - iy)
            nearest = line.start if d_start <= d_end else line.end
            if min(d_start, d_end) > _TOL:
                segments.append(
                    AnnotationSegment(_pt(nearest), inter, AnnotationSegmentRole.AUXILIARY_LINE)
                )

        arcs = (
            AnnotationArc(
                center=inter,
                radius=arc_r,
                start_angle_deg=a1,
                end_angle_deg=(a1 + diff) % 360.0,
                clockwise=False,
                role=AnnotationArcRole.ANGLE_ARC,
            ),
        )
        text_anchor = AnnotationPoint(
            ix + (arc_r + 12.0) * math.cos(mid_rad) + ann.offset_x + ann.text_offset_x,
            iy + (arc_r + 12.0) * math.sin(mid_rad) + ann.offset_y + ann.text_offset_y,
        )
        return GeneratedAnnotationGeometry(
            annotation_id=ann.annotation_id,
            definition_id=defn.definition_id,
            dimension_type=defn.dimension_type,
            segments=tuple(segments),
            arcs=arcs,
            markers=(AnnotationMarker(inter, AnnotationMarkerType.INTERSECTION),),
            text_anchor=text_anchor,
            status=AnnotationGeometryStatus.VALID,
            metadata={"acute_span_deg": diff},
        )

    def _gen_rectangle_area(
        self,
        ann: GeometryDimensionAnnotation,
        defn: GeometryDimensionDefinition,
        rect: RectangleGeometry,
    ) -> GeneratedAnnotationGeometry:
        is_deg = rect.width <= _TOL or rect.height <= _TOL
        c = rect.center
        anchor = AnnotationPoint(
            c.x + ann.offset_x + ann.text_offset_x,
            c.y + ann.offset_y + ann.text_offset_y,
        )
        inside = (
            rect.origin.x <= anchor.x <= rect.origin.x + rect.width
            and rect.origin.y <= anchor.y <= rect.origin.y + rect.height
        )
        segments: tuple[AnnotationSegment, ...] = (
            ()
            if (inside or is_deg)
            else (AnnotationSegment(_pt(c), anchor, AnnotationSegmentRole.LEADER_LINE),)
        )
        return GeneratedAnnotationGeometry(
            annotation_id=ann.annotation_id,
            definition_id=defn.definition_id,
            dimension_type=defn.dimension_type,
            segments=segments,
            markers=(AnnotationMarker(_pt(c), AnnotationMarkerType.CENTER),),
            text_anchor=anchor,
            status=AnnotationGeometryStatus.DEGENERATE if is_deg else AnnotationGeometryStatus.VALID,
            metadata={"reason": "degenerate_rectangle"} if is_deg else {},
        )

    def _gen_rectangle_perimeter(
        self,
        ann: GeometryDimensionAnnotation,
        defn: GeometryDimensionDefinition,
        rect: RectangleGeometry,
    ) -> GeneratedAnnotationGeometry:
        is_deg = rect.width <= _TOL or rect.height <= _TOL
        base = Point2D(rect.origin.x + rect.width * 0.5, rect.origin.y)
        anchor = AnnotationPoint(
            base.x + ann.offset_x + ann.text_offset_x,
            base.y + ann.offset_y + ann.text_offset_y,
        )
        has_offset = math.hypot(ann.offset_x + ann.text_offset_x, ann.offset_y + ann.text_offset_y) > _TOL
        segments: tuple[AnnotationSegment, ...] = (
            (AnnotationSegment(_pt(base), anchor, AnnotationSegmentRole.LEADER_LINE),)
            if (has_offset and not is_deg)
            else ()
        )
        return GeneratedAnnotationGeometry(
            annotation_id=ann.annotation_id,
            definition_id=defn.definition_id,
            dimension_type=defn.dimension_type,
            segments=segments,
            markers=(AnnotationMarker(_pt(base), AnnotationMarkerType.ORIGIN),),
            text_anchor=anchor,
            status=AnnotationGeometryStatus.DEGENERATE if is_deg else AnnotationGeometryStatus.VALID,
            metadata={"reason": "degenerate_rectangle"} if is_deg else {},
        )
