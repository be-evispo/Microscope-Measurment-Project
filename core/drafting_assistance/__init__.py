"""Drafting Assistance System (Phase 6.1 OSNAP + Phase 6.2 Ortho + Phase 6.3 OST + Phase 6.5.2 Reference Acquisition)."""

from core.drafting_assistance.constraint_pipeline import ConstraintPipeline
from core.drafting_assistance.ortho_engine import OrthoEngine
from core.drafting_assistance.ortho_models import (
    DraftingCommitAuditRecord,
    DraftingPointResolution,
    OrthoAxis,
    OrthoResult,
    WinningConstraint,
)
from core.drafting_assistance.ortho_settings import OrthoSettings
from core.drafting_assistance.reference_acquisition import (
    SUPPORTED_GEOMETRY_SNAP_MODES,
    UNSUPPORTED_GEOMETRY_SNAP_MODES,
    AcquiredGeometryReference,
    GeometryObjectSnapshot,
    GeometryReferenceEligibilityError,
    GeometryReferenceError,
    GeometryReferenceIdentityError,
    GeometryReferenceImageError,
    GeometryReferenceSnapshot,
    MeasurementPointAcquisitionMethod,
    MeasurementPointProvenance,
    ReferenceAcquisitionContext,
    acquire_geometry_reference,
    deserialize_measurement_geometry_references,
    generate_reference_candidates,
    is_geometry_snap_mode_supported,
    list_eligible_reference_geometries,
    resolve_geometry_reference,
    serialize_measurement_geometry_references,
    validate_candidate_against_geometry,
    validate_uncommitted_reference,
)
from core.drafting_assistance.snap_engine import ObjectSnapEngine
from core.drafting_assistance.snap_models import SnapCandidate, SnapMode, SnapResult
from core.drafting_assistance.snap_resolver import SnapResolver
from core.drafting_assistance.snap_settings import (
    DEFAULT_SNAP_PRIORITY,
    SnapSettings,
    default_enabled_modes,
)
from core.drafting_assistance.tracking_engine import TrackingEngine, TrackingManager
from core.drafting_assistance.tracking_models import (
    TrackingAxis,
    TrackingGuide,
    TrackingReference,
    TrackingResult,
)
from core.drafting_assistance.tracking_settings import (
    ELIGIBLE_TRACKING_MODES,
    TrackingSettings,
)

__all__ = [
    "AcquiredGeometryReference",
    "ConstraintPipeline",
    "DEFAULT_SNAP_PRIORITY",
    "DraftingCommitAuditRecord",
    "DraftingPointResolution",
    "ELIGIBLE_TRACKING_MODES",
    "GeometryObjectSnapshot",
    "GeometryReferenceEligibilityError",
    "GeometryReferenceError",
    "GeometryReferenceIdentityError",
    "GeometryReferenceImageError",
    "GeometryReferenceSnapshot",
    "MeasurementPointAcquisitionMethod",
    "MeasurementPointProvenance",
    "ObjectSnapEngine",
    "OrthoAxis",
    "OrthoEngine",
    "OrthoResult",
    "OrthoSettings",
    "ReferenceAcquisitionContext",
    "SUPPORTED_GEOMETRY_SNAP_MODES",
    "SnapCandidate",
    "SnapMode",
    "SnapResolver",
    "SnapResult",
    "SnapSettings",
    "TrackingAxis",
    "TrackingEngine",
    "TrackingGuide",
    "TrackingManager",
    "TrackingReference",
    "TrackingResult",
    "TrackingSettings",
    "UNSUPPORTED_GEOMETRY_SNAP_MODES",
    "WinningConstraint",
    "acquire_geometry_reference",
    "default_enabled_modes",
    "deserialize_measurement_geometry_references",
    "generate_reference_candidates",
    "is_geometry_snap_mode_supported",
    "list_eligible_reference_geometries",
    "resolve_geometry_reference",
    "serialize_measurement_geometry_references",
    "validate_candidate_against_geometry",
    "validate_uncommitted_reference",
]
