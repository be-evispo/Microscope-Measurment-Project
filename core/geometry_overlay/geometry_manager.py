"""In-memory Geometry Overlay Manager with CRUD, hit-testing, and Undo/Redo.

Operates strictly in source-image coordinates and remains independent of
PySide6, database models, and MeasurementEngine.
"""

from __future__ import annotations

import copy
import math
from typing import Any

from core.geometry_overlay.geometry_models import (
    SYMMETRIC_DIMENSION_TYPES,
    CircleGeometry,
    GeometryAppearance,
    GeometryDimensionAnnotation,
    GeometryDimensionDefinition,
    GeometryLinePattern,
    GeometryObject,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    ReferenceDimensionAssignment,
    default_annotation_placement,
    validate_dimension_compatibility,
)
from core.measurement.coordinate_transform import Point2D
from core.measurement.geometry import euclidean_distance, point_to_segment_distance

_UNSET = object()


class GeometryLockedError(ValueError):
    """Raised when an editing operation targets a locked geometry object."""


class AnnotationLockedError(GeometryLockedError):
    """Raised when a placement edit targets a locked dimension annotation."""


class GeometryManager:
    """Manages active geometry overlay objects, selection, editing, and Undo/Redo."""

    def __init__(self, max_undo_depth: int = 100) -> None:
        self._objects: list[GeometryObject] = []
        self._selected_ids: list[str] = []
        self._dimension_definitions: list[GeometryDimensionDefinition] = []
        self._annotations: list[GeometryDimensionAnnotation] = []
        self._undo_stack: list[
            tuple[
                list[GeometryObject],
                list[str],
                list[GeometryDimensionDefinition],
                list[GeometryDimensionAnnotation],
            ]
        ] = []
        self._redo_stack: list[
            tuple[
                list[GeometryObject],
                list[str],
                list[GeometryDimensionDefinition],
                list[GeometryDimensionAnnotation],
            ]
        ] = []
        self._max_undo_depth = max(1, int(max_undo_depth))

    # ------------------------------------------------------------------
    # Snapshot Undo / Redo
    # ------------------------------------------------------------------

    def _push_undo_snapshot(self) -> None:
        snapshot = (
            copy.deepcopy(self._objects),
            list(self._selected_ids),
            copy.deepcopy(self._dimension_definitions),
            copy.deepcopy(self._annotations),
        )
        self._undo_stack.append(snapshot)
        if len(self._undo_stack) > self._max_undo_depth:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def undo(self) -> bool:
        """Restore the previous geometry, selection, definition, and annotation snapshot."""
        if not self._undo_stack:
            return False
        self._redo_stack.append(
            (
                copy.deepcopy(self._objects),
                list(self._selected_ids),
                copy.deepcopy(self._dimension_definitions),
                copy.deepcopy(self._annotations),
            )
        )
        prev_objs, prev_sel, prev_defs, prev_anns = self._undo_stack.pop()
        self._objects = prev_objs
        self._dimension_definitions = prev_defs
        self._annotations = prev_anns
        existing_ids = {obj.geometry_id for obj in self._objects if obj.visible}
        self._selected_ids = [gid for gid in prev_sel if gid in existing_ids]
        return True

    def redo(self) -> bool:
        """Re-apply an undone geometry, selection, definition, and annotation snapshot."""
        if not self._redo_stack:
            return False
        self._undo_stack.append(
            (
                copy.deepcopy(self._objects),
                list(self._selected_ids),
                copy.deepcopy(self._dimension_definitions),
                copy.deepcopy(self._annotations),
            )
        )
        next_objs, next_sel, next_defs, next_anns = self._redo_stack.pop()
        self._objects = next_objs
        self._dimension_definitions = next_defs
        self._annotations = next_anns
        existing_ids = {obj.geometry_id for obj in self._objects if obj.visible}
        self._selected_ids = [gid for gid in next_sel if gid in existing_ids]
        return True

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def _find_index(self, geometry_id: str) -> int:
        for idx, obj in enumerate(self._objects):
            if obj.geometry_id == geometry_id:
                return idx
        raise KeyError(f"Geometry object not found: {geometry_id}")

    def add_geometry(self, geometry: GeometryObject, *, select: bool = False) -> GeometryObject:
        """Add a geometry object, preserving its ID and recording an undo snapshot."""
        if any(obj.geometry_id == geometry.geometry_id for obj in self._objects):
            raise ValueError(f"Duplicate geometry_id: {geometry.geometry_id}")
        self._push_undo_snapshot()
        stored = copy.deepcopy(geometry)
        self._objects.append(stored)
        if select and stored.visible:
            self._selected_ids = [stored.geometry_id]
        return copy.deepcopy(stored)

    def get_geometry(self, geometry_id: str) -> GeometryObject:
        """Return a deep copy of a geometry object by ID."""
        idx = self._find_index(geometry_id)
        return copy.deepcopy(self._objects[idx])

    def list_geometries(self, *, include_hidden: bool = True) -> list[GeometryObject]:
        """Return deep copies of managed geometries in draw order."""
        if include_hidden:
            return [copy.deepcopy(obj) for obj in self._objects]
        return [copy.deepcopy(obj) for obj in self._objects if obj.visible]

    def update_geometry(self, geometry: GeometryObject) -> GeometryObject:
        """Replace an existing geometry object by ID (rejects locked objects)."""
        idx = self._find_index(geometry.geometry_id)
        current = self._objects[idx]
        if current.locked:
            raise GeometryLockedError(f"Geometry object {geometry.geometry_id} is locked.")
        self._push_undo_snapshot()
        updated = copy.deepcopy(geometry)
        updated.touch()
        self._objects[idx] = updated
        if not updated.visible and updated.geometry_id in self._selected_ids:
            self._selected_ids.remove(updated.geometry_id)
        return copy.deepcopy(updated)

    def delete_geometry(self, geometry_id: str) -> bool:
        """Delete a geometry object by ID."""
        idx = self._find_index(geometry_id)
        self._push_undo_snapshot()
        self._objects.pop(idx)
        if geometry_id in self._selected_ids:
            self._selected_ids.remove(geometry_id)
        return True

    def delete_geometries(self, geometry_ids: list[str] | tuple[str, ...] | set[str]) -> list[str]:
        """Delete all unlocked geometry objects in `geometry_ids` as one undoable operation."""
        target_set = set(geometry_ids)
        deletable_ids = [
            obj.geometry_id
            for obj in self._objects
            if obj.geometry_id in target_set and not obj.locked
        ]
        if not deletable_ids:
            return []
        del_set = set(deletable_ids)
        self._push_undo_snapshot()
        self._objects = [obj for obj in self._objects if obj.geometry_id not in del_set]
        self._selected_ids = [gid for gid in self._selected_ids if gid not in del_set]
        return deletable_ids

    def clear(self) -> None:
        """Remove all geometry objects, dimension definitions, annotations, and selection."""
        if (
            not self._objects
            and not self._selected_ids
            and not self._dimension_definitions
            and not self._annotations
        ):
            return
        self._push_undo_snapshot()
        self._objects.clear()
        self._selected_ids.clear()
        self._dimension_definitions.clear()
        self._annotations.clear()

    # ------------------------------------------------------------------
    # Dimension Definition CRUD & Reference Validation
    # ------------------------------------------------------------------

    def _find_dimension_index(self, definition_id: str) -> int:
        for idx, d in enumerate(self._dimension_definitions):
            if d.definition_id == definition_id:
                return idx
        raise KeyError(f"Dimension definition not found: {definition_id}")

    def add_dimension_definition(
        self,
        definition: GeometryDimensionDefinition,
        *,
        validate_references: bool = True,
    ) -> GeometryDimensionDefinition:
        """Add a persistent dimension definition, validating references and compatibility."""
        if any(d.definition_id == definition.definition_id for d in self._dimension_definitions):
            raise ValueError(f"Duplicate definition_id: {definition.definition_id}")

        for existing in self._dimension_definitions:
            if existing.dimension_type != definition.dimension_type:
                continue
            if definition.dimension_type in SYMMETRIC_DIMENSION_TYPES:
                if frozenset(existing.source_geometry_ids) == frozenset(definition.source_geometry_ids):
                    raise ValueError(
                        f"Duplicate dimension definition for {definition.dimension_type.value} "
                        f"on {definition.source_geometry_ids}."
                    )
            elif existing.source_geometry_ids == definition.source_geometry_ids:
                raise ValueError(
                    f"Duplicate dimension definition for {definition.dimension_type.value} "
                    f"on {definition.source_geometry_ids}."
                )

        if validate_references:
            by_id = {obj.geometry_id: obj for obj in self._objects}
            missing = [gid for gid in definition.source_geometry_ids if gid not in by_id]
            if missing:
                raise KeyError(f"Referenced geometry object(s) not found: {missing}")
            ref_objs = [by_id[gid] for gid in definition.source_geometry_ids]
            ok, reason = validate_dimension_compatibility(definition.dimension_type, ref_objs)
            if not ok:
                raise ValueError(reason)

        self._push_undo_snapshot()
        stored = copy.deepcopy(definition)
        if stored.sort_order == 0 and self._dimension_definitions:
            stored.sort_order = max(d.sort_order for d in self._dimension_definitions) + 1
        self._dimension_definitions.append(stored)
        return copy.deepcopy(stored)

    def update_dimension_definition(
        self,
        definition_id: str,
        *,
        label: str | None = None,
        visible: bool | None = None,
        sort_order: int | None = None,
    ) -> GeometryDimensionDefinition:
        """Update editable properties of an existing dimension definition."""
        idx = self._find_dimension_index(definition_id)
        defn = self._dimension_definitions[idx]
        no_label_change = label is None or str(label) == defn.label
        no_vis_change = visible is None or bool(visible) == bool(defn.visible)
        no_sort_change = sort_order is None or int(sort_order) == int(defn.sort_order)
        if no_label_change and no_vis_change and no_sort_change:
            return copy.deepcopy(defn)

        self._push_undo_snapshot()
        if label is not None:
            defn.label = str(label)
        if visible is not None:
            defn.visible = bool(visible)
        if sort_order is not None:
            defn.sort_order = int(sort_order)
        defn.touch()
        return copy.deepcopy(defn)

    def delete_dimension_definition(self, definition_id: str) -> bool:
        """Delete a dimension definition by ID along with its associated annotation."""
        idx = self._find_dimension_index(definition_id)
        self._push_undo_snapshot()
        self._dimension_definitions.pop(idx)
        self._annotations = [a for a in self._annotations if a.definition_id != definition_id]
        return True

    def get_dimension_definition(self, definition_id: str) -> GeometryDimensionDefinition:
        """Return a deep copy of a dimension definition by ID."""
        idx = self._find_dimension_index(definition_id)
        return copy.deepcopy(self._dimension_definitions[idx])

    def get_all_dimension_definitions(self) -> list[GeometryDimensionDefinition]:
        """Return deep copies of all dimension definitions in sort order."""
        return [copy.deepcopy(d) for d in self._dimension_definitions]

    def get_dimensions_for_geometry(self, geometry_id: str) -> list[GeometryDimensionDefinition]:
        """Return all dimension definitions referencing `geometry_id`."""
        return [
            copy.deepcopy(d)
            for d in self._dimension_definitions
            if geometry_id in d.source_geometry_ids
        ]

    def validate_dimension_references(
        self, definition_id: str | None = None
    ) -> dict[str, tuple[bool, str]]:
        """Validate referenced geometry existence and type compatibility."""
        by_id = {obj.geometry_id: obj for obj in self._objects}
        targets = (
            [self._dimension_definitions[self._find_dimension_index(definition_id)]]
            if definition_id is not None
            else self._dimension_definitions
        )
        results: dict[str, tuple[bool, str]] = {}
        for defn in targets:
            missing = [gid for gid in defn.source_geometry_ids if gid not in by_id]
            if missing:
                results[defn.definition_id] = (False, f"Missing geometry reference(s): {missing}")
                continue
            ref_objs = [by_id[gid] for gid in defn.source_geometry_ids]
            results[defn.definition_id] = validate_dimension_compatibility(
                defn.dimension_type, ref_objs
            )
        return results

    # ------------------------------------------------------------------
    # Dimension Annotation Placement CRUD
    # ------------------------------------------------------------------

    def _find_annotation_index(self, annotation_id: str) -> int:
        for idx, ann in enumerate(self._annotations):
            if ann.annotation_id == annotation_id:
                return idx
        raise KeyError(f"Dimension annotation not found: {annotation_id}")

    def add_annotation(
        self,
        annotation: GeometryDimensionAnnotation,
        *,
        validate_definition: bool = True,
        record_undo: bool = True,
    ) -> GeometryDimensionAnnotation:
        """Register a dimension annotation (one per dimension definition)."""
        if any(a.annotation_id == annotation.annotation_id for a in self._annotations):
            raise ValueError(f"Duplicate annotation_id: {annotation.annotation_id}")
        if any(a.definition_id == annotation.definition_id for a in self._annotations):
            raise ValueError(
                f"Annotation already exists for definition_id '{annotation.definition_id}'."
            )
        if validate_definition:
            if not any(
                d.definition_id == annotation.definition_id for d in self._dimension_definitions
            ):
                raise KeyError(
                    f"Referenced dimension definition not found: {annotation.definition_id}"
                )
        if record_undo:
            self._push_undo_snapshot()
        stored = copy.deepcopy(annotation)
        self._annotations.append(stored)
        return copy.deepcopy(stored)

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
        """Update annotation placement, visibility, or lock state (rejects placement edits when locked)."""
        idx = self._find_annotation_index(annotation_id)
        ann = self._annotations[idx]

        target_locked = ann.locked if locked is None else bool(locked)
        placement_changing = (
            (offset_x is not None and float(offset_x) != ann.offset_x)
            or (offset_y is not None and float(offset_y) != ann.offset_y)
            or (text_offset_x is not None and float(text_offset_x) != ann.text_offset_x)
            or (text_offset_y is not None and float(text_offset_y) != ann.text_offset_y)
            or (
                leader_angle_deg is not _UNSET
                and (
                    (None if leader_angle_deg is None else float(leader_angle_deg))  # type: ignore[arg-type]
                    != ann.leader_angle_deg
                )
            )
        )
        if ann.locked and target_locked and placement_changing:
            raise AnnotationLockedError(f"Dimension annotation {annotation_id} is locked.")

        vis_changing = visible is not None and bool(visible) != bool(ann.visible)
        lock_changing = locked is not None and bool(locked) != bool(ann.locked)
        if not placement_changing and not vis_changing and not lock_changing:
            return copy.deepcopy(ann)

        for val, name in (
            (offset_x, "offset_x"),
            (offset_y, "offset_y"),
            (text_offset_x, "text_offset_x"),
            (text_offset_y, "text_offset_y"),
        ):
            if val is not None and not math.isfinite(float(val)):
                raise ValueError(f"Annotation {name} must be finite.")
        if leader_angle_deg is not _UNSET and leader_angle_deg is not None:
            if not math.isfinite(float(leader_angle_deg)):  # type: ignore[arg-type]
                raise ValueError("Annotation leader_angle_deg must be finite.")

        self._push_undo_snapshot()
        if offset_x is not None:
            ann.offset_x = float(offset_x)
        if offset_y is not None:
            ann.offset_y = float(offset_y)
        if text_offset_x is not None:
            ann.text_offset_x = float(text_offset_x)
        if text_offset_y is not None:
            ann.text_offset_y = float(text_offset_y)
        if leader_angle_deg is not _UNSET:
            ann.leader_angle_deg = (
                None if leader_angle_deg is None else float(leader_angle_deg)  # type: ignore[arg-type]
            )
        if locked is not None:
            ann.locked = bool(locked)
        if visible is not None:
            ann.visible = bool(visible)
        ann.touch()
        return copy.deepcopy(ann)

    def delete_annotation(self, annotation_id: str) -> bool:
        """Delete an annotation by ID."""
        idx = self._find_annotation_index(annotation_id)
        self._push_undo_snapshot()
        self._annotations.pop(idx)
        return True

    def get_annotation(self, annotation_id: str) -> GeometryDimensionAnnotation:
        """Return a deep copy of an annotation by annotation_id."""
        idx = self._find_annotation_index(annotation_id)
        return copy.deepcopy(self._annotations[idx])

    def get_annotation_for_definition(
        self, definition_id: str
    ) -> GeometryDimensionAnnotation | None:
        """Return a deep copy of the annotation associated with `definition_id`, or None."""
        for ann in self._annotations:
            if ann.definition_id == definition_id:
                return copy.deepcopy(ann)
        return None

    def get_all_annotations(self) -> list[GeometryDimensionAnnotation]:
        """Return deep copies of all dimension annotations."""
        return [copy.deepcopy(a) for a in self._annotations]

    def reset_annotation_placement(self, annotation_id: str) -> GeometryDimensionAnnotation:
        """Reset an unlocked annotation to its type-aware default placement."""
        idx = self._find_annotation_index(annotation_id)
        ann = self._annotations[idx]
        if ann.locked:
            raise AnnotationLockedError(f"Dimension annotation {annotation_id} is locked.")
        defn = self.get_dimension_definition(ann.definition_id)
        ox, oy, tox, toy, angle = default_annotation_placement(defn.dimension_type)
        return self.update_annotation(
            annotation_id,
            offset_x=ox,
            offset_y=oy,
            text_offset_x=tox,
            text_offset_y=toy,
            leader_angle_deg=angle,
        )

    def set_annotation_visibility(
        self, annotation_id: str, visible: bool
    ) -> GeometryDimensionAnnotation:
        """Toggle annotation visibility (allowed even when placement is locked)."""
        return self.update_annotation(annotation_id, visible=visible)

    def set_annotation_locked(
        self, annotation_id: str, locked: bool
    ) -> GeometryDimensionAnnotation:
        """Toggle annotation placement lock state."""
        return self.update_annotation(annotation_id, locked=locked)

    # ------------------------------------------------------------------
    # Selection, Visibility, Lock, and Properties
    # ------------------------------------------------------------------

    @property
    def selected_ids(self) -> list[str]:
        return list(self._selected_ids)

    def select(self, geometry_id: str, *, multi: bool = False) -> bool:
        """Select a visible geometry object. Hidden objects cannot be visually selected."""
        idx = self._find_index(geometry_id)
        obj = self._objects[idx]
        if not obj.visible:
            return False
        if multi:
            if geometry_id not in self._selected_ids:
                self._selected_ids.append(geometry_id)
        else:
            self._selected_ids = [geometry_id]
        return True

    def deselect(self, geometry_id: str) -> None:
        if geometry_id in self._selected_ids:
            self._selected_ids.remove(geometry_id)

    def clear_selection(self) -> None:
        self._selected_ids.clear()

    def get_selected_geometries(self) -> list[GeometryObject]:
        id_set = set(self._selected_ids)
        return [copy.deepcopy(obj) for obj in self._objects if obj.geometry_id in id_set]

    def set_visibility(self, geometry_id: str, visible: bool) -> GeometryObject:
        """Toggle visibility; hiding a selected object deselects it."""
        idx = self._find_index(geometry_id)
        self._push_undo_snapshot()
        obj = self._objects[idx]
        obj.visible = bool(visible)
        obj.touch()
        if not obj.visible and geometry_id in self._selected_ids:
            self._selected_ids.remove(geometry_id)
        return copy.deepcopy(obj)

    def set_locked(self, geometry_id: str, locked: bool) -> GeometryObject:
        """Toggle lock state."""
        idx = self._find_index(geometry_id)
        self._push_undo_snapshot()
        obj = self._objects[idx]
        obj.locked = bool(locked)
        obj.touch()
        return copy.deepcopy(obj)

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
        """Update non-geometric metadata properties (label, color, snap provenance, appearance)."""
        idx = self._find_index(geometry_id)
        obj = self._objects[idx]
        if obj.locked:
            raise GeometryLockedError(f"Geometry object {geometry_id} is locked.")

        resolved_appearance: GeometryAppearance | None = None
        has_partial_appearance = (
            line_width_px is not None or line_pattern is not None or opacity is not None
        )
        if appearance is not None:
            if not isinstance(appearance, GeometryAppearance):
                raise ValueError("appearance must be a GeometryAppearance instance.")
            base_app = appearance
            if has_partial_appearance:
                resolved_appearance = GeometryAppearance(
                    line_width_px=base_app.line_width_px if line_width_px is None else line_width_px,
                    line_pattern=base_app.line_pattern if line_pattern is None else line_pattern,  # type: ignore[arg-type]
                    opacity=base_app.opacity if opacity is None else opacity,
                )
            else:
                resolved_appearance = GeometryAppearance(
                    line_width_px=base_app.line_width_px,
                    line_pattern=base_app.line_pattern,
                    opacity=base_app.opacity,
                )
        elif has_partial_appearance:
            cur = obj.appearance
            resolved_appearance = GeometryAppearance(
                line_width_px=cur.line_width_px if line_width_px is None else line_width_px,
                line_pattern=cur.line_pattern if line_pattern is None else line_pattern,  # type: ignore[arg-type]
                opacity=cur.opacity if opacity is None else opacity,
            )

        no_label = label is None or str(label) == obj.label
        no_color = color is None or str(color) == obj.color
        no_snap = snap_provenance is None or snap_provenance == obj.snap_provenance
        no_appearance = resolved_appearance is None or resolved_appearance == obj.appearance
        if no_label and no_color and no_snap and no_appearance:
            return copy.deepcopy(obj)
        self._push_undo_snapshot()
        if label is not None:
            obj.label = str(label)
        if color is not None:
            obj.color = str(color)
        if snap_provenance is not None:
            obj.snap_provenance = copy.deepcopy(snap_provenance)
        if resolved_appearance is not None:
            obj.appearance = resolved_appearance
        obj.touch()
        return copy.deepcopy(obj)

    def set_reference_dimension(
        self,
        geometry_id: str,
        assignment: ReferenceDimensionAssignment | None,
    ) -> GeometryObject:
        """Assign, update, or clear a ReferenceDimensionAssignment as one undoable operation."""
        idx = self._find_index(geometry_id)
        obj = self._objects[idx]
        if obj.locked:
            raise GeometryLockedError(f"Geometry object {geometry_id} is locked.")

        if assignment is not None:
            if not isinstance(assignment, ReferenceDimensionAssignment):
                raise ValueError("assignment must be a ReferenceDimensionAssignment instance.")
            assignment.validate_for_geometry_type(obj.geometry_type)
            if (
                obj.reference_dimension is not None
                and obj.reference_dimension.semantic_key() == assignment.semantic_key()
            ):
                return copy.deepcopy(obj)
        else:
            if obj.reference_dimension is None:
                return copy.deepcopy(obj)

        self._push_undo_snapshot()
        obj.reference_dimension = copy.deepcopy(assignment)
        obj.touch()
        return copy.deepcopy(obj)

    # ------------------------------------------------------------------
    # Editing: Move & Resize
    # ------------------------------------------------------------------

    def move_geometry(self, geometry_id: str, dx: float, dy: float) -> GeometryObject:
        """Translate a geometry object by (dx, dy) in source-image coordinates."""
        if not (math.isfinite(dx) and math.isfinite(dy)):
            raise ValueError("Translation delta (dx, dy) must be finite.")
        idx = self._find_index(geometry_id)
        obj = self._objects[idx]
        if obj.locked:
            raise GeometryLockedError(f"Geometry object {geometry_id} is locked.")
        self._push_undo_snapshot()

        if isinstance(obj, PointGeometry):
            obj.position = Point2D(obj.position.x + dx, obj.position.y + dy)
        elif isinstance(obj, LineGeometry):
            obj.start = Point2D(obj.start.x + dx, obj.start.y + dy)
            obj.end = Point2D(obj.end.x + dx, obj.end.y + dy)
        elif isinstance(obj, CircleGeometry):
            obj.center = Point2D(obj.center.x + dx, obj.center.y + dy)
        elif isinstance(obj, RectangleGeometry):
            obj.origin = Point2D(obj.origin.x + dx, obj.origin.y + dy)
        obj.touch()
        return copy.deepcopy(obj)

    def resize_geometry(
        self,
        geometry_id: str,
        handle_index: int,
        new_point: Point2D,
        *,
        snap_provenance: dict[str, Any] | None = None,
    ) -> GeometryObject:
        """Resize or reshape a geometry object by dragging a handle to ``new_point``.

        Handle indices:
            - PointGeometry: 0 = position
            - LineGeometry: 0 = start, 1 = end
            - CircleGeometry: 0 = center, 1 = circumference point (updates radius)
            - RectangleGeometry: 0 = top-left, 1 = top-right, 2 = bottom-right, 3 = bottom-left
        """
        if not (math.isfinite(new_point.x) and math.isfinite(new_point.y)):
            raise ValueError("new_point coordinates must be finite.")
        idx = self._find_index(geometry_id)
        obj = self._objects[idx]
        if obj.locked:
            raise GeometryLockedError(f"Geometry object {geometry_id} is locked.")
        self._push_undo_snapshot()

        if isinstance(obj, PointGeometry):
            if handle_index != 0:
                self._undo_stack.pop()
                raise IndexError(f"Invalid handle index {handle_index} for PointGeometry.")
            obj.position = new_point
        elif isinstance(obj, LineGeometry):
            if handle_index == 0:
                obj.start = new_point
            elif handle_index == 1:
                obj.end = new_point
            else:
                self._undo_stack.pop()
                raise IndexError(f"Invalid handle index {handle_index} for LineGeometry.")
        elif isinstance(obj, CircleGeometry):
            if handle_index == 0:
                obj.center = new_point
            elif handle_index == 1:
                obj.radius = euclidean_distance(obj.center, new_point)
            else:
                self._undo_stack.pop()
                raise IndexError(f"Invalid handle index {handle_index} for CircleGeometry.")
        elif isinstance(obj, RectangleGeometry):
            x0, y0 = obj.origin.x, obj.origin.y
            x1, y1 = x0 + obj.width, y0 + obj.height
            if handle_index == 0:  # top-left
                nx0, ny0, nx1, ny1 = new_point.x, new_point.y, x1, y1
            elif handle_index == 1:  # top-right
                nx0, ny0, nx1, ny1 = x0, new_point.y, new_point.x, y1
            elif handle_index == 2:  # bottom-right
                nx0, ny0, nx1, ny1 = x0, y0, new_point.x, new_point.y
            elif handle_index == 3:  # bottom-left
                nx0, ny0, nx1, ny1 = new_point.x, y0, x1, new_point.y
            else:
                self._undo_stack.pop()
                raise IndexError(f"Invalid handle index {handle_index} for RectangleGeometry.")
            left, right = min(nx0, nx1), max(nx0, nx1)
            top, bottom = min(ny0, ny1), max(ny0, ny1)
            obj.origin = Point2D(left, top)
            obj.width = right - left
            obj.height = bottom - top

        if snap_provenance is not None:
            if isinstance(obj, LineGeometry):
                existing = dict(obj.snap_provenance) if isinstance(obj.snap_provenance, dict) else {}
                key = "start" if handle_index == 0 else "end"
                existing[key] = copy.deepcopy(snap_provenance)
                obj.snap_provenance = existing
            elif isinstance(obj, CircleGeometry):
                existing = dict(obj.snap_provenance) if isinstance(obj.snap_provenance, dict) else {}
                key = "center" if handle_index == 0 else "edge"
                existing[key] = copy.deepcopy(snap_provenance)
                obj.snap_provenance = existing
            else:
                obj.snap_provenance = copy.deepcopy(snap_provenance)

        obj.touch()
        return copy.deepcopy(obj)

    # ------------------------------------------------------------------
    # Image-Space Hit-Testing
    # ------------------------------------------------------------------

    @staticmethod
    def _handles_for(obj: GeometryObject) -> list[Point2D]:
        if isinstance(obj, PointGeometry):
            return [obj.position]
        if isinstance(obj, LineGeometry):
            return [obj.start, obj.end]
        if isinstance(obj, CircleGeometry):
            return [obj.center, Point2D(obj.center.x + obj.radius, obj.center.y)]
        if isinstance(obj, RectangleGeometry):
            x0, y0 = obj.origin.x, obj.origin.y
            x1, y1 = x0 + obj.width, y0 + obj.height
            return [
                Point2D(x0, y0),
                Point2D(x1, y0),
                Point2D(x1, y1),
                Point2D(x0, y1),
            ]
        return []

    def hit_test_vertex(self, point: Point2D, tolerance: float = 8.0) -> tuple[str, int] | None:
        """Return ``(geometry_id, handle_index)`` for the topmost visible vertex within tolerance."""
        tol = max(0.0, float(tolerance))
        for obj in reversed(self._objects):
            if not obj.visible:
                continue
            for idx, handle in enumerate(self._handles_for(obj)):
                if euclidean_distance(point, handle) <= tol:
                    return obj.geometry_id, idx
        return None

    def hit_test(
        self,
        point: Point2D,
        tolerance: float = 8.0,
        *,
        include_locked: bool = True,
    ) -> GeometryObject | None:
        """Return a deep copy of the topmost visible geometry object hit in image space."""
        tol = max(0.0, float(tolerance))
        for obj in reversed(self._objects):
            if not obj.visible:
                continue
            if not include_locked and obj.locked:
                continue
            if self._hit_test_object(obj, point, tol):
                return copy.deepcopy(obj)
        return None

    @staticmethod
    def _hit_test_object(obj: GeometryObject, point: Point2D, tol: float) -> bool:
        if isinstance(obj, PointGeometry):
            return euclidean_distance(point, obj.position) <= tol
        if isinstance(obj, LineGeometry):
            return point_to_segment_distance(point, obj.start, obj.end) <= tol
        if isinstance(obj, CircleGeometry):
            dist_center = euclidean_distance(point, obj.center)
            return abs(dist_center - obj.radius) <= tol or dist_center <= tol
        if isinstance(obj, RectangleGeometry):
            x0, y0 = obj.origin.x, obj.origin.y
            x1, y1 = x0 + obj.width, y0 + obj.height
            if (x0 - tol) <= point.x <= (x1 + tol) and (y0 - tol) <= point.y <= (y1 + tol):
                # Hit boundary edges or interior
                edges = [
                    (Point2D(x0, y0), Point2D(x1, y0)),
                    (Point2D(x1, y0), Point2D(x1, y1)),
                    (Point2D(x1, y1), Point2D(x0, y1)),
                    (Point2D(x0, y1), Point2D(x0, y0)),
                ]
                return any(point_to_segment_distance(point, a, b) <= tol for a, b in edges) or (
                    x0 <= point.x <= x1 and y0 <= point.y <= y1
                )
            return False
        return False
