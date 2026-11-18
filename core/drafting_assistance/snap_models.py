"""Typed, immutable data models for the Object Snap (OSNAP) Engine (Phase 6.1)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from core.geometry_overlay.geometry_models import GeometryType
from core.measurement.coordinate_transform import Point2D


class SnapMode(str, Enum):
    """Supported CAD-style Object Snap modes."""

    INTERSECTION = "intersection"
    ENDPOINT = "endpoint"
    CENTER = "center"
    QUADRANT = "quadrant"
    MIDPOINT = "midpoint"
    PERPENDICULAR = "perpendicular"
    TANGENT = "tangent"
    NEAREST = "nearest"


def _validate_finite_point(pt: Point2D, field_name: str) -> Point2D:
    x = float(pt.x)
    y = float(pt.y)
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError(f"{field_name} coordinates must be finite.")
    return Point2D(x, y)


@dataclass(frozen=True)
class SnapCandidate:
    """A single geometric snap candidate evaluated in source-image coordinates."""

    position: Point2D
    snap_mode: SnapMode
    geometry_id: str
    distance_px: float
    source_geometry_type: GeometryType
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        pos = _validate_finite_point(self.position, "position")
        dist = float(self.distance_px)
        if not math.isfinite(dist) or dist < 0.0:
            raise ValueError("distance_px must be finite and non-negative.")
        if not self.geometry_id:
            raise ValueError("geometry_id must be non-empty.")
        object.__setattr__(self, "position", pos)
        object.__setattr__(self, "distance_px", dist)
        object.__setattr__(self, "metadata", dict(self.metadata))


@dataclass(frozen=True)
class SnapResult:
    """Resolved snap outcome returned to callers and UI feedback renderers."""

    original_position: Point2D
    resolved_position: Point2D
    snap_mode: SnapMode | None
    geometry_id: str | None
    distance_viewport_px: float
    snapped: bool
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        orig = _validate_finite_point(self.original_position, "original_position")
        res = _validate_finite_point(self.resolved_position, "resolved_position")
        dist = float(self.distance_viewport_px)
        if not math.isfinite(dist) or dist < 0.0:
            raise ValueError("distance_viewport_px must be finite and non-negative.")
        if self.snapped and (self.snap_mode is None or not self.geometry_id):
            raise ValueError("Snapped result must include snap_mode and geometry_id.")
        object.__setattr__(self, "original_position", orig)
        object.__setattr__(self, "resolved_position", res)
        object.__setattr__(self, "distance_viewport_px", dist)
        object.__setattr__(self, "metadata", dict(self.metadata))

    @classmethod
    def none(cls, original_position: Point2D) -> SnapResult:
        """Return an unsnapped result preserving the original cursor position."""
        return cls(
            original_position=original_position,
            resolved_position=original_position,
            snap_mode=None,
            geometry_id=None,
            distance_viewport_px=0.0,
            snapped=False,
            metadata={},
        )
