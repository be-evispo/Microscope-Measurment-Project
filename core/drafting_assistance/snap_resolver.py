"""Deterministic priority resolver for Object Snap candidates (Phase 6.1)."""

from __future__ import annotations

from typing import Sequence

from core.drafting_assistance.snap_models import SnapCandidate, SnapResult
from core.drafting_assistance.snap_settings import SnapSettings
from core.measurement.coordinate_transform import CoordinateTransform, Point2D


class SnapResolver:
    """Resolves the best OSNAP candidate within logical viewport-pixel tolerance."""

    @staticmethod
    def resolve(
        original_position: Point2D,
        candidates: Sequence[SnapCandidate],
        transform: CoordinateTransform,
        settings: SnapSettings,
    ) -> SnapResult:
        """Select the highest-priority candidate within viewport tolerance."""
        if not settings.enabled or not candidates:
            return SnapResult.none(original_position)

        eligible: list[tuple[int, float, str, float, float, SnapCandidate]] = []
        for cand in candidates:
            if not settings.is_mode_enabled(cand.snap_mode):
                continue
            dist_vp = float(transform.image_distance_to_viewport(cand.distance_px))
            if dist_vp > settings.tolerance_px:
                continue
            eligible.append(
                (
                    settings.priority_rank(cand.snap_mode),
                    round(dist_vp, 9),
                    cand.geometry_id,
                    round(cand.position.x, 9),
                    round(cand.position.y, 9),
                    cand,
                )
            )

        if not eligible:
            return SnapResult.none(original_position)

        eligible.sort(key=lambda item: item[:5])
        _, dist_vp, _, _, _, winner = eligible[0]
        return SnapResult(
            original_position=original_position,
            resolved_position=winner.position,
            snap_mode=winner.snap_mode,
            geometry_id=winner.geometry_id,
            distance_viewport_px=float(transform.image_distance_to_viewport(winner.distance_px)),
            snapped=True,
            metadata=dict(winner.metadata),
        )
