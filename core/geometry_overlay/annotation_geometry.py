"""Immutable generated annotation geometry primitives (Qt-independent).

All coordinates are strictly in source-image pixel space (+X right, +Y down).
This module contains no Qt, QPainter, database, or calibration dependencies.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from core.geometry_overlay.geometry_models import GeometryDimensionType


class AnnotationSegmentRole(str, Enum):
    """Semantic role of a generated linear segment in a dimension annotation."""

    DIMENSION_LINE = "dimension_line"
    EXTENSION_LINE = "extension_line"
    LEADER_LINE = "leader_line"
    REFERENCE_LINE = "reference_line"
    AUXILIARY_LINE = "auxiliary_line"


class AnnotationArcRole(str, Enum):
    """Semantic role of a generated circular arc in a dimension annotation."""

    ANGLE_ARC = "angle_arc"
    ORIENTATION_ARC = "orientation_arc"


class AnnotationMarkerType(str, Enum):
    """Semantic role of a point/symbol marker in a dimension annotation."""

    ARROW = "arrow"
    ENDPOINT = "endpoint"
    CENTER = "center"
    INTERSECTION = "intersection"
    PROJECTION = "projection"
    ORIGIN = "origin"


class AnnotationGeometryStatus(str, Enum):
    """Explicit generation validity status for annotation geometry."""

    VALID = "valid"
    INVALID_REFERENCE = "invalid_reference"
    DEGENERATE = "degenerate"
    NON_PARALLEL = "non_parallel"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class AnnotationPoint:
    """Immutable 2D point in source-image coordinates."""

    x: float
    y: float

    def __post_init__(self) -> None:
        x_val = float(self.x)
        y_val = float(self.y)
        if not (math.isfinite(x_val) and math.isfinite(y_val)):
            raise ValueError("AnnotationPoint coordinates must be finite.")
        object.__setattr__(self, "x", x_val)
        object.__setattr__(self, "y", y_val)


@dataclass(frozen=True)
class AnnotationSegment:
    """Immutable directed line segment in source-image coordinates."""

    start: AnnotationPoint
    end: AnnotationPoint
    role: AnnotationSegmentRole


@dataclass(frozen=True)
class AnnotationArc:
    """Immutable circular arc in source-image coordinates (+X right, +Y down)."""

    center: AnnotationPoint
    radius: float
    start_angle_deg: float
    end_angle_deg: float
    clockwise: bool
    role: AnnotationArcRole


@dataclass(frozen=True)
class AnnotationMarker:
    """Immutable marker primitive (endpoint, center, arrow, projection, etc.)."""

    position: AnnotationPoint
    marker_type: AnnotationMarkerType
    angle_deg: float | None = None


@dataclass(frozen=True)
class GeneratedAnnotationGeometry:
    """Complete deterministic annotation geometry ready for a stateless renderer."""

    annotation_id: str
    definition_id: str
    dimension_type: GeometryDimensionType
    segments: tuple[AnnotationSegment, ...] = ()
    arcs: tuple[AnnotationArc, ...] = ()
    markers: tuple[AnnotationMarker, ...] = ()
    text_anchor: AnnotationPoint | None = None
    status: AnnotationGeometryStatus = AnnotationGeometryStatus.VALID
    metadata: dict[str, Any] = field(default_factory=dict)
