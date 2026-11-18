"""Pure, Qt-independent hit-testing for dimension annotations (Phase 5C.4.5).

Uses source-image coordinates and viewport zoom to evaluate hit tolerance
in logical viewport pixels without depending on QPainter or Qt widgets.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Sequence

from core.geometry_overlay.annotation_geometry import (
    AnnotationArc,
    AnnotationGeometryStatus,
    GeneratedAnnotationGeometry,
)
from core.measurement.coordinate_transform import Point2D
from core.measurement.geometry import euclidean_distance, point_to_segment_distance


class AnnotationHitKind(str, Enum):
    """Distinguishes whether the user clicked the annotation label or its graphics."""

    TEXT_LABEL = "text_label"
    GRAPHICS = "graphics"


@dataclass(frozen=True)
class AnnotationHitResult:
    """Result of a successful annotation hit-test."""

    annotation_id: str
    definition_id: str
    hit_kind: AnnotationHitKind
    distance_px: float


@dataclass(frozen=True)
class AnnotationHitTarget:
    """Lightweight read-only hit-test input for one annotation."""

    generated: GeneratedAnnotationGeometry
    definition_visible: bool = True
    annotation_visible: bool = True
    label_text: str = ""


class AnnotationHitTester:
    """Stateless hit-tester prioritizing visible labels over dimension graphics."""

    DEFAULT_TOLERANCE_PX: float = 8.0

    @classmethod
    def hit_test(
        cls,
        img_pt: Point2D,
        targets: Sequence[AnnotationHitTarget],
        *,
        zoom: float,
        tolerance_px: float = DEFAULT_TOLERANCE_PX,
    ) -> AnnotationHitResult | None:
        """Hit-test visible annotations in reverse draw order, prioritizing text labels."""
        safe_zoom = max(float(zoom), 1e-6)
        tol_vp = max(1.0, float(tolerance_px))
        tol_img = tol_vp / safe_zoom

        # Pass 1: Label hit-test (highest priority)
        for target in reversed(targets):
            if not target.annotation_visible or not target.definition_visible:
                continue
            gen = target.generated
            if gen.text_anchor is None:
                continue
            if gen.status == AnnotationGeometryStatus.INVALID_REFERENCE:
                continue

            half_w = max(44.0, len(target.label_text) * 3.8 + 10.0)
            half_h = 13.0
            dx_vp = abs(img_pt.x - gen.text_anchor.x) * safe_zoom
            dy_vp = abs(img_pt.y - gen.text_anchor.y) * safe_zoom
            if dx_vp <= (half_w + tol_vp * 0.5) and dy_vp <= (half_h + tol_vp * 0.5):
                dist_vp = math.hypot(dx_vp, dy_vp)
                return AnnotationHitResult(
                    annotation_id=gen.annotation_id,
                    definition_id=gen.definition_id,
                    hit_kind=AnnotationHitKind.TEXT_LABEL,
                    distance_px=dist_vp,
                )

        # Pass 2: Dimension graphics hit-test (segments, arcs, markers)
        for target in reversed(targets):
            if not target.annotation_visible or not target.definition_visible:
                continue
            gen = target.generated
            if gen.status in (
                AnnotationGeometryStatus.INVALID_REFERENCE,
                AnnotationGeometryStatus.UNSUPPORTED,
            ):
                continue

            min_dist_img = cls._min_graphics_distance(img_pt, gen)
            if min_dist_img is not None and min_dist_img <= tol_img:
                return AnnotationHitResult(
                    annotation_id=gen.annotation_id,
                    definition_id=gen.definition_id,
                    hit_kind=AnnotationHitKind.GRAPHICS,
                    distance_px=min_dist_img * safe_zoom,
                )

        return None

    @classmethod
    def _min_graphics_distance(
        cls, img_pt: Point2D, gen: GeneratedAnnotationGeometry
    ) -> float | None:
        best: float | None = None

        for seg in gen.segments:
            d = point_to_segment_distance(
                img_pt,
                Point2D(seg.start.x, seg.start.y),
                Point2D(seg.end.x, seg.end.y),
            )
            if best is None or d < best:
                best = d

        for arc in gen.arcs:
            d_arc = cls._distance_to_arc(img_pt, arc)
            if d_arc is not None and (best is None or d_arc < best):
                best = d_arc

        for marker in gen.markers:
            d_m = euclidean_distance(img_pt, Point2D(marker.position.x, marker.position.y))
            if best is None or d_m < best:
                best = d_m

        return best

    @staticmethod
    def _distance_to_arc(img_pt: Point2D, arc: AnnotationArc) -> float | None:
        if arc.radius <= 1e-9:
            return None
        dx = img_pt.x - arc.center.x
        dy = img_pt.y - arc.center.y
        ang = math.degrees(math.atan2(dy, dx)) % 360.0
        start = arc.start_angle_deg % 360.0
        end = arc.end_angle_deg % 360.0
        span = (end - start) % 360.0
        rel = (ang - start) % 360.0
        if rel <= span + 1e-6:
            return abs(math.hypot(dx, dy) - arc.radius)
        # Distance to arc endpoints
        p_s = Point2D(
            arc.center.x + arc.radius * math.cos(math.radians(start)),
            arc.center.y + arc.radius * math.sin(math.radians(start)),
        )
        p_e = Point2D(
            arc.center.x + arc.radius * math.cos(math.radians(end)),
            arc.center.y + arc.radius * math.sin(math.radians(end)),
        )
        return min(euclidean_distance(img_pt, p_s), euclidean_distance(img_pt, p_e))
