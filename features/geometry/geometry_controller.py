"""Application-level Geometry Overlay Controller.

Coordinates the Qt-independent Geometry domain (GeometryManager, GeometryCalculator),
SQLite persistence (GeometryRepository, ImageRecordRepository), active image lifecycle,
CalibrationEngine / CalibrationSnapshot physical recalculation, and optional
EdgeSnapController sub-pixel snapping.
"""

from __future__ import annotations

import json
import logging
import math
from typing import Any, Collection, Mapping

from PySide6.QtCore import QObject, Signal

from app.constants import MeasurementUnit
from core.calibration.calibration_engine import CalibrationEngine
from core.calibration.calibration_models import CalibrationSnapshot
from core.drafting_assistance import (
    AcquiredGeometryReference,
    ConstraintPipeline,
    DraftingPointResolution,
    WinningConstraint,
    GeometryReferenceImageError,
    ReferenceAcquisitionContext,
    SnapCandidate,
    SnapSettings,
    acquire_geometry_reference as _domain_acquire_geometry_reference,
    generate_reference_candidates as _domain_generate_reference_candidates,
    list_eligible_reference_geometries as _domain_list_eligible_reference_geometries,
    resolve_geometry_reference as _domain_resolve_geometry_reference,
)
from core.geometry_overlay import (
    AnnotationGeometryGenerator,
    CircleGeometry,
    ConstructionResult,
    ConstructionStatus,
    DimensionStatus,
    GeneratedAnnotationGeometry,
    GeometryAppearance,
    GeometryCalculator,
    GeometryConstructionEngine,
    GeometryConstructionError,
    GeometryDimension,
    GeometryDimensionAnnotation,
    GeometryDimensionDefinition,
    GeometryDimensionType,
    GeometryInputMode,
    GeometryLinePattern,
    GeometryManager,
    GeometryObject,
    LineAngleRelationship,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    ReferenceAngleResult,
    ReferenceDimensionAssignment,
    ReferenceLineSnapshot,
    compute_reference_line_angle,
    create_default_annotation,
    normalize_dimension_geometries,
)
from core.geometry_overlay.geometry_manager import _UNSET
from core.imaging.image_manager import ImageManager
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from database.database import DatabaseSessionManager
from database.geometry_repository import (
    GeometryRepository,
    ImageIdentityStatus,
    ImageIdentityValidationResult,
    serialize_geometry_data,
)
from database.repositories import ImageRecordRepository

logger = logging.getLogger(__name__)


class GeometryController(QObject):
    """Coordinates geometry overlays, persistence, image switching, calibration, and snapping."""

    geometries_changed = Signal()
    dimensions_recalculated = Signal(list)
    selection_changed = Signal(list)
    annotation_selection_changed = Signal(object)
    dirty_state_changed = Signal(bool)
    active_image_changed = Signal(object)
    image_identity_validation_failed = Signal(object)

    def __init__(
        self,
        *,
        db_manager: DatabaseSessionManager | None = None,
        geometry_repository: GeometryRepository | None = None,
        image_repository: ImageRecordRepository | None = None,
        calibration_engine: CalibrationEngine | None = None,
        image_manager: ImageManager | None = None,
        edge_snap_controller: Any | None = None,
        geometry_manager: GeometryManager | None = None,
        geometry_calculator: GeometryCalculator | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.db_manager = db_manager
        self.geometry_repo: GeometryRepository | None = (
            geometry_repository
            if geometry_repository is not None
            else (GeometryRepository(db_manager) if db_manager is not None else None)
        )
        self.image_repo: ImageRecordRepository | None = (
            image_repository
            if image_repository is not None
            else (ImageRecordRepository(db_manager) if db_manager is not None else None)
        )
        self.calibration_engine = calibration_engine
        self.image_manager = image_manager
        self.edge_snap_controller = edge_snap_controller
        self.manager = geometry_manager if geometry_manager is not None else GeometryManager()
        self.calculator = geometry_calculator if geometry_calculator is not None else GeometryCalculator()
        self.constructor = GeometryConstructionEngine()
        self.annotation_generator = AnnotationGeometryGenerator()

        self._active_image: ImageMetadata | None = None
        self._active_project_id: str | None = None
        self._selected_annotation_id: str | None = None
        self._last_identity_validation: ImageIdentityValidationResult | None = None
        self._acquisition_generation: int = 0
        self._saved_state: tuple[Any, ...] = self._canonical_state()
        self._last_emitted_dirty: bool = False
        self._cached_dimensions: list[GeometryDimension] = []

        if self.image_manager is not None and self.image_manager.metadata is not None:
            self.switch_active_image(self.image_manager.metadata, save_pending=False)

    # ------------------------------------------------------------------
    # State & Dirty Tracking
    # ------------------------------------------------------------------

    @property
    def active_image(self) -> ImageMetadata | None:
        return self._active_image

    @property
    def active_image_id(self) -> str | None:
        return self._active_image.image_id if self._active_image is not None else None

    @property
    def active_project_id(self) -> str | None:
        return self._active_project_id

    @active_project_id.setter
    def active_project_id(self, project_id: str | None) -> None:
        self._active_project_id = project_id

    @property
    def last_identity_validation(self) -> ImageIdentityValidationResult | None:
        return self._last_identity_validation

    @property
    def cached_dimensions(self) -> list[GeometryDimension]:
        return list(self._cached_dimensions)

    def _canonical_state(self) -> tuple[Any, ...]:
        geom_entries: list[tuple[Any, ...]] = []
        for g in self.manager.list_geometries(include_hidden=True):
            geom_entries.append(
                (
                    "G",
                    g.geometry_id,
                    g.geometry_type.value,
                    json.dumps(serialize_geometry_data(g), sort_keys=True),
                    g.label,
                    g.color,
                    bool(g.visible),
                    bool(g.locked),
                    json.dumps(g.snap_provenance or {}, sort_keys=True),
                )
            )
        dim_entries: list[tuple[Any, ...]] = []
        for d in self.manager.get_all_dimension_definitions():
            dim_entries.append(
                (
                    "D",
                    d.definition_id,
                    d.dimension_type.value,
                    d.source_geometry_ids,
                    d.label,
                    bool(d.visible),
                    int(d.sort_order),
                )
            )
        ann_entries: list[tuple[Any, ...]] = []
        for a in self.manager.get_all_annotations():
            ann_entries.append(
                (
                    "A",
                    a.annotation_id,
                    a.definition_id,
                    float(a.offset_x),
                    float(a.offset_y),
                    float(a.text_offset_x),
                    float(a.text_offset_y),
                    None if a.leader_angle_deg is None else float(a.leader_angle_deg),
                    bool(a.locked),
                    bool(a.visible),
                )
            )
        return tuple(geom_entries + dim_entries + ann_entries)

    def has_unsaved_changes(self) -> bool:
        """Return True if the active geometry collection differs from its last saved state."""
        return self._canonical_state() != self._saved_state

    def _emit_dirty_if_changed(self) -> None:
        dirty = self.has_unsaved_changes()
        if dirty != self._last_emitted_dirty:
            self._last_emitted_dirty = dirty
            self.dirty_state_changed.emit(dirty)

    def _after_mutation(self) -> None:
        if self._selected_annotation_id is not None:
            existing_ann_ids = {a.annotation_id for a in self.manager.get_all_annotations()}
            if self._selected_annotation_id not in existing_ann_ids:
                self._selected_annotation_id = None
                self.annotation_selection_changed.emit(None)
        self.recalculate_all_dimensions(emit_signal=False)
        self.geometries_changed.emit()
        self._emit_dirty_if_changed()

    # ------------------------------------------------------------------
    # Image Lifecycle & Persistence Coordination
    # ------------------------------------------------------------------

    def switch_active_image(
        self,
        new_image: ImageMetadata | None,
        *,
        save_pending: bool = True,
        current_fingerprint: str | None = None,
    ) -> bool:
        """Safely switch active image, optionally saving pending geometry first."""
        if (
            self._active_image is not None
            and new_image is not None
            and self._active_image.image_id == new_image.image_id
            and self._active_image.width == new_image.width
            and self._active_image.height == new_image.height
        ):
            self._active_image = new_image
            return True

        if save_pending and self._active_image is not None and self.has_unsaved_changes():
            if not self.save_active_geometry():
                logger.warning(
                    "Aborting image switch from '%s': failed to save pending geometry.",
                    self._active_image.image_id,
                )
                return False

        # Reset manager with a fresh instance so undo/redo history never leaks across images
        self._acquisition_generation += 1
        self.manager = GeometryManager()
        self._selected_annotation_id = None
        self._active_image = new_image
        self._last_identity_validation = None

        if new_image is not None and self.geometry_repo is not None:
            try:
                load_res = self.geometry_repo.load_for_image_verified(
                    new_image, current_fingerprint=current_fingerprint
                )
            except Exception as exc:
                logger.warning("Failed to load geometry for image '%s': %s", new_image.image_id, exc)
                self._saved_state = self._canonical_state()
                self._after_mutation()
                self.active_image_changed.emit(new_image)
                return False

            self._last_identity_validation = load_res.validation
            if load_res.validation.is_valid:
                for geom in load_res.geometries:
                    self.manager.add_geometry(geom)
                for defn in load_res.dimension_definitions:
                    self.manager.add_dimension_definition(defn, validate_references=False)
                for ann in load_res.annotations:
                    self.manager.add_annotation(ann, validate_definition=False)
                # Clear undo stack created by initial hydration
                self.manager._undo_stack.clear()
                self.manager._redo_stack.clear()
            elif load_res.validation.status != ImageIdentityStatus.UNVERIFIABLE:
                self.image_identity_validation_failed.emit(load_res.validation)

        self._saved_state = self._canonical_state()
        self._last_emitted_dirty = False
        self.dirty_state_changed.emit(False)
        self.recalculate_all_dimensions()
        self.geometries_changed.emit()
        self.active_image_changed.emit(new_image)
        return True

    def save_active_geometry(self, *, project_id: str | None = None) -> bool:
        """Persist active geometry collection to SQLite if dirty. Returns True on success."""
        if self._active_image is None or self.geometry_repo is None:
            return False
        if not self.has_unsaved_changes():
            return True

        proj_id = project_id if project_id is not None else self._active_project_id
        try:
            if self.image_repo is not None:
                self.image_repo.upsert(self._active_image, project_id=proj_id)
            geometries = self.manager.list_geometries(include_hidden=True)
            definitions = self.manager.get_all_dimension_definitions()
            annotations = self.manager.get_all_annotations()
            self.geometry_repo.replace_image_geometry_state(
                self._active_image.image_id,
                geometries,
                definitions,
                annotations,
                image_metadata=self._active_image,
            )
        except Exception as exc:
            logger.error("Failed to save geometry for image '%s': %s", self._active_image.image_id, exc)
            self._emit_dirty_if_changed()
            return False

        self._saved_state = self._canonical_state()
        self._emit_dirty_if_changed()
        return True

    def discard_unsaved_changes(self) -> bool:
        """Discard in-memory modifications and reload the last persisted state for the active image."""
        self._acquisition_generation += 1
        if self._active_image is None:
            self.manager = GeometryManager()
            self._saved_state = self._canonical_state()
            self._after_mutation()
            return True

        current = self._active_image
        self._active_image = None
        return self.switch_active_image(current, save_pending=False)

    # ------------------------------------------------------------------
    # Optional Edge-Snapping Integration
    # ------------------------------------------------------------------

    def is_edge_snap_enabled(self) -> bool:
        """Return True if EdgeSnapController is attached and measurement snapping is enabled."""
        if self.edge_snap_controller is None:
            return False
        cfg = getattr(self.edge_snap_controller, "measurement_config", None)
        return bool(getattr(cfg, "enabled", False))

    def _raw_edge_snap_point(self, point: Point2D) -> tuple[Point2D, dict[str, Any]]:
        if self.edge_snap_controller is None or self.image_manager is None:
            return point, {"snapped": False}

        image_bgr = self.image_manager.active_image
        if image_bgr is None:
            return point, {"snapped": False}

        cfg = getattr(self.edge_snap_controller, "measurement_config", None)
        engine = getattr(self.edge_snap_controller, "engine", None)
        if cfg is None or engine is None or not getattr(cfg, "enabled", False):
            return point, {"snapped": False}

        res = engine.snap_point(image_bgr, point, config=cfg)
        if getattr(res, "is_success", False):
            return res.refined_point, {
                "snapped": True,
                "original": {"x": float(point.x), "y": float(point.y)},
                "confidence": float(getattr(res, "confidence", 0.0)),
                "method": str(getattr(res, "algorithm", "scharr_parabolic_1d")),
            }
        return point, {"snapped": False, "reason": str(getattr(res, "rejection_reason", ""))}

    def snap_point_optional(
        self,
        point: Point2D,
        *,
        enabled: bool = True,
        resolution: DraftingPointResolution | None = None,
    ) -> tuple[Point2D, dict[str, Any]]:
        """Optionally refine a point using EdgeSnapController while respecting active constraints."""
        if not enabled:
            return point, {"snapped": False}
        if resolution is not None:
            return ConstraintPipeline.apply_edge_snap_respecting_constraint(
                point,
                resolution,
                self._raw_edge_snap_point,
                edge_snap_enabled=True,
            )
        return self._raw_edge_snap_point(point)

    # ------------------------------------------------------------------
    # Geometry Operations (Delegated to GeometryManager)
    # ------------------------------------------------------------------

    def create_point(
        self,
        position: Point2D,
        *,
        label: str = "",
        color: str = "#38BDF8",
        snap: bool = False,
        select: bool = False,
        resolution: DraftingPointResolution | None = None,
    ) -> PointGeometry:
        pt, prov = self.snap_point_optional(position, enabled=snap, resolution=resolution)
        geom = PointGeometry(position=pt, label=label, color=color, snap_provenance=prov)
        created = self.manager.add_geometry(geom, select=select)
        self._after_mutation()
        assert isinstance(created, PointGeometry)
        return created

    def create_line(
        self,
        start: Point2D,
        end: Point2D,
        *,
        label: str = "",
        color: str = "#38BDF8",
        snap: bool = False,
        select: bool = False,
        start_resolution: DraftingPointResolution | None = None,
        end_resolution: DraftingPointResolution | None = None,
    ) -> LineGeometry:
        p1, prov1 = self.snap_point_optional(start, enabled=snap, resolution=start_resolution)
        p2, prov2 = self.snap_point_optional(end, enabled=snap, resolution=end_resolution)
        prov = {"start": prov1, "end": prov2} if snap else {}
        geom = LineGeometry(start=p1, end=p2, label=label, color=color, snap_provenance=prov)
        created = self.manager.add_geometry(geom, select=select)
        self._after_mutation()
        assert isinstance(created, LineGeometry)
        return created

    def create_circle_from_points(
        self,
        center: Point2D,
        edge_point: Point2D,
        *,
        label: str = "",
        color: str = "#38BDF8",
        snap_edge: bool = False,
        select: bool = False,
        edge_resolution: DraftingPointResolution | None = None,
    ) -> CircleGeometry:
        """Create a CircleGeometry preserving exact center while optionally snapping edge_point."""
        import math

        snapped_edge, prov = self.snap_point_optional(
            edge_point, enabled=snap_edge, resolution=edge_resolution
        )
        radius = math.hypot(snapped_edge.x - center.x, snapped_edge.y - center.y)
        geom = CircleGeometry(
            center=center, radius=radius, label=label, color=color, snap_provenance=prov
        )
        created = self.manager.add_geometry(geom, select=select)
        self._after_mutation()
        assert isinstance(created, CircleGeometry)
        return created

    def create_circle(
        self,
        center: Point2D,
        radius: float,
        *,
        label: str = "",
        color: str = "#38BDF8",
        snap_center: bool = False,
        select: bool = False,
    ) -> CircleGeometry:
        c, prov = self.snap_point_optional(center, enabled=snap_center)
        geom = CircleGeometry(center=c, radius=radius, label=label, color=color, snap_provenance=prov)
        created = self.manager.add_geometry(geom, select=select)
        self._after_mutation()
        assert isinstance(created, CircleGeometry)
        return created

    def create_rectangle(
        self,
        origin: Point2D,
        width: float,
        height: float,
        *,
        label: str = "",
        color: str = "#38BDF8",
        snap_origin: bool = False,
        select: bool = False,
        origin_resolution: DraftingPointResolution | None = None,
    ) -> RectangleGeometry:
        orig, prov = self.snap_point_optional(
            origin, enabled=snap_origin, resolution=origin_resolution
        )
        geom = RectangleGeometry(
            origin=orig, width=width, height=height, label=label, color=color, snap_provenance=prov
        )
        created = self.manager.add_geometry(geom, select=select)
        self._after_mutation()
        assert isinstance(created, RectangleGeometry)
        return created

    # ------------------------------------------------------------------
    # Exact Numeric Construction & Refinement (Phase 6.10.3)
    # ------------------------------------------------------------------

    def _resolve_construction_calibration(
        self, calibration: CalibrationSnapshot | None = None
    ) -> CalibrationSnapshot | None:
        snap, _ = self._active_calibration_snapshot_and_unit(calibration)
        return snap

    @staticmethod
    def _resolution_to_provenance(resolution: DraftingPointResolution) -> dict[str, Any]:
        """Record constraint provenance from an already-resolved DraftingPointResolution without raster snapping."""
        winner = resolution.winning_constraint
        resolved = {
            "x": float(resolution.resolved_position.x),
            "y": float(resolution.resolved_position.y),
        }
        if winner == WinningConstraint.OSNAP:
            mode = resolution.snap_result.snap_mode
            return {
                "snapped": True,
                "source": "osnap",
                "snap_mode": mode.value if mode is not None else "unknown",
                "geometry_id": resolution.snap_result.geometry_id,
                "resolved_px": resolved,
            }
        if winner == WinningConstraint.OST_INTERSECTION:
            ref_ids = (
                list(resolution.tracking_result.reference_ids)
                if resolution.tracking_result is not None
                else []
            )
            return {
                "snapped": True,
                "source": "ost_intersection",
                "reference_ids": ref_ids,
                "resolved_px": resolved,
            }
        if winner == WinningConstraint.OST_GUIDE:
            ref_ids = (
                list(resolution.tracking_result.reference_ids)
                if resolution.tracking_result is not None
                else []
            )
            axis = (
                resolution.tracking_result.axis.value
                if resolution.tracking_result is not None
                else "none"
            )
            return {
                "snapped": True,
                "source": "ost_guide",
                "axis": axis,
                "reference_ids": ref_ids,
                "resolved_px": resolved,
            }
        return {
            "snapped": False,
            "source": "raw_viewport_pick",
            "resolved_px": resolved,
        }

    def preview_numeric_point(
        self,
        position: Point2D,
        *,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        label: str = "",
        color: str = "#38BDF8",
        snap_position: bool = False,
        position_resolution: DraftingPointResolution | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.NUMERIC,
    ) -> ConstructionResult:
        """Build an exact PointGeometry preview without mutating GeometryManager."""
        if unit == MeasurementUnit.PIXEL and snap_position:
            p0, prov = self.snap_point_optional(
                position, enabled=True, resolution=position_resolution
            )
        elif position_resolution is not None:
            p0 = position
            prov = self._resolution_to_provenance(position_resolution)
        else:
            p0, prov = position, {}
        cal = self._resolve_construction_calibration(calibration)
        return self.constructor.construct_point(
            p0,
            unit=unit,
            calibration=cal,
            input_mode=input_mode,
            label=label,
            color=color,
            snap_provenance=prov,
        )

    def preview_numeric_line(
        self,
        start: Point2D,
        length: float,
        angle_deg: float,
        *,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        label: str = "",
        color: str = "#38BDF8",
        snap_start: bool = False,
        start_resolution: DraftingPointResolution | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.NUMERIC,
        angle_in_physical_space: bool = False,
    ) -> ConstructionResult:
        """Build an exact LineGeometry preview without mutating GeometryManager."""
        if snap_start:
            p0, prov0 = self.snap_point_optional(
                start, enabled=True, resolution=start_resolution
            )
            prov = {"start": prov0}
        elif start_resolution is not None:
            p0 = start
            prov = {"start": self._resolution_to_provenance(start_resolution)}
        else:
            p0 = start
            prov = {}
        cal = self._resolve_construction_calibration(calibration)
        return self.constructor.construct_line(
            p0,
            length,
            angle_deg,
            unit=unit,
            calibration=cal,
            input_mode=input_mode,
            angle_in_physical_space=angle_in_physical_space,
            label=label,
            color=color,
            snap_provenance=prov,
        )

    def capture_reference_line_snapshot(self, geometry_id: str) -> ReferenceLineSnapshot:
        """Capture an immutable point-in-time snapshot of an existing non-degenerate LineGeometry."""
        try:
            geom = self.manager.get_geometry(geometry_id)
        except KeyError as exc:
            raise GeometryConstructionError(
                ConstructionStatus.INVALID_PARAMETER,
                f"Reference geometry '{geometry_id}' does not exist.",
            ) from exc
        if not isinstance(geom, LineGeometry):
            raise GeometryConstructionError(
                ConstructionStatus.UNSUPPORTED_GEOMETRY_TYPE,
                f"Reference geometry '{geometry_id}' must be a LineGeometry, got {type(geom).__name__}.",
            )
        if not geom.visible:
            raise GeometryConstructionError(
                ConstructionStatus.INVALID_PARAMETER,
                f"Reference line '{geometry_id}' is hidden and cannot be selected.",
            )
        angle_res = compute_reference_line_angle(
            geom,
            LineAngleRelationship.PARALLEL,
            angle_in_physical_space=False,
        )
        active_img_id = self._active_image.image_id if self._active_image is not None else None
        return ReferenceLineSnapshot(
            geometry_id=geom.geometry_id,
            image_id=active_img_id,
            start=Point2D(geom.start.x, geom.start.y),
            end=Point2D(geom.end.x, geom.end.y),
            reference_orientation_deg=angle_res.reference_orientation_deg,
        )

    def _validate_reference_line_snapshot(self, reference: ReferenceLineSnapshot) -> LineGeometry:
        """Reject cross-image, deleted, non-line, or modified reference-line snapshots."""
        if not isinstance(reference, ReferenceLineSnapshot):
            raise GeometryConstructionError(
                ConstructionStatus.INVALID_PARAMETER,
                f"Expected ReferenceLineSnapshot, got {type(reference).__name__}.",
            )
        active_img_id = self._active_image.image_id if self._active_image is not None else None
        if reference.image_id != active_img_id:
            raise GeometryConstructionError(
                ConstructionStatus.INVALID_PARAMETER,
                f"Reference line '{reference.geometry_id}' belongs to image '{reference.image_id}', "
                f"not active image '{active_img_id}'.",
            )
        try:
            current = self.manager.get_geometry(reference.geometry_id)
        except KeyError as exc:
            raise GeometryConstructionError(
                ConstructionStatus.INVALID_PARAMETER,
                f"Reference line '{reference.geometry_id}' has been deleted.",
            ) from exc
        if not isinstance(current, LineGeometry):
            raise GeometryConstructionError(
                ConstructionStatus.UNSUPPORTED_GEOMETRY_TYPE,
                f"Reference geometry '{reference.geometry_id}' is no longer a LineGeometry.",
            )
        if not (
            math.isclose(current.start.x, reference.start.x, abs_tol=1e-12)
            and math.isclose(current.start.y, reference.start.y, abs_tol=1e-12)
            and math.isclose(current.end.x, reference.end.x, abs_tol=1e-12)
            and math.isclose(current.end.y, reference.end.y, abs_tol=1e-12)
        ):
            raise GeometryConstructionError(
                ConstructionStatus.INVALID_PARAMETER,
                f"Reference line '{reference.geometry_id}' was modified after snapshot acquisition.",
            )
        if (
            math.hypot(current.end.x - current.start.x, current.end.y - current.start.y)
            <= GeometryConstructionEngine.DEGENERATE_TOL
        ):
            raise GeometryConstructionError(
                ConstructionStatus.INVALID_PARAMETER,
                f"Reference line '{reference.geometry_id}' is degenerate (zero length).",
            )
        return current

    def preview_numeric_line_from_reference(
        self,
        start: Point2D,
        length: float,
        reference: ReferenceLineSnapshot,
        relationship: LineAngleRelationship | str,
        *,
        direction: int = 1,
        angular_offset_deg: float = 0.0,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        label: str = "",
        color: str = "#38BDF8",
        snap_start: bool = False,
        start_resolution: DraftingPointResolution | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.HYBRID,
        angle_in_physical_space: bool = False,
    ) -> ConstructionResult:
        """Preview exact line construction referenced to a validated LineGeometry snapshot."""
        self._validate_reference_line_snapshot(reference)
        if snap_start:
            p0, prov0 = self.snap_point_optional(
                start, enabled=True, resolution=start_resolution
            )
            prov = {"start": prov0}
        elif start_resolution is not None:
            p0 = start
            prov = {"start": self._resolution_to_provenance(start_resolution)}
        else:
            p0 = start
            prov = {}
        cal = self._resolve_construction_calibration(calibration)
        return self.constructor.construct_line_from_reference(
            p0,
            length,
            reference,
            relationship,
            direction=direction,
            angular_offset_deg=angular_offset_deg,
            unit=unit,
            calibration=cal,
            input_mode=input_mode,
            angle_in_physical_space=angle_in_physical_space,
            label=label,
            color=color,
            snap_provenance=prov,
        )

    def commit_numeric_line_from_reference(
        self,
        start: Point2D,
        length: float,
        reference: ReferenceLineSnapshot,
        relationship: LineAngleRelationship | str,
        *,
        direction: int = 1,
        angular_offset_deg: float = 0.0,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        label: str = "",
        color: str = "#38BDF8",
        snap_start: bool = False,
        select: bool = False,
        start_resolution: DraftingPointResolution | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.HYBRID,
        angle_in_physical_space: bool = False,
    ) -> LineGeometry:
        """Validate, construct, and commit a reference-angled LineGeometry in one Undo entry."""
        res = self.preview_numeric_line_from_reference(
            start,
            length,
            reference,
            relationship,
            direction=direction,
            angular_offset_deg=angular_offset_deg,
            unit=unit,
            calibration=calibration,
            label=label,
            color=color,
            snap_start=snap_start,
            start_resolution=start_resolution,
            input_mode=input_mode,
            angle_in_physical_space=angle_in_physical_space,
        )
        committed = self.commit_construction(res, select=select)
        assert isinstance(committed, LineGeometry)
        return committed

    def preview_numeric_circle(
        self,
        center: Point2D,
        *,
        radius: float | None = None,
        diameter: float | None = None,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        label: str = "",
        color: str = "#38BDF8",
        snap_center: bool = False,
        center_resolution: DraftingPointResolution | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.NUMERIC,
    ) -> ConstructionResult:
        """Build an exact CircleGeometry preview without mutating GeometryManager."""
        if snap_center:
            c0, prov = self.snap_point_optional(
                center, enabled=True, resolution=center_resolution
            )
        elif center_resolution is not None:
            c0 = center
            prov = {"center": self._resolution_to_provenance(center_resolution)}
        else:
            c0 = center
            prov = {}
        cal = self._resolve_construction_calibration(calibration)
        return self.constructor.construct_circle(
            c0,
            radius=radius,
            diameter=diameter,
            unit=unit,
            calibration=cal,
            input_mode=input_mode,
            label=label,
            color=color,
            snap_provenance=prov,
        )

    def preview_numeric_rectangle(
        self,
        origin: Point2D,
        width: float,
        height: float,
        *,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        label: str = "",
        color: str = "#38BDF8",
        snap_origin: bool = False,
        origin_resolution: DraftingPointResolution | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.NUMERIC,
    ) -> ConstructionResult:
        """Build an exact axis-aligned RectangleGeometry preview without mutating GeometryManager."""
        if snap_origin:
            o0, prov = self.snap_point_optional(
                origin, enabled=True, resolution=origin_resolution
            )
        elif origin_resolution is not None:
            o0 = origin
            prov = self._resolution_to_provenance(origin_resolution)
        else:
            o0 = origin
            prov = {}
        cal = self._resolve_construction_calibration(calibration)
        return self.constructor.construct_rectangle(
            o0,
            width,
            height,
            unit=unit,
            calibration=cal,
            input_mode=input_mode,
            label=label,
            color=color,
            snap_provenance=prov,
        )

    def preview_refine_geometry(
        self,
        geometry_id: str,
        *,
        x: float | None = None,
        y: float | None = None,
        start_x: float | None = None,
        start_y: float | None = None,
        length: float | None = None,
        angle_deg: float | None = None,
        center_x: float | None = None,
        center_y: float | None = None,
        radius: float | None = None,
        diameter: float | None = None,
        origin_x: float | None = None,
        origin_y: float | None = None,
        width: float | None = None,
        height: float | None = None,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.HYBRID,
        angle_in_physical_space: bool = False,
    ) -> ConstructionResult:
        """Preview exact numeric refinement of an existing geometry without mutating GeometryManager."""
        existing = self.manager.get_geometry(geometry_id)
        if existing is None:
            raise KeyError(f"Unknown geometry_id: '{geometry_id}'.")
        cal = self._resolve_construction_calibration(calibration)
        if isinstance(existing, PointGeometry):
            return self.constructor.refine_point(
                existing,
                x=x,
                y=y,
                unit=unit,
                calibration=cal,
                input_mode=input_mode,
            )
        if isinstance(existing, LineGeometry):
            return self.constructor.refine_line(
                existing,
                start_x=start_x,
                start_y=start_y,
                length=length,
                angle_deg=angle_deg,
                unit=unit,
                calibration=cal,
                input_mode=input_mode,
                angle_in_physical_space=angle_in_physical_space,
            )
        if isinstance(existing, CircleGeometry):
            return self.constructor.refine_circle(
                existing,
                center_x=center_x,
                center_y=center_y,
                radius=radius,
                diameter=diameter,
                unit=unit,
                calibration=cal,
                input_mode=input_mode,
            )
        if isinstance(existing, RectangleGeometry):
            return self.constructor.refine_rectangle(
                existing,
                origin_x=origin_x,
                origin_y=origin_y,
                width=width,
                height=height,
                unit=unit,
                calibration=cal,
                input_mode=input_mode,
            )
        raise GeometryConstructionError(
            ConstructionStatus.UNSUPPORTED_GEOMETRY_TYPE,
            f"Exact refinement is not supported for geometry type '{existing.geometry_type.value}'.",
        )

    @staticmethod
    def _geometries_numerically_identical(a: GeometryObject, b: GeometryObject) -> bool:
        if type(a) is not type(b):
            return False
        if isinstance(a, PointGeometry) and isinstance(b, PointGeometry):
            return a.position == b.position and a.snap_provenance == b.snap_provenance
        if isinstance(a, LineGeometry) and isinstance(b, LineGeometry):
            return a.start == b.start and a.end == b.end and a.snap_provenance == b.snap_provenance
        if isinstance(a, CircleGeometry) and isinstance(b, CircleGeometry):
            return (
                a.center == b.center
                and a.radius == b.radius
                and a.snap_provenance == b.snap_provenance
            )
        if isinstance(a, RectangleGeometry) and isinstance(b, RectangleGeometry):
            return (
                a.origin == b.origin
                and a.width == b.width
                and a.height == b.height
                and a.snap_provenance == b.snap_provenance
            )
        return False

    def commit_construction(
        self,
        result: ConstructionResult,
        *,
        select: bool = False,
    ) -> GeometryObject:
        """Commit a validated ConstructionResult in one undoable operation."""
        if result.status != ConstructionStatus.VALID:
            raise GeometryConstructionError(
                result.status,
                f"Cannot commit construction with status '{result.status.value}'.",
            )
        existing: GeometryObject | None = None
        try:
            existing = self.manager.get_geometry(result.geometry.geometry_id)
        except KeyError:
            existing = None
        if existing is not None:
            if self._geometries_numerically_identical(existing, result.geometry):
                return existing
            committed = self.manager.update_geometry(result.geometry)
        else:
            committed = self.manager.add_geometry(result.geometry, select=select)
        self._after_mutation()
        return committed

    def commit_numeric_point(
        self,
        position: Point2D,
        *,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        label: str = "",
        color: str = "#38BDF8",
        snap_position: bool = False,
        select: bool = False,
        position_resolution: DraftingPointResolution | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.NUMERIC,
    ) -> PointGeometry:
        res = self.preview_numeric_point(
            position,
            unit=unit,
            calibration=calibration,
            label=label,
            color=color,
            snap_position=snap_position,
            position_resolution=position_resolution,
            input_mode=input_mode,
        )
        committed = self.commit_construction(res, select=select)
        assert isinstance(committed, PointGeometry)
        return committed

    def commit_numeric_line(
        self,
        start: Point2D,
        length: float,
        angle_deg: float,
        *,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        label: str = "",
        color: str = "#38BDF8",
        snap_start: bool = False,
        select: bool = False,
        start_resolution: DraftingPointResolution | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.NUMERIC,
        angle_in_physical_space: bool = False,
    ) -> LineGeometry:
        res = self.preview_numeric_line(
            start,
            length,
            angle_deg,
            unit=unit,
            calibration=calibration,
            label=label,
            color=color,
            snap_start=snap_start,
            start_resolution=start_resolution,
            input_mode=input_mode,
            angle_in_physical_space=angle_in_physical_space,
        )
        committed = self.commit_construction(res, select=select)
        assert isinstance(committed, LineGeometry)
        return committed

    def commit_numeric_circle(
        self,
        center: Point2D,
        *,
        radius: float | None = None,
        diameter: float | None = None,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        label: str = "",
        color: str = "#38BDF8",
        snap_center: bool = False,
        select: bool = False,
        center_resolution: DraftingPointResolution | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.NUMERIC,
    ) -> CircleGeometry:
        res = self.preview_numeric_circle(
            center,
            radius=radius,
            diameter=diameter,
            unit=unit,
            calibration=calibration,
            label=label,
            color=color,
            snap_center=snap_center,
            center_resolution=center_resolution,
            input_mode=input_mode,
        )
        committed = self.commit_construction(res, select=select)
        assert isinstance(committed, CircleGeometry)
        return committed

    def commit_numeric_rectangle(
        self,
        origin: Point2D,
        width: float,
        height: float,
        *,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        label: str = "",
        color: str = "#38BDF8",
        snap_origin: bool = False,
        select: bool = False,
        origin_resolution: DraftingPointResolution | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.NUMERIC,
    ) -> RectangleGeometry:
        res = self.preview_numeric_rectangle(
            origin,
            width,
            height,
            unit=unit,
            calibration=calibration,
            label=label,
            color=color,
            snap_origin=snap_origin,
            origin_resolution=origin_resolution,
            input_mode=input_mode,
        )
        committed = self.commit_construction(res, select=select)
        assert isinstance(committed, RectangleGeometry)
        return committed

    def refine_geometry(
        self,
        geometry_id: str,
        *,
        x: float | None = None,
        y: float | None = None,
        start_x: float | None = None,
        start_y: float | None = None,
        length: float | None = None,
        angle_deg: float | None = None,
        center_x: float | None = None,
        center_y: float | None = None,
        radius: float | None = None,
        diameter: float | None = None,
        origin_x: float | None = None,
        origin_y: float | None = None,
        width: float | None = None,
        height: float | None = None,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.HYBRID,
        angle_in_physical_space: bool = False,
    ) -> GeometryObject:
        res = self.preview_refine_geometry(
            geometry_id,
            x=x,
            y=y,
            start_x=start_x,
            start_y=start_y,
            length=length,
            angle_deg=angle_deg,
            center_x=center_x,
            center_y=center_y,
            radius=radius,
            diameter=diameter,
            origin_x=origin_x,
            origin_y=origin_y,
            width=width,
            height=height,
            unit=unit,
            calibration=calibration,
            input_mode=input_mode,
            angle_in_physical_space=angle_in_physical_space,
        )
        return self.commit_construction(res)

    def update_geometry(self, geometry: GeometryObject) -> GeometryObject:
        updated = self.manager.update_geometry(geometry)
        self._after_mutation()
        return updated

    def delete_geometry(self, geometry_id: str) -> bool:
        deleted = self.manager.delete_geometry(geometry_id)
        self._after_mutation()
        return deleted

    def delete_geometries(self, geometry_ids: list[str] | tuple[str, ...] | set[str]) -> list[str]:
        """Delete all unlocked geometries in `geometry_ids` as one undoable operation."""
        deleted_ids = self.manager.delete_geometries(geometry_ids)
        if deleted_ids:
            self._after_mutation()
        return deleted_ids

    def delete_selected_geometries(self) -> list[str]:
        """Delete all currently selected unlocked geometries as one undoable operation."""
        return self.delete_geometries(self.manager.selected_ids)

    def move_geometry(self, geometry_id: str, dx: float, dy: float) -> GeometryObject:
        moved = self.manager.move_geometry(geometry_id, dx, dy)
        self._after_mutation()
        return moved

    def resize_geometry(
        self,
        geometry_id: str,
        handle_index: int,
        new_point: Point2D,
        *,
        snap: bool = False,
        resolution: DraftingPointResolution | None = None,
    ) -> GeometryObject:
        pt, prov = self.snap_point_optional(new_point, enabled=snap, resolution=resolution)
        resized = self.manager.resize_geometry(
            geometry_id,
            handle_index,
            pt,
            snap_provenance=prov if (snap or resolution is not None) else None,
        )
        self._after_mutation()
        return resized

    def update_properties(
        self,
        geometry_id: str,
        *,
        label: str | None = None,
        color: str | None = None,
        snap_provenance: dict[str, Any] | None = None,
        appearance: GeometryAppearance | None = None,
        line_width_px: float | None = None,
        line_pattern: GeometryLinePattern | str | None = None,
        opacity: float | None = None,
    ) -> GeometryObject:
        before = self.manager.get_geometry(geometry_id)
        updated = self.manager.update_properties(
            geometry_id,
            label=label,
            color=color,
            snap_provenance=snap_provenance,
            appearance=appearance,
            line_width_px=line_width_px,
            line_pattern=line_pattern,
            opacity=opacity,
        )
        if (
            updated.label == before.label
            and updated.color == before.color
            and updated.snap_provenance == before.snap_provenance
            and updated.appearance == before.appearance
        ):
            return updated
        self._after_mutation()
        return updated

    def assign_reference_dimension(
        self,
        geometry_id: str,
        assignment: ReferenceDimensionAssignment,
        *,
        calibration: CalibrationSnapshot | None = None,
    ) -> GeometryObject:
        """Assign or update traceable reference-dimension metadata without altering geometry or calibration."""
        if not isinstance(assignment, ReferenceDimensionAssignment):
            raise ValueError("assignment must be a ReferenceDimensionAssignment instance.")

        cal_snap = self._resolve_construction_calibration(calibration)
        resolved = ReferenceDimensionAssignment(
            assigned_value=assignment.assigned_value,
            unit=assignment.unit,
            dimension_property=assignment.dimension_property,
            reference_id=assignment.reference_id,
            reference_description=assignment.reference_description,
            reference_source=assignment.reference_source,
            certificate_reference=assignment.certificate_reference,
            reference_uncertainty=assignment.reference_uncertainty,
            assigned_at=assignment.assigned_at,
            operator_identity=assignment.operator_identity,
            calibration_id=(
                assignment.calibration_id
                if assignment.calibration_id is not None
                else (cal_snap.calibration_id if cal_snap is not None else None)
            ),
            calibration_version=(
                assignment.calibration_version
                if assignment.calibration_version is not None
                else (cal_snap.version if cal_snap is not None else None)
            ),
        )
        before = self.manager.get_geometry(geometry_id)
        updated = self.manager.set_reference_dimension(geometry_id, resolved)
        if (
            before.reference_dimension is not None
            and updated.reference_dimension is not None
            and before.reference_dimension.semantic_key()
            == updated.reference_dimension.semantic_key()
        ):
            return updated
        self._after_mutation()
        return updated

    def clear_reference_dimension(self, geometry_id: str) -> GeometryObject:
        """Clear any ReferenceDimensionAssignment on `geometry_id` in one undoable operation."""
        before = self.manager.get_geometry(geometry_id)
        updated = self.manager.set_reference_dimension(geometry_id, None)
        if before.reference_dimension is None and updated.reference_dimension is None:
            return updated
        self._after_mutation()
        return updated

    def set_visibility(self, geometry_id: str, visible: bool) -> GeometryObject:
        updated = self.manager.set_visibility(geometry_id, visible)
        self._after_mutation()
        return updated

    def set_locked(self, geometry_id: str, locked: bool) -> GeometryObject:
        updated = self.manager.set_locked(geometry_id, locked)
        self._after_mutation()
        return updated

    def get_geometry(self, geometry_id: str) -> GeometryObject:
        return self.manager.get_geometry(geometry_id)

    def list_geometries(self, *, include_hidden: bool = True) -> list[GeometryObject]:
        return self.manager.list_geometries(include_hidden=include_hidden)

    # ------------------------------------------------------------------
    # Read-Only Reference Acquisition Interface (Phase 6.5.2)
    # ------------------------------------------------------------------

    def _is_active_image_identity_valid(self) -> bool:
        if self._active_image is None or not self._active_image.image_id.strip():
            return False
        if (
            self._last_identity_validation is not None
            and not self._last_identity_validation.is_valid
            and self._last_identity_validation.status != ImageIdentityStatus.UNVERIFIABLE
        ):
            return False
        return True

    def _require_active_image_id(self, expected_image_id: str | None = None) -> str:
        if not self._is_active_image_identity_valid() or self._active_image is None:
            raise GeometryReferenceImageError(
                "No valid active source image is loaded for geometric reference acquisition."
            )
        active_id = self._active_image.image_id
        if expected_image_id is not None and expected_image_id != active_id:
            raise GeometryReferenceImageError(
                f"Source image identity mismatch: requested {expected_image_id!r}, "
                f"active image is {active_id!r}."
            )
        return active_id

    def begin_reference_acquisition(
        self,
        *,
        image_id: str | None = None,
    ) -> ReferenceAcquisitionContext:
        """Create a transient, read-only reference acquisition context for the active image.

        Switching images or discarding changes automatically invalidates the returned context.
        """
        active_id = self._require_active_image_id(image_id)
        return ReferenceAcquisitionContext(
            image_id=active_id,
            generation=self._acquisition_generation,
            geometries_provider=lambda: self.manager.list_geometries(include_hidden=False),
            active_state_provider=lambda: (
                self.active_image_id,
                self._acquisition_generation,
                self._is_active_image_identity_valid(),
            ),
        )

    def invalidate_reference_acquisition_context(self) -> None:
        """Invalidate any open temporary reference acquisition contexts without persisting state."""
        self._acquisition_generation += 1

    def list_reference_geometries(
        self,
        *,
        image_id: str | None = None,
        exclude_locked: bool = False,
        excluded_geometry_ids: Collection[str] = (),
    ) -> tuple[GeometryObject, ...]:
        """Return an immutable tuple of deep-copied eligible reference geometries on the active image."""
        self._require_active_image_id(image_id)
        return _domain_list_eligible_reference_geometries(
            self.manager.list_geometries(include_hidden=False),
            exclude_locked=exclude_locked,
            excluded_geometry_ids=excluded_geometry_ids,
        )

    def generate_reference_candidates(
        self,
        cursor_img: Point2D,
        settings: SnapSettings,
        *,
        image_id: str | None = None,
        reference_point: Point2D | None = None,
        excluded_geometry_ids: Collection[str] = (),
    ) -> tuple[SnapCandidate, ...]:
        """Generate eligible OSNAP candidates in source-image coordinates for the active image."""
        self._require_active_image_id(image_id)
        return _domain_generate_reference_candidates(
            self.manager.list_geometries(include_hidden=False),
            cursor_img,
            settings,
            reference_point=reference_point,
            excluded_geometry_ids=excluded_geometry_ids,
        )

    def acquire_geometry_reference(
        self,
        candidate: SnapCandidate,
        *,
        image_id: str | None = None,
        provenance: Mapping[str, Any] | None = None,
    ) -> AcquiredGeometryReference:
        """Acquire an immutable ``AcquiredGeometryReference`` from a validated candidate."""
        active_id = self._require_active_image_id(image_id)
        return _domain_acquire_geometry_reference(
            candidate,
            self.manager.list_geometries(include_hidden=True),
            active_image_id=active_id,
            expected_image_id=image_id,
            provenance=provenance,
        )

    def resolve_geometry_reference(
        self,
        cursor_img: Point2D,
        settings: SnapSettings,
        *,
        image_id: str | None = None,
        transform: CoordinateTransform | None = None,
        reference_point: Point2D | None = None,
        excluded_geometry_ids: Collection[str] = (),
        provenance: Mapping[str, Any] | None = None,
    ) -> AcquiredGeometryReference | None:
        """Resolve and acquire the winning geometric reference at ``cursor_img`` on the active image."""
        active_id = self._require_active_image_id(image_id)
        return _domain_resolve_geometry_reference(
            self.manager.list_geometries(include_hidden=True),
            cursor_img,
            settings,
            active_image_id=active_id,
            expected_image_id=image_id,
            transform=transform,
            reference_point=reference_point,
            excluded_geometry_ids=excluded_geometry_ids,
            provenance=provenance,
        )

    @property
    def selected_ids(self) -> list[str]:
        return self.manager.selected_ids

    def select_geometry(self, geometry_id: str, *, multi: bool = False) -> bool:
        ok = self.manager.select(geometry_id, multi=multi)
        if ok:
            self.selection_changed.emit(self.manager.selected_ids)
        return ok

    def deselect_geometry(self, geometry_id: str) -> None:
        self.manager.deselect(geometry_id)
        self.selection_changed.emit(self.manager.selected_ids)

    def clear_selection(self) -> None:
        self.manager.clear_selection()
        self.selection_changed.emit(self.manager.selected_ids)

    # ------------------------------------------------------------------
    # Undo / Redo
    # ------------------------------------------------------------------

    @property
    def can_undo(self) -> bool:
        return self.manager.can_undo

    @property
    def can_redo(self) -> bool:
        return self.manager.can_redo

    def undo(self) -> bool:
        ok = self.manager.undo()
        if ok:
            self._after_mutation()
        return ok

    def redo(self) -> bool:
        ok = self.manager.redo()
        if ok:
            self._after_mutation()
        return ok

    # ------------------------------------------------------------------
    # Calibration & Dimension Recalculation
    # ------------------------------------------------------------------

    def _active_calibration_snapshot_and_unit(
        self,
        calibration: CalibrationSnapshot | None = None,
        target_unit: MeasurementUnit | None = None,
    ) -> tuple[CalibrationSnapshot | None, MeasurementUnit]:
        if calibration is not None:
            snap = calibration if calibration.is_valid else None
            unit = target_unit if target_unit is not None else MeasurementUnit.MICROMETER
            return snap, unit

        if self.calibration_engine is None:
            return None, target_unit or MeasurementUnit.PIXEL

        unit = (
            target_unit
            if target_unit is not None
            else getattr(self.calibration_engine, "effective_unit", MeasurementUnit.MICROMETER)
        )
        if not getattr(self.calibration_engine, "is_calibration_valid", False):
            return None, unit
        snap = getattr(self.calibration_engine, "active_snapshot", None)
        if snap is not None and not snap.is_valid:
            snap = None
        return snap, unit

    def calculate_dimension(
        self,
        dimension_type: GeometryDimensionType,
        geometry_ids: tuple[str, ...] | list[str],
        *,
        calibration: CalibrationSnapshot | None = None,
        target_unit: MeasurementUnit | None = None,
    ) -> GeometryDimension:
        """Compute a derived dimension using the active (or supplied) calibration."""
        snap, unit = self._active_calibration_snapshot_and_unit(calibration, target_unit)
        objs = list(
            normalize_dimension_geometries(
                dimension_type,
                [self.manager.get_geometry(gid) for gid in geometry_ids],
            )
        )

        if dimension_type == GeometryDimensionType.POINT_TO_POINT_DISTANCE and len(objs) == 2:
            if isinstance(objs[0], PointGeometry) and isinstance(objs[1], PointGeometry):
                return self.calculator.point_to_point_distance(objs[0], objs[1], snap, unit)
        elif dimension_type == GeometryDimensionType.LINE_LENGTH and len(objs) == 1:
            if isinstance(objs[0], LineGeometry):
                return self.calculator.line_length(objs[0], snap, unit)
        elif dimension_type == GeometryDimensionType.LINE_ORIENTATION and len(objs) == 1:
            if isinstance(objs[0], LineGeometry):
                return self.calculator.line_orientation(objs[0])
        elif dimension_type == GeometryDimensionType.CIRCLE_RADIUS and len(objs) == 1:
            if isinstance(objs[0], CircleGeometry):
                return self.calculator.circle_radius(objs[0], snap, unit)
        elif dimension_type == GeometryDimensionType.CIRCLE_DIAMETER and len(objs) == 1:
            if isinstance(objs[0], CircleGeometry):
                return self.calculator.circle_diameter(objs[0], snap, unit)
        elif dimension_type == GeometryDimensionType.CIRCLE_CENTER_DISTANCE and len(objs) == 2:
            if isinstance(objs[0], CircleGeometry) and isinstance(objs[1], CircleGeometry):
                return self.calculator.circle_center_distance(objs[0], objs[1], snap, unit)
        elif dimension_type == GeometryDimensionType.CIRCLE_EDGE_CLEARANCE and len(objs) == 2:
            if isinstance(objs[0], CircleGeometry) and isinstance(objs[1], CircleGeometry):
                return self.calculator.circle_edge_clearance(objs[0], objs[1], snap, unit)
        elif dimension_type == GeometryDimensionType.POINT_TO_LINE_DISTANCE and len(objs) == 2:
            if isinstance(objs[0], PointGeometry) and isinstance(objs[1], LineGeometry):
                return self.calculator.point_to_line_distance(objs[0], objs[1], snap, unit)
        elif dimension_type == GeometryDimensionType.PARALLEL_LINE_SEPARATION and len(objs) == 2:
            if isinstance(objs[0], LineGeometry) and isinstance(objs[1], LineGeometry):
                return self.calculator.parallel_line_separation(objs[0], objs[1], snap, unit)
        elif dimension_type == GeometryDimensionType.LINE_TO_LINE_ANGLE and len(objs) == 2:
            if isinstance(objs[0], LineGeometry) and isinstance(objs[1], LineGeometry):
                return self.calculator.line_to_line_angle(objs[0], objs[1])
        elif dimension_type == GeometryDimensionType.RECTANGLE_WIDTH and len(objs) == 1:
            if isinstance(objs[0], RectangleGeometry):
                return self.calculator.rectangle_width(objs[0], snap, unit)
        elif dimension_type == GeometryDimensionType.RECTANGLE_HEIGHT and len(objs) == 1:
            if isinstance(objs[0], RectangleGeometry):
                return self.calculator.rectangle_height(objs[0], snap, unit)
        elif dimension_type == GeometryDimensionType.RECTANGLE_AREA and len(objs) == 1:
            if isinstance(objs[0], RectangleGeometry):
                return self.calculator.rectangle_area(objs[0], snap, unit)
        elif dimension_type == GeometryDimensionType.RECTANGLE_PERIMETER and len(objs) == 1:
            if isinstance(objs[0], RectangleGeometry):
                return self.calculator.rectangle_perimeter(objs[0], snap, unit)

        raise ValueError(
            f"Incompatible geometry types for dimension {dimension_type.value}: {geometry_ids}"
        )

    def recalculate_all_dimensions(
        self,
        *,
        calibration: CalibrationSnapshot | None = None,
        target_unit: MeasurementUnit | None = None,
        emit_signal: bool = True,
    ) -> list[GeometryDimension]:
        """Recalculate intrinsic and user-defined dimensions without altering coordinates."""
        snap, unit = self._active_calibration_snapshot_and_unit(calibration, target_unit)
        results: list[GeometryDimension] = []
        for g in self.manager.list_geometries(include_hidden=True):
            if isinstance(g, LineGeometry):
                results.append(self.calculator.line_length(g, snap, unit))
                results.append(self.calculator.line_orientation(g))
            elif isinstance(g, CircleGeometry):
                results.append(self.calculator.circle_radius(g, snap, unit))
                results.append(self.calculator.circle_diameter(g, snap, unit))
            elif isinstance(g, RectangleGeometry):
                results.append(self.calculator.rectangle_width(g, snap, unit))
                results.append(self.calculator.rectangle_height(g, snap, unit))
                results.append(self.calculator.rectangle_area(g, snap, unit))
                results.append(self.calculator.rectangle_perimeter(g, snap, unit))

        for defn in self.manager.get_all_dimension_definitions():
            results.append(self._evaluate_definition(defn, snap, unit))

        self._cached_dimensions = results
        if emit_signal:
            self.dimensions_recalculated.emit(results)
        return results

    def _evaluate_definition(
        self,
        defn: GeometryDimensionDefinition,
        snap: CalibrationSnapshot | None,
        unit: MeasurementUnit,
    ) -> GeometryDimension:
        ref_check = self.manager.validate_dimension_references(defn.definition_id)
        is_valid_ref, reason = ref_check.get(defn.definition_id, (False, "Unknown reference"))
        if not is_valid_ref:
            return GeometryDimension(
                dimension_type=defn.dimension_type,
                source_geometry_ids=defn.source_geometry_ids,
                pixel_value=None,
                physical_value=None,
                unit=MeasurementUnit.PIXEL.value,
                calibration_reference=None,
                status=DimensionStatus.INVALID_REFERENCE,
                metadata={"reason": reason},
                definition_id=defn.definition_id,
                label=defn.label,
                visible=defn.visible,
            )

        raw_dim = self.calculate_dimension(
            defn.dimension_type,
            defn.source_geometry_ids,
            calibration=snap,
            target_unit=unit,
        )
        return GeometryDimension(
            dimension_type=raw_dim.dimension_type,
            source_geometry_ids=raw_dim.source_geometry_ids,
            pixel_value=raw_dim.pixel_value,
            physical_value=raw_dim.physical_value,
            unit=raw_dim.unit,
            calibration_reference=raw_dim.calibration_reference,
            status=raw_dim.status,
            metadata=raw_dim.metadata,
            dimension_id=raw_dim.dimension_id,
            definition_id=defn.definition_id,
            label=defn.label,
            visible=defn.visible,
        )

    # ------------------------------------------------------------------
    # Persistent Dimension Definition Operations
    # ------------------------------------------------------------------

    def create_dimension_definition(
        self,
        dimension_type: GeometryDimensionType,
        source_geometry_ids: tuple[str, ...] | list[str],
        *,
        label: str = "",
        visible: bool = True,
    ) -> GeometryDimensionDefinition:
        """Create and register a persistent derived dimension definition."""
        norm_objs = normalize_dimension_geometries(
            dimension_type,
            [self.manager.get_geometry(gid) for gid in source_geometry_ids],
        )
        norm_ids = tuple(o.geometry_id for o in norm_objs)
        defn = GeometryDimensionDefinition(
            dimension_type=dimension_type,
            source_geometry_ids=norm_ids,
            label=label,
            visible=visible,
        )
        created = self.manager.add_dimension_definition(defn, validate_references=True)
        self.manager.add_annotation(
            create_default_annotation(created),
            validate_definition=True,
            record_undo=False,
        )
        self._after_mutation()
        return created

    def update_dimension_definition(
        self,
        definition_id: str,
        *,
        label: str | None = None,
        visible: bool | None = None,
        sort_order: int | None = None,
    ) -> GeometryDimensionDefinition:
        before = self.manager.get_dimension_definition(definition_id)
        updated = self.manager.update_dimension_definition(
            definition_id, label=label, visible=visible, sort_order=sort_order
        )
        if (
            updated.label == before.label
            and updated.visible == before.visible
            and updated.sort_order == before.sort_order
        ):
            return updated
        self._after_mutation()
        return updated

    def delete_dimension_definition(self, definition_id: str) -> bool:
        deleted = self.manager.delete_dimension_definition(definition_id)
        self._after_mutation()
        return deleted

    def get_dimension_definition(self, definition_id: str) -> GeometryDimensionDefinition:
        return self.manager.get_dimension_definition(definition_id)

    def list_dimension_definitions(self) -> list[GeometryDimensionDefinition]:
        return self.manager.get_all_dimension_definitions()

    def list_defined_dimension_results(self) -> list[GeometryDimension]:
        """Return calculated results for all persistent dimension definitions."""
        return [d for d in self._cached_dimensions if d.definition_id is not None]

    # ------------------------------------------------------------------
    # Persistent Dimension Annotation Placement Operations
    # ------------------------------------------------------------------

    @property
    def selected_annotation_id(self) -> str | None:
        return self._selected_annotation_id

    def select_annotation(self, annotation_id: str | None) -> bool:
        """Select a single visible annotation independently of geometry selection."""
        if annotation_id is None:
            if self._selected_annotation_id is not None:
                self._selected_annotation_id = None
                self.annotation_selection_changed.emit(None)
            return True
        ann = self.manager.get_annotation(annotation_id)
        defn = self.manager.get_dimension_definition(ann.definition_id)
        if not ann.visible or not defn.visible:
            return False
        if self._selected_annotation_id != ann.annotation_id:
            self._selected_annotation_id = ann.annotation_id
            self.annotation_selection_changed.emit(ann.annotation_id)
        return True

    def get_annotation(self, annotation_id: str) -> GeometryDimensionAnnotation:
        return self.manager.get_annotation(annotation_id)

    def get_annotation_for_definition(
        self, definition_id: str
    ) -> GeometryDimensionAnnotation | None:
        return self.manager.get_annotation_for_definition(definition_id)

    def list_annotations(self) -> list[GeometryDimensionAnnotation]:
        return self.manager.get_all_annotations()

    def update_annotation(
        self,
        annotation_id: str,
        *,
        offset_x: float | None = None,
        offset_y: float | None = None,
        text_offset_x: float | None = None,
        text_offset_y: float | None = None,
        leader_angle_deg: object = _UNSET,
        locked: bool | None = None,
        visible: bool | None = None,
    ) -> GeometryDimensionAnnotation:
        before = self.manager.get_annotation(annotation_id)
        updated = self.manager.update_annotation(
            annotation_id,
            offset_x=offset_x,
            offset_y=offset_y,
            text_offset_x=text_offset_x,
            text_offset_y=text_offset_y,
            leader_angle_deg=leader_angle_deg,
            locked=locked,
            visible=visible,
        )
        if updated == before:
            return updated
        self._after_mutation()
        return updated

    def displace_annotation(
        self,
        annotation_id: str,
        drag_kind: str,
        dx: float,
        dy: float,
    ) -> GeometryDimensionAnnotation:
        """Commit a single completed annotation drag (label or graphics) in source-image space."""
        ann = self.manager.get_annotation(annotation_id)
        if drag_kind == "text_label":
            return self.update_annotation(
                annotation_id,
                text_offset_x=ann.text_offset_x + dx,
                text_offset_y=ann.text_offset_y + dy,
            )
        return self.update_annotation(
            annotation_id,
            offset_x=ann.offset_x + dx,
            offset_y=ann.offset_y + dy,
        )

    def reset_annotation_placement(self, annotation_id: str) -> GeometryDimensionAnnotation:
        before = self.manager.get_annotation(annotation_id)
        updated = self.manager.reset_annotation_placement(annotation_id)
        if updated == before:
            return updated
        self._after_mutation()
        return updated

    def set_annotation_visibility(
        self, annotation_id: str, visible: bool
    ) -> GeometryDimensionAnnotation:
        before = self.manager.get_annotation(annotation_id)
        updated = self.manager.set_annotation_visibility(annotation_id, visible)
        if updated == before:
            return updated
        self._after_mutation()
        return updated

    def set_annotation_locked(
        self, annotation_id: str, locked: bool
    ) -> GeometryDimensionAnnotation:
        before = self.manager.get_annotation(annotation_id)
        updated = self.manager.set_annotation_locked(annotation_id, locked)
        if updated == before:
            return updated
        self._after_mutation()
        return updated

    def generate_annotation_geometry(self, definition_id: str) -> GeneratedAnnotationGeometry:
        """Generate source-image annotation primitives for a single dimension definition."""
        defn = self.manager.get_dimension_definition(definition_id)
        ann = self.manager.get_annotation_for_definition(definition_id)
        if ann is None:
            ann = create_default_annotation(defn)
        res = next(
            (d for d in self._cached_dimensions if d.definition_id == definition_id),
            None,
        )
        if res is None:
            snap, unit = self._active_calibration_snapshot_and_unit()
            res = self._evaluate_definition(defn, snap, unit)
        return self.annotation_generator.generate(
            self.manager.list_geometries(include_hidden=True),
            defn,
            res,
            ann,
        )

    def generate_annotation_geometries(self) -> list[GeneratedAnnotationGeometry]:
        """Generate source-image annotation primitives for all defined dimensions."""
        geoms = self.manager.list_geometries(include_hidden=True)
        res_by_def = {
            d.definition_id: d for d in self._cached_dimensions if d.definition_id is not None
        }
        out: list[GeneratedAnnotationGeometry] = []
        for defn in self.manager.get_all_dimension_definitions():
            ann = self.manager.get_annotation_for_definition(defn.definition_id)
            if ann is None:
                ann = create_default_annotation(defn)
            res = res_by_def.get(defn.definition_id)
            if res is None:
                snap, unit = self._active_calibration_snapshot_and_unit()
                res = self._evaluate_definition(defn, snap, unit)
            out.append(self.annotation_generator.generate(geoms, defn, res, ann))
        return out

    def on_calibration_changed(
        self,
        calibration: CalibrationSnapshot | None = None,
        target_unit: MeasurementUnit | None = None,
    ) -> list[GeometryDimension]:
        """Handle calibration change/invalidation by recalculating physical dimensions only."""
        return self.recalculate_all_dimensions(calibration=calibration, target_unit=target_unit)
