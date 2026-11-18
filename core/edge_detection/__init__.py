"""Sub-Pixel Edge Detection and Coordinate Refinement Engine (v1.1.0)."""

from core.edge_detection.edge_detection_engine import (
    BenchmarkSampleRecord,
    BenchmarkScenarioSummary,
    EdgeDetectionEngine,
    generate_synthetic_circular_edge_image,
    generate_synthetic_double_edge_image,
    generate_synthetic_linear_edge_image,
    run_validation_benchmark,
)
from core.edge_detection.edge_snap_models import (
    BOUNDARY_SNAP_TOOLS,
    EDGE_SNAP_ALGORITHM_VERSION,
    CandidateEdgePeak,
    ConfidenceBreakdown,
    EdgeSnapConfig,
    EdgeSnapResult,
    EdgeSnapStatus,
    GradientOperator,
    PointSnapMetadata,
    is_point_snap_applicable,
)
from core.edge_detection.edge_snap_validator import EdgeSnapValidator
from core.edge_detection.gradient_analyzer import (
    DirectionalProfileSample,
    GradientAnalyzer,
    LocalGradientPatch,
)
from core.edge_detection.subpixel_refiner import ParabolicRefinementResult, SubPixelRefiner

__all__ = [
    "BOUNDARY_SNAP_TOOLS",
    "EDGE_SNAP_ALGORITHM_VERSION",
    "BenchmarkSampleRecord",
    "BenchmarkScenarioSummary",
    "CandidateEdgePeak",
    "ConfidenceBreakdown",
    "DirectionalProfileSample",
    "EdgeDetectionEngine",
    "EdgeSnapConfig",
    "EdgeSnapResult",
    "EdgeSnapStatus",
    "EdgeSnapValidator",
    "GradientAnalyzer",
    "GradientOperator",
    "LocalGradientPatch",
    "ParabolicRefinementResult",
    "PointSnapMetadata",
    "SubPixelRefiner",
    "generate_synthetic_circular_edge_image",
    "generate_synthetic_double_edge_image",
    "generate_synthetic_linear_edge_image",
    "is_point_snap_applicable",
    "run_validation_benchmark",
]
