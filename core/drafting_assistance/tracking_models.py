"""Typed, immutable data models for Object Snap Tracking (Phase 6.3)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from core.drafting_assistance.snap_models import SnapMode
from core.measurement.coordinate_transform import Point2D


class TrackingAxis(str, Enum):
    """Alignment axis or intersection resolved by Object Snap Tracking."""

    HORIZONTAL = "horizontal"
    VERTICAL = "vertical"
    INTERSECTION = "intersection"


def _validate_point(pt: Point2D, field_name: str) -> Point2D:
    x = float(pt.x)
    y = float(pt.y)
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError(f"{field_name} coordinates must be finite.")
    return Point2D(x, y)


@dataclass(frozen=True)
class TrackingReference:
    """An acquired geometric reference point in source-image coordinates."""

    reference_id: str
    geometry_id: str
    image_id: str
    snap_mode: SnapMode
    position: Point2D
    acquired_at_ms: float = 0.0

    def __post_init__(self) -> None:
        if not self.reference_id:
            raise ValueError("reference_id must be non-empty.")
        if not self.geometry_id:
            raise ValueError("geometry_id must be non-empty.")
        pos = _validate_point(self.position, "position")
        ts = float(self.acquired_at_ms)
        if not math.isfinite(ts) or ts < 0.0:
            raise ValueError("acquired_at_ms must be finite and >= 0.")
        object.__setattr__(self, "position", pos)
        object.__setattr__(self, "acquired_at_ms", ts)


@dataclass(frozen=True)
class TrackingGuide:
    """Temporary horizontal or vertical alignment guide anchored at a reference."""

    reference_id: str
    axis: TrackingAxis
    anchor: Point2D

    def __post_init__(self) -> None:
        if self.axis not in (TrackingAxis.HORIZONTAL, TrackingAxis.VERTICAL):
            raise ValueError("TrackingGuide axis must be HORIZONTAL or VERTICAL.")
        object.__setattr__(self, "anchor", _validate_point(self.anchor, "anchor"))


@dataclass(frozen=True)
class TrackingResult:
    """Resolved Object Snap Tracking outcome for a cursor position."""

    original_position: Point2D
    resolved_position: Point2D
    active: bool
    axis: TrackingAxis | None = None
    guides: tuple[TrackingGuide, ...] = ()
    reference_ids: tuple[str, ...] = ()
    suspended_by_osnap: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "original_position", _validate_point(self.original_position, "original_position")
        )
        object.__setattr__(
            self, "resolved_position", _validate_point(self.resolved_position, "resolved_position")
        )
        object.__setattr__(self, "metadata", dict(self.metadata))

    @classmethod
    def inactive(
        cls,
        cursor_img: Point2D,
        *,
        suspended_by_osnap: bool = False,
        reason: str = "",
    ) -> TrackingResult:
        """Return an inactive TrackingResult preserving the original cursor position."""
        meta = {"reason": reason} if reason else {}
        return cls(
            original_position=cursor_img,
            resolved_position=cursor_img,
            active=False,
            axis=None,
            guides=(),
            reference_ids=(),
            suspended_by_osnap=suspended_by_osnap,
            metadata=meta,
        )
