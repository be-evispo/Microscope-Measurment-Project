"""Typed, immutable data models for Ortho Tracking and constraint resolution (Phase 6.2)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from core.drafting_assistance.snap_models import SnapMode, SnapResult
from core.drafting_assistance.tracking_models import TrackingAxis, TrackingResult
from core.measurement.coordinate_transform import Point2D


class OrthoAxis(str, Enum):
    """Orthogonal constraint axis in source-image coordinates (+X right, +Y down)."""

    HORIZONTAL = "horizontal"
    VERTICAL = "vertical"


class WinningConstraint(str, Enum):
    """Authoritative constraint mechanism that resolved a drafting point."""

    OSNAP = "osnap"
    OST_INTERSECTION = "ost_intersection"
    OST_GUIDE = "ost_guide"
    ORTHO = "ortho"
    RAW = "raw"


def _validate_point(pt: Point2D, field_name: str) -> Point2D:
    x = float(pt.x)
    y = float(pt.y)
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError(f"{field_name} coordinates must be finite.")
    return Point2D(x, y)


@dataclass(frozen=True)
class OrthoResult:
    """Outcome of applying Ortho directional constraint in source-image space."""

    original_position: Point2D
    constrained_position: Point2D
    reference_point: Point2D | None
    axis: OrthoAxis | None
    active: bool
    suspended_by_osnap: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        orig = _validate_point(self.original_position, "original_position")
        cons = _validate_point(self.constrained_position, "constrained_position")
        ref = (
            _validate_point(self.reference_point, "reference_point")
            if self.reference_point is not None
            else None
        )
        object.__setattr__(self, "original_position", orig)
        object.__setattr__(self, "constrained_position", cons)
        object.__setattr__(self, "reference_point", ref)
        object.__setattr__(self, "metadata", dict(self.metadata))

    @classmethod
    def inactive(
        cls,
        cursor_img: Point2D,
        *,
        reference_point: Point2D | None = None,
        suspended_by_osnap: bool = False,
        reason: str = "",
    ) -> OrthoResult:
        """Return an unconstrained OrthoResult preserving the original cursor position."""
        meta = {"reason": reason} if reason else {}
        return cls(
            original_position=cursor_img,
            constrained_position=cursor_img,
            reference_point=reference_point,
            axis=None,
            active=False,
            suspended_by_osnap=suspended_by_osnap,
            metadata=meta,
        )


@dataclass(frozen=True)
class DraftingPointResolution:
    """Combined OSNAP + OST + Ortho resolution result for interactive drafting."""

    original_position: Point2D
    resolved_position: Point2D
    snap_result: SnapResult
    ortho_result: OrthoResult
    tracking_result: TrackingResult | None = None

    @property
    def snapped(self) -> bool:
        return self.snap_result.snapped

    @property
    def tracked(self) -> bool:
        return bool(self.tracking_result is not None and self.tracking_result.active)

    @property
    def ortho_applied(self) -> bool:
        return self.ortho_result.active

    @property
    def winning_constraint(self) -> WinningConstraint:
        if self.snapped:
            return WinningConstraint.OSNAP
        if self.tracked and self.tracking_result is not None:
            if self.tracking_result.axis == TrackingAxis.INTERSECTION:
                return WinningConstraint.OST_INTERSECTION
            return WinningConstraint.OST_GUIDE
        if self.ortho_applied:
            return WinningConstraint.ORTHO
        return WinningConstraint.RAW

    @property
    def is_constrained(self) -> bool:
        return self.winning_constraint != WinningConstraint.RAW


@dataclass(frozen=True)
class DraftingCommitAuditRecord:
    """Qt-independent commit-only audit record for precision interaction validation."""

    raw_cursor_img: Point2D
    resolved_img: Point2D
    winning_constraint: WinningConstraint
    snap_mode: SnapMode | None
    tracking_reference_ids: tuple[str, ...]
    active_geometry_tool: str
    viewport_zoom: float
    osnap_enabled: bool
    ost_enabled: bool
    ortho_enabled: bool
    edge_snap_enabled: bool
    timestamp_utc: str
    committed_geometry_id: str | None = None
    start_raw_cursor_img: Point2D | None = None
    start_resolved_img: Point2D | None = None
    start_winning_constraint: WinningConstraint | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "raw_cursor_img", _validate_point(self.raw_cursor_img, "raw_cursor_img")
        )
        object.__setattr__(
            self, "resolved_img", _validate_point(self.resolved_img, "resolved_img")
        )
        if self.start_raw_cursor_img is not None:
            object.__setattr__(
                self,
                "start_raw_cursor_img",
                _validate_point(self.start_raw_cursor_img, "start_raw_cursor_img"),
            )
        if self.start_resolved_img is not None:
            object.__setattr__(
                self,
                "start_resolved_img",
                _validate_point(self.start_resolved_img, "start_resolved_img"),
            )
        object.__setattr__(self, "tracking_reference_ids", tuple(self.tracking_reference_ids))
