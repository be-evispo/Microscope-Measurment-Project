"""Geometry overlay data models and derived dimension result models.

All geometry coordinates are stored strictly in source-image pixel space
using ``Point2D`` from ``core.measurement.coordinate_transform``.
This module has zero dependencies on PySide6, Qt, or database layers.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from app.constants import MeasurementUnit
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


class GeometryInputMode(str, Enum):
    """How a geometry primitive's dimensions were defined."""

    INTERACTIVE = "interactive"
    NUMERIC = "numeric"
    HYBRID = "hybrid"


class GeometryLinePattern(str, Enum):
    """Supported stroke line patterns for geometry overlay rendering."""

    CONTINUOUS = "continuous"
    DASHED = "dashed"
    DOTTED = "dotted"


class ReferenceDimensionProperty(str, Enum):
    """Explicit geometric property targeted by a ReferenceDimensionAssignment."""

    LENGTH = "length"
    RADIUS = "radius"
    DIAMETER = "diameter"
    WIDTH = "width"
    HEIGHT = "height"


ALLOWED_REFERENCE_PROPERTIES_BY_TYPE: dict[GeometryType, tuple[ReferenceDimensionProperty, ...]] = {
    GeometryType.POINT: (),
    GeometryType.LINE: (ReferenceDimensionProperty.LENGTH,),
    GeometryType.CIRCLE: (
        ReferenceDimensionProperty.DIAMETER,
        ReferenceDimensionProperty.RADIUS,
    ),
    GeometryType.RECTANGLE: (
        ReferenceDimensionProperty.WIDTH,
        ReferenceDimensionProperty.HEIGHT,
    ),
}


GEOMETRY_SUPPORTED_UNITS: frozenset[MeasurementUnit] = frozenset(
    {
        MeasurementUnit.PIXEL,
        MeasurementUnit.MICROMETER,
        MeasurementUnit.MILLIMETER,
        MeasurementUnit.CENTIMETER,
    }
)

_FORBIDDEN_SPEC_COORDINATE_KEYS: frozenset[str] = frozenset(
    {
        "x",
        "y",
        "start",
        "end",
        "start_x",
        "start_y",
        "end_x",
        "end_y",
        "center",
        "center_x",
        "center_y",
        "origin",
        "origin_x",
        "origin_y",
        "position",
        "position_x",
        "position_y",
    }
)

_POSITIVE_SPEC_PARAMETER_KEYS: frozenset[str] = frozenset(
    {"length", "radius", "diameter", "width", "height"}
)

_ALLOWED_SPEC_PARAMETER_KEYS_BY_TYPE: dict[GeometryType, frozenset[str]] = {
    GeometryType.POINT: frozenset(),
    GeometryType.LINE: frozenset({"length", "angle_deg", "angle_rad", "dx", "dy"}),
    GeometryType.CIRCLE: frozenset({"radius", "diameter"}),
    GeometryType.RECTANGLE: frozenset({"width", "height", "rotation_deg", "rotation_rad"}),
}


def _validate_finite_float(value: Any, field_name: str) -> float:
    """Validate that ``value`` is a finite real number (excluding bool)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a finite number, got {type(value).__name__}.")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(f"{field_name} must be finite, got {value!r}.")
    return numeric


def _coerce_supported_unit(unit: MeasurementUnit | str, field_name: str = "unit") -> MeasurementUnit:
    """Coerce and validate that ``unit`` is one of the geometry-supported units."""
    try:
        coerced = unit if isinstance(unit, MeasurementUnit) else MeasurementUnit(unit)
    except ValueError as exc:
        raise ValueError(f"Unsupported {field_name}: {unit!r}.") from exc
    if coerced not in GEOMETRY_SUPPORTED_UNITS:
        raise ValueError(
            f"{field_name} '{coerced.value}' is not supported for geometry specifications; "
            f"expected one of {[u.value for u in sorted(GEOMETRY_SUPPORTED_UNITS, key=lambda u: u.value)]}."
        )
    return coerced


def _validate_optional_nonempty_str(value: Any, field_name: str) -> str | None:
    """Validate an optional identifier/identity string."""
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string when provided.")
    return value


def _validate_optional_positive_int(value: Any, field_name: str) -> int | None:
    """Validate an optional positive integer version."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{field_name} must be a positive integer when provided, got {value!r}.")
    return int(value)


def _validate_datetime(value: Any, field_name: str) -> datetime:
    """Ensure timestamp field is a datetime instance."""
    if not isinstance(value, datetime):
        raise ValueError(f"{field_name} must be a datetime instance.")
    return value


@dataclass
class GeometryDefinitionSpec:
    """Optional specification metadata describing how a geometry was defined."""

    input_mode: GeometryInputMode = GeometryInputMode.INTERACTIVE
    unit: MeasurementUnit = MeasurementUnit.PIXEL
    parameters: dict[str, float] = field(default_factory=dict)
    calibration_id: str | None = None
    calibration_version: int | None = None
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        try:
            self.input_mode = (
                self.input_mode
                if isinstance(self.input_mode, GeometryInputMode)
                else GeometryInputMode(self.input_mode)
            )
        except ValueError as exc:
            raise ValueError(f"Unsupported input_mode: {self.input_mode!r}.") from exc

        self.unit = _coerce_supported_unit(self.unit, "unit")

        if not isinstance(self.parameters, dict):
            raise ValueError("parameters must be a dict mapping parameter names to finite numbers.")
        validated_params: dict[str, float] = {}
        for key, raw_val in self.parameters.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError("parameters keys must be non-empty strings.")
            if key in _FORBIDDEN_SPEC_COORDINATE_KEYS:
                raise ValueError(
                    f"parameters must not duplicate authoritative geometry coordinate '{key}'."
                )
            val = _validate_finite_float(raw_val, f"parameters['{key}']")
            if key in _POSITIVE_SPEC_PARAMETER_KEYS and val <= 0.0:
                raise ValueError(f"parameters['{key}'] must be > 0, got {val}.")
            validated_params[key] = val

        if "radius" in validated_params and "diameter" in validated_params:
            if not math.isclose(
                validated_params["diameter"],
                2.0 * validated_params["radius"],
                rel_tol=1e-9,
                abs_tol=1e-12,
            ):
                raise ValueError("parameters['diameter'] must equal 2 * parameters['radius'].")

        self.parameters = validated_params
        self.calibration_id = _validate_optional_nonempty_str(self.calibration_id, "calibration_id")
        self.calibration_version = _validate_optional_positive_int(
            self.calibration_version, "calibration_version"
        )
        self.created_at = _validate_datetime(self.created_at, "created_at")
        self.updated_at = _validate_datetime(self.updated_at, "updated_at")
        if not isinstance(self.metadata, dict):
            raise ValueError("metadata must be a dict.")
        self.metadata = copy.deepcopy(self.metadata)

    def validate_for_geometry_type(self, geometry_type: GeometryType) -> None:
        """Validate that all parameters are compatible with ``geometry_type``."""
        allowed = _ALLOWED_SPEC_PARAMETER_KEYS_BY_TYPE.get(geometry_type)
        if allowed is None:
            raise ValueError(f"Unsupported geometry_type: {geometry_type!r}.")
        unsupported = sorted(set(self.parameters) - allowed)
        if unsupported:
            raise ValueError(
                f"Unsupported parameters {unsupported} for geometry_type '{geometry_type.value}'."
            )


@dataclass
class GeometryAppearance:
    """Optional non-destructive visual appearance styling for a geometry overlay."""

    line_width_px: float = 1.6
    line_pattern: GeometryLinePattern = GeometryLinePattern.CONTINUOUS
    opacity: float = 1.0

    def __post_init__(self) -> None:
        width = _validate_finite_float(self.line_width_px, "line_width_px")
        if width < 0.5 or width > 5.0:
            raise ValueError(f"line_width_px must be within [0.5, 5.0], got {width}.")
        self.line_width_px = width

        try:
            self.line_pattern = (
                self.line_pattern
                if isinstance(self.line_pattern, GeometryLinePattern)
                else GeometryLinePattern(self.line_pattern)
            )
        except ValueError as exc:
            raise ValueError(f"Unsupported line_pattern: {self.line_pattern!r}.") from exc

        alpha = _validate_finite_float(self.opacity, "opacity")
        if alpha < 0.0 or alpha > 1.0:
            raise ValueError(f"opacity must be within [0.0, 1.0], got {alpha}.")
        self.opacity = alpha


@dataclass
class ReferenceDimensionAssignment:
    """Known external/standard reference dimension assigned to a geometry object."""

    assigned_value: float
    unit: MeasurementUnit
    dimension_property: ReferenceDimensionProperty | None = None
    reference_id: str | None = None
    reference_description: str = ""
    reference_source: str = ""
    certificate_reference: str = ""
    reference_uncertainty: float | None = None
    assigned_at: datetime = field(default_factory=_utc_now)
    operator_identity: str | None = None
    calibration_id: str | None = None
    calibration_version: int | None = None

    def __post_init__(self) -> None:
        val = _validate_finite_float(self.assigned_value, "assigned_value")
        if val <= 0.0:
            raise ValueError(f"assigned_value must be > 0, got {val}.")
        self.assigned_value = val

        self.unit = _coerce_supported_unit(self.unit, "unit")
        if self.dimension_property is not None:
            try:
                self.dimension_property = (
                    self.dimension_property
                    if isinstance(self.dimension_property, ReferenceDimensionProperty)
                    else ReferenceDimensionProperty(self.dimension_property)
                )
            except ValueError as exc:
                raise ValueError(
                    f"Unsupported dimension_property: {self.dimension_property!r}."
                ) from exc
        self.reference_id = _validate_optional_nonempty_str(self.reference_id, "reference_id")
        if not isinstance(self.reference_description, str):
            raise ValueError("reference_description must be a string.")
        if not isinstance(self.reference_source, str):
            raise ValueError("reference_source must be a string.")
        if not isinstance(self.certificate_reference, str):
            raise ValueError("certificate_reference must be a string.")
        if self.reference_uncertainty is not None:
            unc = _validate_finite_float(self.reference_uncertainty, "reference_uncertainty")
            if unc < 0.0:
                raise ValueError(f"reference_uncertainty must be >= 0, got {unc}.")
            self.reference_uncertainty = unc
        self.assigned_at = _validate_datetime(self.assigned_at, "assigned_at")
        self.operator_identity = _validate_optional_nonempty_str(
            self.operator_identity, "operator_identity"
        )
        self.calibration_id = _validate_optional_nonempty_str(self.calibration_id, "calibration_id")
        self.calibration_version = _validate_optional_positive_int(
            self.calibration_version, "calibration_version"
        )

    def validate_for_geometry_type(self, geometry_type: GeometryType) -> None:
        """Validate that this reference assignment targets a compatible geometry property."""
        allowed = ALLOWED_REFERENCE_PROPERTIES_BY_TYPE.get(geometry_type, ())
        if not allowed:
            raise ValueError(
                f"Geometry type '{geometry_type.value}' does not support reference dimension assignment."
            )
        if self.dimension_property is None:
            raise ValueError(
                f"dimension_property must be specified for '{geometry_type.value}' "
                f"(allowed: {[p.value for p in allowed]})."
            )
        if self.dimension_property not in allowed:
            raise ValueError(
                f"dimension_property '{self.dimension_property.value}' is incompatible with "
                f"geometry type '{geometry_type.value}' (allowed: {[p.value for p in allowed]})."
            )

    def semantic_key(self) -> tuple[Any, ...]:
        """Return comparison key for no-op detection (excluding assigned_at timestamp)."""
        return (
            float(self.assigned_value),
            self.unit.value,
            self.dimension_property.value if self.dimension_property is not None else None,
            self.reference_id,
            self.reference_description,
            self.reference_source,
            self.certificate_reference,
            None if self.reference_uncertainty is None else float(self.reference_uncertainty),
            self.operator_identity,
            self.calibration_id,
            self.calibration_version,
        )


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
    definition_spec: GeometryDefinitionSpec | None = None
    appearance: GeometryAppearance = field(default_factory=GeometryAppearance)
    reference_dimension: ReferenceDimensionAssignment | None = None

    def __post_init__(self) -> None:
        if self.definition_spec is not None:
            if not isinstance(self.definition_spec, GeometryDefinitionSpec):
                raise ValueError("definition_spec must be a GeometryDefinitionSpec instance.")
            self.definition_spec.validate_for_geometry_type(self.geometry_type)
        if not isinstance(self.appearance, GeometryAppearance):
            raise ValueError("appearance must be a GeometryAppearance instance.")
        if self.reference_dimension is not None and not isinstance(
            self.reference_dimension, ReferenceDimensionAssignment
        ):
            raise ValueError(
                "reference_dimension must be a ReferenceDimensionAssignment instance."
            )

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
        super().__post_init__()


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
        super().__post_init__()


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
        super().__post_init__()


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
        super().__post_init__()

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
