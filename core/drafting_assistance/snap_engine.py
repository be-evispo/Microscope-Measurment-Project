"""Pure, Qt-free Object Snap (OSNAP) candidate generator (Phase 6.1)."""

from __future__ import annotations

import math
from typing import Collection, Sequence

from core.drafting_assistance.snap_models import SnapCandidate, SnapMode, SnapResult
from core.drafting_assistance.snap_resolver import SnapResolver
from core.drafting_assistance.snap_settings import SnapSettings
from core.geometry_overlay.geometry_models import (
    CircleGeometry,
    GeometryObject,
    GeometryType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from core.measurement.geometry import euclidean_distance

_EPS = 1e-9


def _rect_corners(rect: RectangleGeometry) -> tuple[Point2D, Point2D, Point2D, Point2D]:
    x0, y0 = rect.origin.x, rect.origin.y
    x1, y1 = x0 + rect.width, y0 + rect.height
    return (
        Point2D(x0, y0),
        Point2D(x1, y0),
        Point2D(x1, y1),
        Point2D(x0, y1),
    )


def _rect_edges(rect: RectangleGeometry) -> tuple[tuple[Point2D, Point2D], ...]:
    c0, c1, c2, c3 = _rect_corners(rect)
    return ((c0, c1), (c1, c2), (c2, c3), (c3, c0))


def _project_onto_segment(p: Point2D, a: Point2D, b: Point2D) -> tuple[Point2D, float, float] | None:
    """Return (projected_point, t_unclamped, length) for segment a->b, or None if degenerate."""
    dx = b.x - a.x
    dy = b.y - a.y
    len_sq = dx * dx + dy * dy
    if len_sq <= _EPS * _EPS:
        return None
    t = ((p.x - a.x) * dx + (p.y - a.y) * dy) / len_sq
    return Point2D(a.x + t * dx, a.y + t * dy), t, math.sqrt(len_sq)


def _segment_segment_intersection(
    a1: Point2D, a2: Point2D, b1: Point2D, b2: Point2D
) -> Point2D | None:
    """Return strict segment-segment intersection point, or None if parallel/disjoint."""
    dax = a2.x - a1.x
    day = a2.y - a1.y
    dbx = b2.x - b1.x
    dby = b2.y - b1.y
    det = dax * dby - day * dbx
    if abs(det) <= _EPS:
        return None
    rx = b1.x - a1.x
    ry = b1.y - a1.y
    t = (rx * dby - ry * dbx) / det
    u = (rx * day - ry * dax) / det
    if -_EPS <= t <= 1.0 + _EPS and -_EPS <= u <= 1.0 + _EPS:
        t_c = min(1.0, max(0.0, t))
        return Point2D(a1.x + t_c * dax, a1.y + t_c * day)
    return None


def _segment_circle_intersections(
    a: Point2D, b: Point2D, circle: CircleGeometry
) -> list[Point2D]:
    """Return 0..2 intersection points between finite segment a->b and circle."""
    if circle.radius <= _EPS:
        return []
    dx = b.x - a.x
    dy = b.y - a.y
    len_sq = dx * dx + dy * dy
    if len_sq <= _EPS * _EPS:
        return []
    fx = a.x - circle.center.x
    fy = a.y - circle.center.y
    b_coef = 2.0 * (fx * dx + fy * dy)
    c_coef = fx * fx + fy * fy - circle.radius * circle.radius
    disc = b_coef * b_coef - 4.0 * len_sq * c_coef
    if disc < -_EPS:
        return []
    disc = max(0.0, disc)
    sqrt_d = math.sqrt(disc)
    roots = [(-b_coef - sqrt_d) / (2.0 * len_sq)]
    if sqrt_d > _EPS:
        roots.append((-b_coef + sqrt_d) / (2.0 * len_sq))
    pts: list[Point2D] = []
    for t in roots:
        if -_EPS <= t <= 1.0 + _EPS:
            t_c = min(1.0, max(0.0, t))
            pts.append(Point2D(a.x + t_c * dx, a.y + t_c * dy))
    return pts


def _circle_circle_intersections(c1: CircleGeometry, c2: CircleGeometry) -> list[Point2D]:
    """Return 0..2 intersection points between two non-degenerate circles."""
    if c1.radius <= _EPS or c2.radius <= _EPS:
        return []
    dx = c2.center.x - c1.center.x
    dy = c2.center.y - c1.center.y
    d = math.hypot(dx, dy)
    if d <= _EPS:
        return []  # Concentric
    if d > c1.radius + c2.radius + _EPS or d < abs(c1.radius - c2.radius) - _EPS:
        return []
    a = (c1.radius * c1.radius - c2.radius * c2.radius + d * d) / (2.0 * d)
    h_sq = max(0.0, c1.radius * c1.radius - a * a)
    h = math.sqrt(h_sq)
    ux, uy = dx / d, dy / d
    px = c1.center.x + a * ux
    py = c1.center.y + a * uy
    if h <= _EPS:
        return [Point2D(px, py)]
    return [
        Point2D(px + h * (-uy), py + h * ux),
        Point2D(px - h * (-uy), py - h * ux),
    ]


class ObjectSnapEngine:
    """Stateless CAD-style Object Snap candidate generator and resolver."""

    @staticmethod
    def generate_candidates(
        geometries: Sequence[GeometryObject],
        cursor_img: Point2D,
        settings: SnapSettings,
        *,
        reference_point: Point2D | None = None,
        excluded_geometry_ids: Collection[str] = (),
    ) -> list[SnapCandidate]:
        """Generate all valid OSNAP candidates in source-image coordinates."""
        if not settings.enabled:
            return []

        excluded = set(excluded_geometry_ids)
        active: list[GeometryObject] = [
            g
            for g in geometries
            if g.visible
            and g.geometry_id not in excluded
            and not (settings.exclude_locked and g.locked)
        ]
        if not active:
            return []

        candidates: list[SnapCandidate] = []

        def _add(
            pos: Point2D,
            mode: SnapMode,
            geom: GeometryObject,
            **meta: object,
        ) -> None:
            if not settings.is_mode_enabled(mode):
                return
            candidates.append(
                SnapCandidate(
                    position=pos,
                    snap_mode=mode,
                    geometry_id=geom.geometry_id,
                    distance_px=euclidean_distance(cursor_img, pos),
                    source_geometry_type=geom.geometry_type,
                    metadata=dict(meta),
                )
            )

        perp_source = reference_point if reference_point is not None else cursor_img

        # Single-geometry snaps
        for geom in active:
            if isinstance(geom, PointGeometry):
                _add(geom.position, SnapMode.ENDPOINT, geom, sub="point")
                _add(geom.position, SnapMode.NEAREST, geom, sub="point")
                continue

            if isinstance(geom, LineGeometry):
                _add(geom.start, SnapMode.ENDPOINT, geom, sub="start")
                _add(geom.end, SnapMode.ENDPOINT, geom, sub="end")
                mid = Point2D((geom.start.x + geom.end.x) * 0.5, (geom.start.y + geom.end.y) * 0.5)
                _add(mid, SnapMode.MIDPOINT, geom)

                proj_perp = _project_onto_segment(perp_source, geom.start, geom.end)
                if proj_perp is not None:
                    p_proj, t_perp, _ = proj_perp
                    if 0.0 <= t_perp <= 1.0:
                        _add(p_proj, SnapMode.PERPENDICULAR, geom)
                proj_near = _project_onto_segment(cursor_img, geom.start, geom.end)
                if proj_near is not None:
                    _, t_near, _ = proj_near
                    t_clamped = min(1.0, max(0.0, t_near))
                    near_pt = Point2D(
                        geom.start.x + t_clamped * (geom.end.x - geom.start.x),
                        geom.start.y + t_clamped * (geom.end.y - geom.start.y),
                    )
                    _add(near_pt, SnapMode.NEAREST, geom)
                continue

            if isinstance(geom, RectangleGeometry):
                corners = _rect_corners(geom)
                for idx, corner in enumerate(corners):
                    _add(corner, SnapMode.ENDPOINT, geom, corner=idx)
                center = Point2D(geom.origin.x + geom.width * 0.5, geom.origin.y + geom.height * 0.5)
                _add(center, SnapMode.CENTER, geom)

                best_near: Point2D | None = None
                best_near_d = float("inf")
                for edge_idx, (ea, eb) in enumerate(_rect_edges(geom)):
                    mid = Point2D((ea.x + eb.x) * 0.5, (ea.y + eb.y) * 0.5)
                    _add(mid, SnapMode.MIDPOINT, geom, edge=edge_idx)
                    proj_perp = _project_onto_segment(perp_source, ea, eb)
                    if proj_perp is not None:
                        p_proj, t_perp, _ = proj_perp
                        if 0.0 <= t_perp <= 1.0:
                            _add(p_proj, SnapMode.PERPENDICULAR, geom, edge=edge_idx)
                    proj_near = _project_onto_segment(cursor_img, ea, eb)
                    if proj_near is not None:
                        _, t_near, _ = proj_near
                        t_c = min(1.0, max(0.0, t_near))
                        n_pt = Point2D(ea.x + t_c * (eb.x - ea.x), ea.y + t_c * (eb.y - ea.y))
                        d_n = euclidean_distance(cursor_img, n_pt)
                        if d_n < best_near_d:
                            best_near_d = d_n
                            best_near = n_pt
                if best_near is not None:
                    _add(best_near, SnapMode.NEAREST, geom)
                continue

            if isinstance(geom, CircleGeometry):
                _add(geom.center, SnapMode.CENTER, geom)
                if geom.radius <= _EPS:
                    continue
                cx, cy, r = geom.center.x, geom.center.y, geom.radius
                for deg, qx, qy in (
                    (0, cx + r, cy),
                    (90, cx, cy + r),
                    (180, cx - r, cy),
                    (270, cx, cy - r),
                ):
                    _add(Point2D(qx, qy), SnapMode.QUADRANT, geom, angle_deg=deg)

                dx_c = cursor_img.x - cx
                dy_c = cursor_img.y - cy
                d_c = math.hypot(dx_c, dy_c)
                if d_c > _EPS:
                    circ_pt = Point2D(cx + r * dx_c / d_c, cy + r * dy_c / d_c)
                    _add(circ_pt, SnapMode.NEAREST, geom)

                dx_p = perp_source.x - cx
                dy_p = perp_source.y - cy
                d_p = math.hypot(dx_p, dy_p)
                if d_p > _EPS:
                    ux, uy = dx_p / d_p, dy_p / d_p
                    _add(Point2D(cx + r * ux, cy + r * uy), SnapMode.PERPENDICULAR, geom)
                    if reference_point is not None:
                        _add(Point2D(cx - r * ux, cy - r * uy), SnapMode.PERPENDICULAR, geom)

                if reference_point is not None and settings.is_mode_enabled(SnapMode.TANGENT):
                    rx = reference_point.x - cx
                    ry = reference_point.y - cy
                    d_ref = math.hypot(rx, ry)
                    if d_ref > r + _EPS:
                        base_ang = math.atan2(ry, rx)
                        alpha = math.acos(min(1.0, max(-1.0, r / d_ref)))
                        for sign in (1.0, -1.0):
                            ang = base_ang + sign * alpha
                            t_pt = Point2D(cx + r * math.cos(ang), cy + r * math.sin(ang))
                            _add(t_pt, SnapMode.TANGENT, geom)

        # Pairwise Intersection snaps
        if settings.is_mode_enabled(SnapMode.INTERSECTION) and len(active) >= 2:
            segments_by_geom: list[tuple[GeometryObject, tuple[tuple[Point2D, Point2D], ...]]] = []
            circles: list[CircleGeometry] = []
            for g in active:
                if isinstance(g, LineGeometry):
                    segments_by_geom.append((g, ((g.start, g.end),)))
                elif isinstance(g, RectangleGeometry):
                    segments_by_geom.append((g, _rect_edges(g)))
                elif isinstance(g, CircleGeometry):
                    circles.append(g)

            # Segment-Segment
            for i in range(len(segments_by_geom)):
                g1, segs1 = segments_by_geom[i]
                for j in range(i + 1, len(segments_by_geom)):
                    g2, segs2 = segments_by_geom[j]
                    for a1, a2 in segs1:
                        for b1, b2 in segs2:
                            inter = _segment_segment_intersection(a1, a2, b1, b2)
                            if inter is not None:
                                _add(inter, SnapMode.INTERSECTION, g1, other_geometry_id=g2.geometry_id)

            # Segment-Circle
            for g_seg, segs in segments_by_geom:
                for circ in circles:
                    for a1, a2 in segs:
                        for inter in _segment_circle_intersections(a1, a2, circ):
                            _add(inter, SnapMode.INTERSECTION, g_seg, other_geometry_id=circ.geometry_id)

            # Circle-Circle
            for i in range(len(circles)):
                for j in range(i + 1, len(circles)):
                    for inter in _circle_circle_intersections(circles[i], circles[j]):
                        _add(inter, SnapMode.INTERSECTION, circles[i], other_geometry_id=circles[j].geometry_id)

        return candidates

    @classmethod
    def snap(
        cls,
        geometries: Sequence[GeometryObject],
        cursor_img: Point2D,
        transform: CoordinateTransform,
        settings: SnapSettings,
        *,
        reference_point: Point2D | None = None,
        excluded_geometry_ids: Collection[str] = (),
    ) -> SnapResult:
        """Generate candidates and resolve the highest-priority snap within tolerance."""
        if not settings.enabled:
            return SnapResult.none(cursor_img)
        candidates = cls.generate_candidates(
            geometries,
            cursor_img,
            settings,
            reference_point=reference_point,
            excluded_geometry_ids=excluded_geometry_ids,
        )
        return SnapResolver.resolve(cursor_img, candidates, transform, settings)
