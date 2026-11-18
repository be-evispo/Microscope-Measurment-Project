"""Data models, enums, and configuration structures for Sub-Pixel Edge Snapping (v1.1.0)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
import math
from typing import Any

from app.constants import MeasurementToolType
from core.measurement.coordinate_transform import Point2D

EDGE_SNAP_ALGORITHM_VERSION: str = "1.1.0"


class GradientOperator(StrEnum):
    """Supported 2D spatial gradient operators for local edge analysis."""

    SCHARR = "scharr"
    SOBEL = "sobel"


class EdgeSnapStatus(StrEnum):
    """Outcome status of a sub-pixel edge snapping attempt (Section 6)."""

    SUCCESS = "SUCCESS"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    NO_EDGE_FOUND = "NO_EDGE_FOUND"
    MULTIPLE_CANDIDATES = "MULTIPLE_CANDIDATES"
    OUT_OF_RANGE = "OUT_OF_RANGE"
    INVALID_INPUT = "INVALID_INPUT"


# Measurement tools where individual vertex clicks represent physical image boundaries
BOUNDARY_SNAP_TOOLS: frozenset[MeasurementToolType] = frozenset(
    {
        MeasurementToolType.POINT,
        MeasurementToolType.DISTANCE,
        MeasurementToolType.HORIZONTAL_DISTANCE,
        MeasurementToolType.VERTICAL_DISTANCE,
        MeasurementToolType.PARALLEL_LINE,
        MeasurementToolType.POLYLINE,
        MeasurementToolType.RECTANGLE,
        MeasurementToolType.POLYGON,
        MeasurementToolType.CIRCLE_CENTER,
        MeasurementToolType.CIRCLE_THREE_POINT,
        MeasurementToolType.RADIUS,
        MeasurementToolType.DIAMETER,
        MeasurementToolType.ARC,
        MeasurementToolType.CALIBRATE,
    }
)


def is_point_snap_applicable(tool: MeasurementToolType, point_index: int) -> bool:
    """Return True if vertex `point_index` for `tool` lies on a physical image boundary.

    For `CIRCLE_CENTER` and `RADIUS`, point 0 is the circle center (interior, not an edge)
    whereas point 1 lies on the circumference boundary.
    """
    if tool not in BOUNDARY_SNAP_TOOLS:
        return False
    if tool in (MeasurementToolType.CIRCLE_CENTER, MeasurementToolType.RADIUS) and point_index == 0:
        return False
    return True


@dataclass
class EdgeSnapConfig:
    """Configurable parameters for Sub-Pixel Edge Snapping (Section 7).

    Defaults match Section 7 engineering specification:
    - Enable edge snapping: OFF (`enabled = False`)
    - Detection operator: Scharr (`GradientOperator.SCHARR`)
    - Search radius: 5 image pixels (`search_radius_px = 5`)
    - Sub-pixel interpolation: Enabled (`subpixel_interpolation = True`)
    - Minimum confidence: 0.55 (`min_confidence = 0.55`)
    - Preview refined point: Enabled (`preview_enabled = True`)
    - Automatic acceptance: OFF (`auto_accept = False`)
    """

    enabled: bool = False
    operator: GradientOperator = GradientOperator.SCHARR
    search_radius_px: int = 5
    subpixel_interpolation: bool = True
    min_confidence: float = 0.55
    preview_enabled: bool = True
    auto_accept: bool = False
    hover_preview: bool = False

    def __post_init__(self) -> None:
        if isinstance(self.operator, str):
            self.operator = GradientOperator(self.operator.lower())
        self.search_radius_px = max(1, min(50, int(self.search_radius_px)))
        self.min_confidence = max(0.05, min(0.99, float(self.min_confidence)))
        self.enabled = bool(self.enabled)
        self.subpixel_interpolation = bool(self.subpixel_interpolation)
        self.preview_enabled = bool(self.preview_enabled)
        self.auto_accept = bool(self.auto_accept)
        self.hover_preview = bool(self.hover_preview)

    @property
    def algorithm_name(self) -> str:
        interp = "parabolic_1d" if self.subpixel_interpolation else "discrete_peak"
        return f"{self.operator.value}_{interp}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "operator": self.operator.value,
            "search_radius_px": int(self.search_radius_px),
            "subpixel_interpolation": bool(self.subpixel_interpolation),
            "min_confidence": float(self.min_confidence),
            "preview_enabled": bool(self.preview_enabled),
            "auto_accept": bool(self.auto_accept),
            "hover_preview": bool(self.hover_preview),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EdgeSnapConfig:
        op_raw = str(data.get("operator", GradientOperator.SCHARR.value)).lower()
        try:
            op = GradientOperator(op_raw)
        except ValueError:
            op = GradientOperator.SCHARR
        return cls(
            enabled=bool(data.get("enabled", False)),
            operator=op,
            search_radius_px=int(data.get("search_radius_px", 5)),
            subpixel_interpolation=bool(data.get("subpixel_interpolation", True)),
            min_confidence=float(data.get("min_confidence", 0.55)),
            preview_enabled=bool(data.get("preview_enabled", True)),
            auto_accept=bool(data.get("auto_accept", False)),
            hover_preview=bool(data.get("hover_preview", False)),
        )


@dataclass(frozen=True)
class CandidateEdgePeak:
    """Single candidate 1D gradient extremum along the search normal."""

    sample_index: int
    offset_px: float
    subpixel_delta_px: float
    total_offset_px: float
    candidate_point: Point2D
    gradient_magnitude: float
    g_minus_1: float
    g_0: float
    g_plus_1: float
    edge_orientation_deg: float
    local_contrast: float
    direction_consistency: float
    interpolation_valid: bool


@dataclass(frozen=True)
class ConfidenceBreakdown:
    """Detailed component breakdown of the [0, 1] edge snap confidence score."""

    gradient_strength_score: float
    local_contrast_score: float
    peak_distinctiveness_score: float
    distance_proximity_score: float
    snr_score: float
    edge_consistency_score: float
    overall_confidence: float


@dataclass(frozen=True)
class EdgeSnapResult:
    """Complete result of a sub-pixel edge snapping attempt around a clicked point."""

    original_point: Point2D
    refined_point: Point2D
    gradient_magnitude: float
    edge_orientation_deg: float
    search_normal: tuple[float, float]
    search_distance_px: float
    search_radius_px: int
    confidence: float
    status: EdgeSnapStatus
    rejection_reason: str = ""
    operator: GradientOperator = GradientOperator.SCHARR
    subpixel_interpolation: bool = True
    algorithm: str = "scharr_parabolic_1d"
    algorithm_version: str = EDGE_SNAP_ALGORITHM_VERSION
    confidence_breakdown: ConfidenceBreakdown | None = None
    candidates: tuple[CandidateEdgePeak, ...] = field(default_factory=tuple)

    @property
    def is_success(self) -> bool:
        """Return True only when status is SUCCESS and refined_point is finite."""
        return (
            self.status == EdgeSnapStatus.SUCCESS
            and math.isfinite(self.refined_point.x)
            and math.isfinite(self.refined_point.y)
        )

    def to_point_metadata(
        self,
        *,
        point_index: int = 0,
        snapping_enabled: bool = True,
        snapping_accepted: bool = False,
    ) -> PointSnapMetadata:
        return PointSnapMetadata(
            point_index=int(point_index),
            original_x=float(self.original_point.x),
            original_y=float(self.original_point.y),
            refined_x=float(self.refined_point.x),
            refined_y=float(self.refined_point.y),
            snapping_enabled=bool(snapping_enabled),
            snapping_accepted=bool(snapping_accepted),
            snapping_confidence=float(self.confidence),
            gradient_magnitude=float(self.gradient_magnitude),
            edge_orientation_deg=float(self.edge_orientation_deg),
            search_distance_px=float(self.search_distance_px),
            status=self.status.value,
            rejection_reason=self.rejection_reason,
            algorithm=self.algorithm,
            algorithm_version=self.algorithm_version,
        )


@dataclass(frozen=True)
class PointSnapMetadata:
    """Traceable per-vertex snapping record persisted inside MeasurementRecord.parameters (Section 11)."""

    point_index: int
    original_x: float
    original_y: float
    refined_x: float
    refined_y: float
    snapping_enabled: bool
    snapping_accepted: bool
    snapping_confidence: float
    gradient_magnitude: float = 0.0
    edge_orientation_deg: float = 0.0
    search_distance_px: float = 0.0
    status: str = EdgeSnapStatus.SUCCESS.value
    rejection_reason: str = ""
    algorithm: str = "scharr_parabolic_1d"
    algorithm_version: str = EDGE_SNAP_ALGORITHM_VERSION

    @property
    def original_point(self) -> Point2D:
        return Point2D(self.original_x, self.original_y)

    @property
    def refined_point(self) -> Point2D:
        return Point2D(self.refined_x, self.refined_y)

    @property
    def effective_point(self) -> Point2D:
        """Return refined_point only if snapping was enabled AND accepted; otherwise original_point."""
        if self.snapping_enabled and self.snapping_accepted:
            return Point2D(self.refined_x, self.refined_y)
        return Point2D(self.original_x, self.original_y)

    def to_dict(self) -> dict[str, Any]:
        return {
            "point_index": int(self.point_index),
            "original_x": float(self.original_x),
            "original_y": float(self.original_y),
            "refined_x": float(self.refined_x),
            "refined_y": float(self.refined_y),
            "snapping_enabled": bool(self.snapping_enabled),
            "snapping_accepted": bool(self.snapping_accepted),
            "snapping_confidence": float(self.snapping_confidence),
            "gradient_magnitude": float(self.gradient_magnitude),
            "edge_orientation_deg": float(self.edge_orientation_deg),
            "search_distance_px": float(self.search_distance_px),
            "status": str(self.status),
            "rejection_reason": str(self.rejection_reason),
            "algorithm": str(self.algorithm),
            "algorithm_version": str(self.algorithm_version),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PointSnapMetadata:
        return cls(
            point_index=int(data.get("point_index", 0)),
            original_x=float(data.get("original_x", 0.0)),
            original_y=float(data.get("original_y", 0.0)),
            refined_x=float(data.get("refined_x", 0.0)),
            refined_y=float(data.get("refined_y", 0.0)),
            snapping_enabled=bool(data.get("snapping_enabled", False)),
            snapping_accepted=bool(data.get("snapping_accepted", False)),
            snapping_confidence=float(data.get("snapping_confidence", 0.0)),
            gradient_magnitude=float(data.get("gradient_magnitude", 0.0)),
            edge_orientation_deg=float(data.get("edge_orientation_deg", 0.0)),
            search_distance_px=float(data.get("search_distance_px", 0.0)),
            status=str(data.get("status", EdgeSnapStatus.SUCCESS.value)),
            rejection_reason=str(data.get("rejection_reason", "")),
            algorithm=str(data.get("algorithm", "scharr_parabolic_1d")),
            algorithm_version=str(data.get("algorithm_version", EDGE_SNAP_ALGORITHM_VERSION)),
        )
