"""Pure, Qt-free Object Snap Tracking manager and resolution engine (Phase 6.3)."""

from __future__ import annotations

import math
import time
import uuid
from typing import Sequence

from core.drafting_assistance.snap_engine import ObjectSnapEngine
from core.drafting_assistance.snap_models import SnapMode, SnapResult
from core.drafting_assistance.snap_settings import SnapSettings
from core.drafting_assistance.tracking_models import (
    TrackingAxis,
    TrackingGuide,
    TrackingReference,
    TrackingResult,
)
from core.drafting_assistance.tracking_settings import (
    ELIGIBLE_TRACKING_MODES,
    TrackingSettings,
)
from core.geometry_overlay.geometry_models import GeometryObject
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from core.measurement.geometry import euclidean_distance

_DUP_EPS = 1e-6


def _now_ms() -> float:
    return time.monotonic() * 1000.0


def _acquisition_snap_settings(tolerance_px: float) -> SnapSettings:
    return SnapSettings(
        enabled=True,
        enabled_modes={m: (m in ELIGIBLE_TRACKING_MODES) for m in SnapMode},
        tolerance_px=tolerance_px,
        exclude_locked=False,
    )


class TrackingManager:
    """Manages temporary acquired OST references (FIFO capped, never persisted)."""

    def __init__(self) -> None:
        self._references: list[TrackingReference] = []
        self._hover_pending: tuple[str, SnapMode, Point2D, float] | None = None

    @property
    def references(self) -> tuple[TrackingReference, ...]:
        return tuple(self._references)

    def clear(self) -> None:
        """Clear all acquired references and pending hover dwell state."""
        self._references.clear()
        self._hover_pending = None

    def release_reference(self, reference_id: str) -> bool:
        """Explicitly release an acquired reference by ID."""
        before = len(self._references)
        self._references = [r for r in self._references if r.reference_id != reference_id]
        return len(self._references) < before

    def _find_eligible_snap(
        self,
        geometries: Sequence[GeometryObject],
        cursor_img: Point2D,
        transform: CoordinateTransform,
        settings: TrackingSettings,
    ) -> SnapResult:
        snap_cfg = _acquisition_snap_settings(settings.acquisition_tolerance_px)
        return ObjectSnapEngine.snap(geometries, cursor_img, transform, snap_cfg)

    def _add_reference(
        self,
        snap_res: SnapResult,
        *,
        image_id: str,
        now_ms: float,
        max_references: int,
    ) -> TrackingReference | None:
        if (
            not snap_res.snapped
            or snap_res.snap_mode is None
            or snap_res.snap_mode not in ELIGIBLE_TRACKING_MODES
            or not snap_res.geometry_id
        ):
            return None

        # Prevent duplicate references for the same geometry and position
        for existing in self._references:
            if (
                existing.geometry_id == snap_res.geometry_id
                and euclidean_distance(existing.position, snap_res.resolved_position) <= _DUP_EPS
            ):
                return None

        while len(self._references) >= max_references:
            self._references.pop(0)  # FIFO eviction

        ref = TrackingReference(
            reference_id=f"TREF-{uuid.uuid4().hex[:8].upper()}",
            geometry_id=snap_res.geometry_id,
            image_id=image_id,
            snap_mode=snap_res.snap_mode,
            position=snap_res.resolved_position,
            acquired_at_ms=now_ms,
        )
        self._references.append(ref)
        return ref

    def acquire_now(
        self,
        geometries: Sequence[GeometryObject],
        cursor_img: Point2D,
        transform: CoordinateTransform,
        settings: TrackingSettings,
        *,
        image_id: str = "",
        now_ms: float | None = None,
    ) -> TrackingReference | None:
        """Deterministically acquire an eligible reference at `cursor_img` without dwell wait."""
        if not settings.enabled:
            return None
        ts = _now_ms() if now_ms is None else float(now_ms)
        snap_res = self._find_eligible_snap(geometries, cursor_img, transform, settings)
        return self._add_reference(
            snap_res,
            image_id=image_id,
            now_ms=ts,
            max_references=settings.max_references,
        )

    def update_hover(
        self,
        geometries: Sequence[GeometryObject],
        cursor_img: Point2D,
        transform: CoordinateTransform,
        settings: TrackingSettings,
        *,
        image_id: str = "",
        now_ms: float | None = None,
    ) -> TrackingReference | None:
        """Track hover dwell over eligible snap targets and acquire once dwell_ms elapses."""
        if not settings.enabled:
            self._hover_pending = None
            return None

        ts = _now_ms() if now_ms is None else float(now_ms)
        snap_res = self._find_eligible_snap(geometries, cursor_img, transform, settings)
        if not snap_res.snapped or snap_res.snap_mode is None or not snap_res.geometry_id:
            self._hover_pending = None
            return None

        # Already acquired -> retain without toggling off
        for existing in self._references:
            if (
                existing.geometry_id == snap_res.geometry_id
                and euclidean_distance(existing.position, snap_res.resolved_position) <= _DUP_EPS
            ):
                self._hover_pending = None
                return None

        if settings.dwell_ms <= 0:
            self._hover_pending = None
            return self._add_reference(
                snap_res,
                image_id=image_id,
                now_ms=ts,
                max_references=settings.max_references,
            )

        if self._hover_pending is not None:
            p_gid, p_mode, p_pos, p_start = self._hover_pending
            if (
                p_gid == snap_res.geometry_id
                and p_mode == snap_res.snap_mode
                and euclidean_distance(p_pos, snap_res.resolved_position) <= _DUP_EPS
            ):
                if ts - p_start >= float(settings.dwell_ms):
                    self._hover_pending = None
                    return self._add_reference(
                        snap_res,
                        image_id=image_id,
                        now_ms=ts,
                        max_references=settings.max_references,
                    )
                return None

        self._hover_pending = (
            snap_res.geometry_id,
            snap_res.snap_mode,
            snap_res.resolved_position,
            ts,
        )
        return None

    def invalidate_stale(
        self,
        geometries: Sequence[GeometryObject],
        *,
        active_image_id: str | None = None,
    ) -> None:
        """Remove references whose geometry was deleted, hidden, edited, or belongs to another image."""
        if not self._references:
            return
        visible_by_id = {g.geometry_id: g for g in geometries if g.visible}
        kept: list[TrackingReference] = []
        snap_cfg = _acquisition_snap_settings(1e6)
        for ref in self._references:
            if active_image_id is not None and ref.image_id != active_image_id:
                continue
            geom = visible_by_id.get(ref.geometry_id)
            if geom is None:
                continue
            # Verify the referenced snap position still exists on the geometry
            # (for INTERSECTION, verify at least against all visible geometries)
            check_geoms = geometries if ref.snap_mode == SnapMode.INTERSECTION else (geom,)
            cands = ObjectSnapEngine.generate_candidates(check_geoms, ref.position, snap_cfg)
            still_valid = any(
                c.snap_mode == ref.snap_mode and euclidean_distance(c.position, ref.position) <= _DUP_EPS
                for c in cands
            )
            if still_valid:
                kept.append(ref)
        self._references = kept


class TrackingEngine:
    """Stateless resolver computing OST horizontal/vertical guides and intersections."""

    @staticmethod
    def resolve(
        cursor_img: Point2D,
        references: Sequence[TrackingReference],
        transform: CoordinateTransform,
        settings: TrackingSettings,
    ) -> TrackingResult:
        """Resolve `cursor_img` against acquired `references` in logical viewport tolerance."""
        if not settings.enabled or not references:
            return TrackingResult.inactive(cursor_img, reason="disabled_or_no_refs")

        tol_vp = settings.tracking_tolerance_px

        # 1. Two-reference intersections (priority over single-axis guides)
        if len(references) >= 2:
            inter_candidates: list[
                tuple[float, float, float, str, str, Point2D, TrackingGuide, TrackingGuide]
            ] = []
            for i in range(len(references)):
                ra = references[i]
                for j in range(i + 1, len(references)):
                    rb = references[j]
                    for pt, ga, gb in (
                        (
                            Point2D(ra.position.x, rb.position.y),
                            TrackingGuide(ra.reference_id, TrackingAxis.VERTICAL, ra.position),
                            TrackingGuide(rb.reference_id, TrackingAxis.HORIZONTAL, rb.position),
                        ),
                        (
                            Point2D(rb.position.x, ra.position.y),
                            TrackingGuide(ra.reference_id, TrackingAxis.HORIZONTAL, ra.position),
                            TrackingGuide(rb.reference_id, TrackingAxis.VERTICAL, rb.position),
                        ),
                    ):
                        if math.hypot(ra.position.x - rb.position.x, ra.position.y - rb.position.y) <= _DUP_EPS:
                            continue
                        d_vp = float(
                            transform.image_distance_to_viewport(euclidean_distance(cursor_img, pt))
                        )
                        if d_vp <= tol_vp:
                            inter_candidates.append(
                                (
                                    round(d_vp, 9),
                                    round(pt.x, 9),
                                    round(pt.y, 9),
                                    ra.reference_id,
                                    rb.reference_id,
                                    pt,
                                    ga,
                                    gb,
                                )
                            )
            if inter_candidates:
                inter_candidates.sort(key=lambda item: item[:5])
                _, _, _, id_a, id_b, pt, ga, gb = inter_candidates[0]
                return TrackingResult(
                    original_position=cursor_img,
                    resolved_position=pt,
                    active=True,
                    axis=TrackingAxis.INTERSECTION,
                    guides=(ga, gb),
                    reference_ids=(id_a, id_b),
                    suspended_by_osnap=False,
                )

        # 2. Single-axis guides
        axis_candidates: list[tuple[float, str, str, Point2D, TrackingGuide]] = []
        for ref in references:
            dy_img = abs(cursor_img.y - ref.position.y)
            dy_vp = float(transform.image_distance_to_viewport(dy_img))
            if dy_vp <= tol_vp:
                pt_h = Point2D(cursor_img.x, ref.position.y)
                guide_h = TrackingGuide(ref.reference_id, TrackingAxis.HORIZONTAL, ref.position)
                axis_candidates.append(
                    (round(dy_vp, 9), ref.reference_id, TrackingAxis.HORIZONTAL.value, pt_h, guide_h)
                )

            dx_img = abs(cursor_img.x - ref.position.x)
            dx_vp = float(transform.image_distance_to_viewport(dx_img))
            if dx_vp <= tol_vp:
                pt_v = Point2D(ref.position.x, cursor_img.y)
                guide_v = TrackingGuide(ref.reference_id, TrackingAxis.VERTICAL, ref.position)
                axis_candidates.append(
                    (round(dx_vp, 9), ref.reference_id, TrackingAxis.VERTICAL.value, pt_v, guide_v)
                )

        if axis_candidates:
            axis_candidates.sort(key=lambda item: item[:3])
            _, ref_id, axis_val, pt, guide = axis_candidates[0]
            return TrackingResult(
                original_position=cursor_img,
                resolved_position=pt,
                active=True,
                axis=TrackingAxis(axis_val),
                guides=(guide,),
                reference_ids=(ref_id,),
                suspended_by_osnap=False,
            )

        return TrackingResult.inactive(cursor_img, reason="out_of_tolerance")
