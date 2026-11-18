"""Geometry overlay data models and derived dimension result models.

All geometry coordinates are stored strictly in source-image pixel space
using ``Point2D`` from ``core.measurement.coordinate_transform``.
This module has zero dependencies on PySide6, Qt, or database layers.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from core.measurement.coordinate_transform import Point2D


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _new_geometry_id(prefix: str = "GEO") -> str:
    return f"{prefix}-{uuid4().hex[:8].upper()}"


def _new_dimension_id() -> str:
    return f"GDIM-{uuid4().hex[:8].upper()}"


class GeometryType(str, Enum):
    """Supported non-destructive geometry overlay primitive types."""

    POINT = "point"
    LINE = "line"
    CIRCLE = "circle"
    RECTANGLE = "rectangle"


class GeometryDimensionType(str, Enum):
    """Supported derived dimension calculations over geometry overlays."""

    POINT_TO_POINT_DISTANCE = "point_to_point_distance"
    LINE_LENGTH = "line_length"
    LINE_ORIENTATION = "line_orientation"
    CIRCLE_RADIUS = "circle_radius"
    CIRCLE_DIAMETER = "circle_diameter"
    CIRCLE_CENTER_DISTANCE = "circle_center_distance"
    CIRCLE_EDGE_CLEARANCE = "circle_edge_clearance"
    POINT_TO_LINE_DISTANCE = "point_to_line_distance"
    PARALLEL_LINE_SEPARATION = "parallel_line_separation"
    LINE_TO_LINE_ANGLE = "line_to_line_angle"
    RECTANGLE_WIDTH = "rectangle_width"
    RECTANGLE_HEIGHT = "rectangle_height"
    RECTANGLE_AREA = "rectangle_area"
    RECTANGLE_PERIMETER = "rectangle_perimeter"


class DimensionStatus(str, Enum):
    """Explicit validity/diagnostic status for a derived geometry dimension."""

    VALID = "valid"
    DEGENERATE = "degenerate"
    NON_PARALLEL = "non_parallel"
    ANISOTROPIC_AMBIGUOUS = "anisotropic_ambiguous"
    INVALID_INPUT = "invalid_input"
    INVALID_REFERENCE = "invalid_reference"


@dataclass
class GeometryObject:
    """Base model for all source-image geometry overlay objects."""

    geometry_id: str = field(default_factory=lambda: _new_geometry_id("GEO"))
    geometry_type: GeometryType = GeometryType.POINT
    label: str = ""
    color: str = "#38BDF8"
    visible: bool = True
    locked: bool = False
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)
    snap_provenance: dict[str, Any] = field(default_factory=dict)

    def touch(self) -> None:
        """Update the modification timestamp."""
        self.updated_at = _utc_now()


@dataclass
class PointGeometry(GeometryObject):
    """A 2D point in source-image coordinates."""

    position: Point2D = field(default_factory=lambda: Point2D(0.0, 0.0))

    def __post_init__(self) -> None:
        self.geometry_type = GeometryType.POINT
        if not (math.isfinite(self.position.x) and math.isfinite(self.position.y)):
            raise ValueError("PointGeometry position coordinates must be finite.")


@dataclass
class LineGeometry(GeometryObject):
    """A line segment defined by two endpoints in source-image coordinates."""

    start: Point2D = field(default_factory=lambda: Point2D(0.0, 0.0))
    end: Point2D = field(default_factory=lambda: Point2D(0.0, 0.0))

    def __post_init__(self) -> None:
        self.geometry_type = GeometryType.LINE
        for pt in (self.start, self.end):
            if not (math.isfinite(pt.x) and math.isfinite(pt.y)):
                raise ValueError("LineGeometry endpoint coordinates must be finite.")


@dataclass
class CircleGeometry(GeometryObject):
    """A circle defined by center and radius in source-image coordinates."""

    center: Point2D = field(default_factory=lambda: Point2D(0.0, 0.0))
    radius: float = 0.0

    def __post_init__(self) -> None:
        self.geometry_type = GeometryType.CIRCLE
        if not (math.isfinite(self.center.x) and math.isfinite(self.center.y)):
            raise ValueError("CircleGeometry center coordinates must be finite.")
        self.radius = float(self.radius)
        if not math.isfinite(self.radius) or self.radius < 0.0:
            raise ValueError("CircleGeometry radius must be finite and non-negative.")


@dataclass
class RectangleGeometry(GeometryObject):
    """An axis-aligned rectangle defined by top-left origin, width, and height in source-image space."""

    origin: Point2D = field(default_factory=lambda: Point2D(0.0, 0.0))
    width: float = 0.0
    height: float = 0.0

    def __post_init__(self) -> None:
        self.geometry_type = GeometryType.RECTANGLE
        if not (math.isfinite(self.origin.x) and math.isfinite(self.origin.y)):
            raise ValueError("RectangleGeometry origin coordinates must be finite.")
        self.width = float(self.width)
        self.height = float(self.height)
        if not (math.isfinite(self.width) and math.isfinite(self.height)):
            raise ValueError("RectangleGeometry width and height must be finite.")
        if self.width < 0.0 or self.height < 0.0:
            raise ValueError("RectangleGeometry width and height must be non-negative.")

    @property
    def bottom_right(self) -> Point2D:
        """Return bottom-right corner in source-image coordinates (+X right, +Y down)."""
        return Point2D(self.origin.x + self.width, self.origin.y + self.height)

    @property
    def center(self) -> Point2D:
        """Return rectangle center in source-image coordinates."""
        return Point2D(self.origin.x + self.width * 0.5, self.origin.y + self.height * 0.5)


@dataclass(frozen=True)
class GeometryDimension:
    """Structured result for a derived dimension calculated from geometry overlays.

    Distinguishes image-space ``pixel_value`` from calibrated ``physical_value``
    and explicitly records unavailable or degenerate states via ``status``.
    """

    dimension_type: GeometryDimensionType
    source_geometry_ids: tuple[str, ...]
    pixel_value: float | None
    physical_value: float | None = None
    unit: str = "px"
    calibration_reference: str | None = None
    status: DimensionStatus = DimensionStatus.VALID
    metadata: dict[str, Any] = field(default_factory=dict)
    dimension_id: str = field(default_factory=_new_dimension_id)
    definition_id: str | None = None
    label: str = ""
    visible: bool = True


def _new_definition_id() -> str:
    return f"GDEF-{uuid4().hex[:8].upper()}"


DIMENSION_TYPE_REQUIREMENTS: dict[GeometryDimensionType, tuple[GeometryType, ...]] = {
    GeometryDimensionType.POINT_TO_POINT_DISTANCE: (GeometryType.POINT, GeometryType.POINT),
    GeometryDimensionType.LINE_LENGTH: (GeometryType.LINE,),
    GeometryDimensionType.LINE_ORIENTATION: (GeometryType.LINE,),
    GeometryDimensionType.CIRCLE_RADIUS: (GeometryType.CIRCLE,),
    GeometryDimensionType.CIRCLE_DIAMETER: (GeometryType.CIRCLE,),
    GeometryDimensionType.CIRCLE_CENTER_DISTANCE: (GeometryType.CIRCLE, GeometryType.CIRCLE),
    GeometryDimensionType.CIRCLE_EDGE_CLEARANCE: (GeometryType.CIRCLE, GeometryType.CIRCLE),
    GeometryDimensionType.POINT_TO_LINE_DISTANCE: (GeometryType.POINT, GeometryType.LINE),
    GeometryDimensionType.PARALLEL_LINE_SEPARATION: (GeometryType.LINE, GeometryType.LINE),
    GeometryDimensionType.LINE_TO_LINE_ANGLE: (GeometryType.LINE, GeometryType.LINE),
    GeometryDimensionType.RECTANGLE_WIDTH: (GeometryType.RECTANGLE,),
    GeometryDimensionType.RECTANGLE_HEIGHT: (GeometryType.RECTANGLE,),
    GeometryDimensionType.RECTANGLE_AREA: (GeometryType.RECTANGLE,),
    GeometryDimensionType.RECTANGLE_PERIMETER: (GeometryType.RECTANGLE,),
}


SYMMETRIC_DIMENSION_TYPES: frozenset[GeometryDimensionType] = frozenset(
    {
        GeometryDimensionType.POINT_TO_POINT_DISTANCE,
        GeometryDimensionType.CIRCLE_CENTER_DISTANCE,
        GeometryDimensionType.CIRCLE_EDGE_CLEARANCE,
        GeometryDimensionType.PARALLEL_LINE_SEPARATION,
        GeometryDimensionType.LINE_TO_LINE_ANGLE,
    }
)


def normalize_dimension_geometries(
    dimension_type: GeometryDimensionType,
    geometries: list[GeometryObject] | tuple[GeometryObject, ...],
) -> tuple[GeometryObject, ...]:
    """Normalize geometry ordering for mixed-type relationships (e.g., Line + Point -> Point + Line)."""
    if (
        dimension_type == GeometryDimensionType.POINT_TO_LINE_DISTANCE
        and len(geometries) == 2
        and geometries[0].geometry_type == GeometryType.LINE
        and geometries[1].geometry_type == GeometryType.POINT
    ):
        return (geometries[1], geometries[0])
    return tuple(geometries)


def validate_dimension_compatibility(
    dimension_type: GeometryDimensionType,
    geometries: list[GeometryObject] | tuple[GeometryObject, ...],
) -> tuple[bool, str]:
    """Validate that `geometries` match the required types and distinctness for `dimension_type`."""
    required = DIMENSION_TYPE_REQUIREMENTS.get(dimension_type)
    if required is None:
        return False, f"Unsupported dimension type: {dimension_type!r}"
    if len(geometries) != len(required):
        return False, (
            f"{dimension_type.value} requires {len(required)} geometry object(s), "
            f"got {len(geometries)}."
        )
    if len(geometries) == 2 and geometries[0].geometry_id == geometries[1].geometry_id:
        return False, f"{dimension_type.value} requires two distinct geometry objects."

    norm = normalize_dimension_geometries(dimension_type, geometries)
    actual_types = tuple(g.geometry_type for g in norm)
    if actual_types != required:
        return False, (
            f"{dimension_type.value} requires {[t.value for t in required]}, "
            f"got {[t.value for t in actual_types]}."
        )
    return True, ""


def compatible_dimension_types(
    geometries: list[GeometryObject] | tuple[GeometryObject, ...],
) -> list[GeometryDimensionType]:
    """Return all GeometryDimensionType values explicitly valid for `geometries`."""
    return [
        dtype
        for dtype in GeometryDimensionType
        if validate_dimension_compatibility(dtype, geometries)[0]
    ]


@dataclass
class GeometryDimensionDefinition:
    """Persistent user-managed definition of a derived geometry dimension."""

    dimension_type: GeometryDimensionType
    source_geometry_ids: tuple[str, ...]
    label: str = ""
    visible: bool = True
    sort_order: int = 0
    definition_id: str = field(default_factory=_new_definition_id)
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if isinstance(self.dimension_type, str):
            self.dimension_type = GeometryDimensionType(self.dimension_type)
        ids = tuple(str(gid) for gid in self.source_geometry_ids)
        if not ids:
            raise ValueError("GeometryDimensionDefinition requires at least one source_geometry_id.")
        required = DIMENSION_TYPE_REQUIREMENTS[self.dimension_type]
        if len(ids) != len(required):
            raise ValueError(
                f"{self.dimension_type.value} requires {len(required)} geometry reference(s), got {len(ids)}."
            )
        if len(ids) == 2 and ids[0] == ids[1]:
            raise ValueError(f"{self.dimension_type.value} requires two distinct geometry references.")
        self.source_geometry_ids = ids
        self.label = str(self.label)
        self.visible = bool(self.visible)
        self.sort_order = int(self.sort_order)

    def touch(self) -> None:
        """Update modification timestamp."""
        self.updated_at = _utc_now()


def _new_annotation_id() -> str:
    return f"GANN-{uuid4().hex[:8].upper()}"


def default_annotation_placement(
    dimension_type: GeometryDimensionType,
) -> tuple[float, float, float, float, float | None]:
    """Return type-aware default (offset_x, offset_y, text_offset_x, text_offset_y, leader_angle_deg)."""
    if dimension_type in (
        GeometryDimensionType.CIRCLE_RADIUS,
        GeometryDimensionType.CIRCLE_DIAMETER,
    ):
        return (0.0, 0.0, 12.0, -12.0, 45.0)
    if dimension_type in (
        GeometryDimensionType.LINE_TO_LINE_ANGLE,
        GeometryDimensionType.LINE_ORIENTATION,
    ):
        return (0.0, 0.0, 14.0, -14.0, None)
    if dimension_type == GeometryDimensionType.RECTANGLE_WIDTH:
        return (0.0, -24.0, 0.0, -8.0, None)
    if dimension_type == GeometryDimensionType.RECTANGLE_HEIGHT:
        return (-24.0, 0.0, -8.0, 0.0, None)
    if dimension_type in (
        GeometryDimensionType.RECTANGLE_AREA,
        GeometryDimensionType.RECTANGLE_PERIMETER,
    ):
        return (0.0, -16.0, 0.0, 0.0, None)
    if dimension_type in (
        GeometryDimensionType.CIRCLE_EDGE_CLEARANCE,
        GeometryDimensionType.POINT_TO_LINE_DISTANCE,
        GeometryDimensionType.PARALLEL_LINE_SEPARATION,
    ):
        return (0.0, 0.0, 0.0, -12.0, None)
    # POINT_TO_POINT_DISTANCE, LINE_LENGTH, CIRCLE_CENTER_DISTANCE
    return (0.0, -20.0, 0.0, -8.0, None)


@dataclass
class GeometryDimensionAnnotation:
    """Persistent visual placement metadata for a GeometryDimensionDefinition.

    Stores source-image offsets independently of geometry coordinates and
    dimension definitions.
    """

    definition_id: str
    offset_x: float = 0.0
    offset_y: float = -20.0
    text_offset_x: float = 0.0
    text_offset_y: float = 0.0
    leader_angle_deg: float | None = None
    locked: bool = False
    visible: bool = True
    annotation_id: str = field(default_factory=_new_annotation_id)
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        self.definition_id = str(self.definition_id).strip()
        if not self.definition_id:
            raise ValueError("GeometryDimensionAnnotation requires a non-empty definition_id.")
        self.offset_x = float(self.offset_x)
        self.offset_y = float(self.offset_y)
        self.text_offset_x = float(self.text_offset_x)
        self.text_offset_y = float(self.text_offset_y)
        for val, name in (
            (self.offset_x, "offset_x"),
            (self.offset_y, "offset_y"),
            (self.text_offset_x, "text_offset_x"),
            (self.text_offset_y, "text_offset_y"),
        ):
            if not math.isfinite(val):
                raise ValueError(f"GeometryDimensionAnnotation {name} must be finite.")
        if self.leader_angle_deg is not None:
            self.leader_angle_deg = float(self.leader_angle_deg)
            if not math.isfinite(self.leader_angle_deg):
                raise ValueError("GeometryDimensionAnnotation leader_angle_deg must be finite.")
        self.locked = bool(self.locked)
        self.visible = bool(self.visible)

    def touch(self) -> None:
        """Update modification timestamp."""
        self.updated_at = _utc_now()


def create_default_annotation(
    definition: GeometryDimensionDefinition,
) -> GeometryDimensionAnnotation:
    """Construct a GeometryDimensionAnnotation with type-aware default placement."""
    ox, oy, tox, toy, angle = default_annotation_placement(definition.dimension_type)
    return GeometryDimensionAnnotation(
        definition_id=definition.definition_id,
        offset_x=ox,
        offset_y=oy,
        text_offset_x=tox,
        text_offset_y=toy,
        leader_angle_deg=angle,
        visible=definition.visible,
    )
