"""Lightweight OSNAP + OST + Ortho resolution pipeline (Phase 6.2 & 6.3)."""

from __future__ import annotations

from typing import Any, Callable, Collection, Sequence

from core.drafting_assistance.ortho_engine import OrthoEngine
from core.drafting_assistance.ortho_models import (
    DraftingPointResolution,
    OrthoAxis,
    OrthoResult,
    WinningConstraint,
)
from core.drafting_assistance.ortho_settings import OrthoSettings
from core.drafting_assistance.snap_engine import ObjectSnapEngine
from core.drafting_assistance.snap_models import SnapResult
from core.drafting_assistance.snap_settings import SnapSettings
from core.drafting_assistance.tracking_engine import TrackingEngine
from core.drafting_assistance.tracking_models import (
    TrackingAxis,
    TrackingReference,
    TrackingResult,
)
from core.drafting_assistance.tracking_settings import TrackingSettings
from core.geometry_overlay.geometry_models import GeometryObject
from core.measurement.coordinate_transform import CoordinateTransform, Point2D


class ConstraintPipeline:
    """Deterministic resolver coordinating OSNAP, OST, and Ortho without mutating geometry."""

    @staticmethod
    def resolve_point(
        cursor_img: Point2D,
        *,
        reference_point: Point2D | None,
        geometries: Sequence[GeometryObject],
        transform: CoordinateTransform,
        osnap_settings: SnapSettings,
        ortho_settings: OrthoSettings,
        tracking_references: Sequence[TrackingReference] = (),
        tracking_settings: TrackingSettings | None = None,
        allow_ortho: bool = True,
        forced_ortho_axis: OrthoAxis | None = None,
        excluded_geometry_ids: Collection[str] = (),
    ) -> DraftingPointResolution:
        """Resolve cursor position: OSNAP > OST intersection > OST axis > Ortho > raw."""
        snap_result = (
            ObjectSnapEngine.snap(
                geometries,
                cursor_img,
                transform,
                osnap_settings,
                reference_point=reference_point,
                excluded_geometry_ids=excluded_geometry_ids,
            )
            if osnap_settings.enabled
            else SnapResult.none(cursor_img)
        )

        trk_enabled = bool(tracking_settings is not None and tracking_settings.enabled)

        # 1. Explicit OSNAP always wins
        if snap_result.snapped:
            ortho_result = OrthoResult.inactive(
                cursor_img,
                reference_point=reference_point,
                suspended_by_osnap=bool(
                    allow_ortho and ortho_settings.enabled and reference_point is not None
                ),
                reason="suspended_by_osnap",
            )
            tracking_result = (
                TrackingResult.inactive(
                    cursor_img,
                    suspended_by_osnap=bool(tracking_references),
                    reason="suspended_by_osnap",
                )
                if trk_enabled
                else None
            )
            return DraftingPointResolution(
                original_position=cursor_img,
                resolved_position=snap_result.resolved_position,
                snap_result=snap_result,
                ortho_result=ortho_result,
                tracking_result=tracking_result,
            )

        # 2 & 3. Object Snap Tracking (intersection > single-axis guide)
        tracking_result: TrackingResult | None = None
        if tracking_settings is not None and tracking_settings.enabled and tracking_references:
            tracking_result = TrackingEngine.resolve(
                cursor_img, tracking_references, transform, tracking_settings
            )
            if tracking_result.active:
                ortho_result = OrthoResult.inactive(
                    cursor_img,
                    reference_point=reference_point,
                    reason="superseded_by_ost",
                )
                return DraftingPointResolution(
                    original_position=cursor_img,
                    resolved_position=tracking_result.resolved_position,
                    snap_result=snap_result,
                    ortho_result=ortho_result,
                    tracking_result=tracking_result,
                )

        # 4. Tool-forced axis constraint or Ortho directional constraint
        if allow_ortho and forced_ortho_axis is not None and reference_point is not None:
            if forced_ortho_axis == OrthoAxis.HORIZONTAL:
                constrained = Point2D(cursor_img.x, reference_point.y)
            else:
                constrained = Point2D(reference_point.x, cursor_img.y)
            ortho_result = OrthoResult(
                original_position=cursor_img,
                constrained_position=constrained,
                reference_point=reference_point,
                axis=forced_ortho_axis,
                active=True,
                metadata={"forced_by_tool": True},
            )
            return DraftingPointResolution(
                original_position=cursor_img,
                resolved_position=ortho_result.constrained_position,
                snap_result=snap_result,
                ortho_result=ortho_result,
                tracking_result=tracking_result,
            )

        if allow_ortho and ortho_settings.enabled and reference_point is not None:
            ortho_result = OrthoEngine.constrain(reference_point, cursor_img, ortho_settings)
            return DraftingPointResolution(
                original_position=cursor_img,
                resolved_position=ortho_result.constrained_position,
                snap_result=snap_result,
                ortho_result=ortho_result,
                tracking_result=tracking_result,
            )

        # 5. Raw cursor position
        ortho_result = OrthoResult.inactive(
            cursor_img,
            reference_point=reference_point,
            reason="not_applicable" if not allow_ortho else "disabled_or_no_ref",
        )
        return DraftingPointResolution(
            original_position=cursor_img,
            resolved_position=cursor_img,
            snap_result=snap_result,
            ortho_result=ortho_result,
            tracking_result=tracking_result,
        )

    @staticmethod
    def apply_edge_snap_respecting_constraint(
        point: Point2D,
        resolution: DraftingPointResolution | None,
        edge_snap_fn: Callable[[Point2D], tuple[Point2D, dict[str, Any]]],
        *,
        edge_snap_enabled: bool,
    ) -> tuple[Point2D, dict[str, Any]]:
        """Refine `point` with raster Edge Snap without violating active drafting constraints."""
        if not edge_snap_enabled:
            return point, {"snapped": False}

        if resolution is None or resolution.winning_constraint == WinningConstraint.RAW:
            return edge_snap_fn(point)

        winner = resolution.winning_constraint
        if winner in (WinningConstraint.OSNAP, WinningConstraint.OST_INTERSECTION):
            return point, {
                "snapped": False,
                "constraint_preserved": winner.value,
            }

        refined_pt, prov = edge_snap_fn(point)
        if not prov.get("snapped", False):
            return point, prov

        if winner == WinningConstraint.OST_GUIDE and resolution.tracking_result is not None:
            if resolution.tracking_result.axis == TrackingAxis.HORIZONTAL:
                clamped = Point2D(refined_pt.x, point.y)
            else:
                clamped = Point2D(point.x, refined_pt.y)
            prov = dict(prov)
            prov["constraint_preserved"] = winner.value
            return clamped, prov

        if winner == WinningConstraint.ORTHO:
            if resolution.ortho_result.axis == OrthoAxis.HORIZONTAL:
                clamped = Point2D(refined_pt.x, point.y)
            else:
                clamped = Point2D(point.x, refined_pt.y)
            prov = dict(prov)
            prov["constraint_preserved"] = winner.value
            return clamped, prov

        return refined_pt, prov
