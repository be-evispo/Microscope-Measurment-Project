"""Measurement Engine for MicroMeasure.

Coordinates the mathematical calculation, creation, storage, hit-testing,
translation, vertex editing, selection, deletion, and recalibration of
geometric measurements independently of the GUI.
"""

from __future__ import annotations

import copy
import math
from typing import Sequence

from app.constants import MeasurementToolType, MeasurementUnit, Palette
from core.calibration.calibration_models import CalibrationSnapshot
from core.calibration.calibration_profile import CalibrationProfile
from core.measurement.coordinate_transform import Point2D
from core.measurement.geometry import (
    angle_three_points_degrees,
    arc_metrics_from_three_points,
    circle_metrics_from_center_and_point,
    circle_metrics_from_diameter_points,
    circle_metrics_from_three_points,
    ellipse_metrics_from_corners,
    euclidean_distance,
    freehand_contour_metrics,
    horizontal_distance,
    parallel_line_distance,
    point_to_segment_distance,
    polygon_area_shoelace,
    polygon_perimeter,
    polyline_length,
    rectangle_metrics,
    vertical_distance,
)
from core.measurement.measurement_models import (
    TOOL_QUANTITY_KIND,
    MeasurementRecord,
    QuantityKind,
)


class MeasurementEngine:
    """Manages active measurement records, geometric calculations, and undo/redo stacks in image space."""

    def __init__(self) -> None:
        self._records: list[MeasurementRecord] = []
        self._undo_stack: list[list[MeasurementRecord]] = []
        self._redo_stack: list[list[MeasurementRecord]] = []
        self._counter: int = 0

    @property
    def records(self) -> Sequence[MeasurementRecord]:
        """Read-only sequence of current measurements."""
        return tuple(self._records)

    def get_record(self, measurement_id: str) -> MeasurementRecord | None:
        """Return a measurement record by ID, or None if not found."""
        for rec in self._records:
            if rec.measurement_id == measurement_id:
                return rec
        return None

    # ------------------------------------------------------------------
    # Mathematical Calculation & Record Construction
    # ------------------------------------------------------------------

    @classmethod
    def compute_measurement(
        cls,
        measurement_type: MeasurementToolType,
        points: Sequence[Point2D],
        calibration_profile: CalibrationProfile | None = None,
        label: str = "",
        color: str = Palette.OVERLAY_DEFAULT,
        associated_image_id: str | None = None,
        *,
        calibration_snapshot: CalibrationSnapshot | None = None,
        target_unit: MeasurementUnit | None = None,
    ) -> MeasurementRecord:
        """Calculate exact pixel and calibrated physical metrics for any of the 16 measurement tools."""
        pts = list(points)
        if not pts:
            raise ValueError("Measurement requires at least one point.")

        kind = TOOL_QUANTITY_KIND.get(measurement_type, QuantityKind.LENGTH)
        sec_px: dict[str, float] = {}
        params: dict[str, object] = {}

        if measurement_type == MeasurementToolType.POINT:
            p0 = pts[0]
            primary_px = math.hypot(p0.x, p0.y)
            sec_px = {"x": p0.x, "y": p0.y}

        elif measurement_type == MeasurementToolType.DISTANCE:
            if len(pts) < 2:
                raise ValueError("Distance measurement requires 2 points.")
            primary_px = euclidean_distance(pts[0], pts[1])
            sec_px = {
                "dx": horizontal_distance(pts[0], pts[1]),
                "dy": vertical_distance(pts[0], pts[1]),
            }

        elif measurement_type == MeasurementToolType.HORIZONTAL_DISTANCE:
            if len(pts) < 2:
                raise ValueError("Horizontal distance requires 2 points.")
            primary_px = horizontal_distance(pts[0], pts[1])
            sec_px = {"euclidean": euclidean_distance(pts[0], pts[1])}

        elif measurement_type == MeasurementToolType.VERTICAL_DISTANCE:
            if len(pts) < 2:
                raise ValueError("Vertical distance requires 2 points.")
            primary_px = vertical_distance(pts[0], pts[1])
            sec_px = {"euclidean": euclidean_distance(pts[0], pts[1])}

        elif measurement_type == MeasurementToolType.PARALLEL_LINE:
            if len(pts) < 3:
                raise ValueError("Parallel line distance requires 3 points (2 on reference line + 1 on parallel line).")
            dist, foot = parallel_line_distance(pts[0], pts[1], pts[2])
            primary_px = dist
            params["foot_x"] = foot.x
            params["foot_y"] = foot.y
            sec_px = {"reference_length": euclidean_distance(pts[0], pts[1])}

        elif measurement_type == MeasurementToolType.POLYLINE:
            if len(pts) < 2:
                raise ValueError("Polyline requires at least 2 points.")
            primary_px = polyline_length(pts)
            sec_px = {"segment_count": float(len(pts) - 1)}

        elif measurement_type == MeasurementToolType.ANGLE:
            if len(pts) < 3:
                raise ValueError("Angle measurement requires 3 points (arm1, vertex, arm2).")
            primary_px = angle_three_points_degrees(pts[0], pts[1], pts[2])
            sec_px = {
                "arm1_length": euclidean_distance(pts[1], pts[0]),
                "arm2_length": euclidean_distance(pts[1], pts[2]),
            }

        elif measurement_type == MeasurementToolType.RECTANGLE:
            if len(pts) < 2:
                raise ValueError("Rectangle requires 2 opposite corner points.")
            rm = rectangle_metrics(pts[0], pts[1])
            primary_px = rm.area
            sec_px = {
                "width": rm.width,
                "height": rm.height,
                "perimeter": rm.perimeter,
            }

        elif measurement_type in (
            MeasurementToolType.CIRCLE_CENTER,
            MeasurementToolType.RADIUS,
        ):
            if len(pts) < 2:
                raise ValueError("Center-point circle/radius requires 2 points (center, rim).")
            cm = circle_metrics_from_center_and_point(pts[0], pts[1])
            primary_px = cm.radius if measurement_type == MeasurementToolType.RADIUS else cm.diameter
            sec_px = {
                "radius": cm.radius,
                "diameter": cm.diameter,
                "circumference": cm.circumference,
                "area": cm.area,
            }
            params["center_x"] = cm.center.x
            params["center_y"] = cm.center.y

        elif measurement_type == MeasurementToolType.DIAMETER:
            if len(pts) < 2:
                raise ValueError("Diameter tool requires 2 opposite rim points.")
            cm = circle_metrics_from_diameter_points(pts[0], pts[1])
            primary_px = cm.diameter
            sec_px = {
                "radius": cm.radius,
                "diameter": cm.diameter,
                "circumference": cm.circumference,
                "area": cm.area,
            }
            params["center_x"] = cm.center.x
            params["center_y"] = cm.center.y

        elif measurement_type == MeasurementToolType.CIRCLE_THREE_POINT:
            if len(pts) < 3:
                raise ValueError("Three-point circle requires 3 non-collinear points.")
            cm = circle_metrics_from_three_points(pts[0], pts[1], pts[2])
            primary_px = cm.diameter
            sec_px = {
                "radius": cm.radius,
                "diameter": cm.diameter,
                "circumference": cm.circumference,
                "area": cm.area,
            }
            params["center_x"] = cm.center.x
            params["center_y"] = cm.center.y

        elif measurement_type == MeasurementToolType.ELLIPSE:
            if len(pts) < 2:
                raise ValueError("Ellipse requires 2 bounding-box corner points.")
            em = ellipse_metrics_from_corners(pts[0], pts[1])
            primary_px = em.area
            sec_px = {
                "width": em.width,
                "height": em.height,
                "semi_axis_a": em.semi_axis_a,
                "semi_axis_b": em.semi_axis_b,
                "perimeter": em.perimeter,
            }
            params["center_x"] = em.center.x
            params["center_y"] = em.center.y

        elif measurement_type == MeasurementToolType.POLYGON:
            if len(pts) < 3:
                raise ValueError("Polygon requires at least 3 vertices.")
            primary_px = polygon_area_shoelace(pts)
            sec_px = {
                "perimeter": polygon_perimeter(pts),
                "vertex_count": float(len(pts)),
            }

        elif measurement_type == MeasurementToolType.ARC:
            if len(pts) < 3:
                raise ValueError("Arc measurement requires 3 points (start, mid, end).")
            am = arc_metrics_from_three_points(pts[0], pts[1], pts[2])
            primary_px = am.arc_length
            sec_px = {
                "radius": am.radius,
                "central_angle_deg": am.central_angle_deg,
                "chord_length": am.chord_length,
            }
            params["center_x"] = am.center.x
            params["center_y"] = am.center.y
            params["start_angle_deg"] = am.start_angle_deg
            params["span_angle_deg"] = am.span_angle_deg

        elif measurement_type == MeasurementToolType.FREEHAND_AREA:
            if len(pts) < 3:
                raise ValueError("Freehand area requires at least 3 contour points.")
            area_px, perim_px = freehand_contour_metrics(pts)
            primary_px = area_px
            sec_px = {
                "perimeter": perim_px,
                "point_count": float(len(pts)),
            }

        else:
            raise ValueError(f"Unsupported measurement tool type: {measurement_type}")

        record = MeasurementRecord(
            measurement_type=measurement_type,
            points=pts,
            pixel_value=primary_px,
            label=label,
            quantity_kind=kind,
            secondary_pixel_values=sec_px,
            color=color,
            associated_image_id=associated_image_id,
            parameters=params,
        )
        if calibration_snapshot is not None:
            cls.apply_snapshot_to_record(record, calibration_snapshot, target_unit=target_unit)
        else:
            cls.apply_calibration_to_record(record, calibration_profile, target_unit=target_unit)
        return record

    @classmethod
    def apply_snapshot_to_record(
        cls,
        record: MeasurementRecord,
        snapshot: CalibrationSnapshot | None,
        target_unit: MeasurementUnit | None = None,
    ) -> None:
        """Apply an immutable CalibrationSnapshot (supporting anisotropic X/Y & affine transforms) to `record`."""
        if snapshot is None or not snapshot.is_valid or target_unit == MeasurementUnit.PIXEL:
            if record.quantity_kind == QuantityKind.ANGLE:
                record.physical_value = record.pixel_value
                record.unit = MeasurementUnit.PIXEL
                record.calibration_profile_id = snapshot.profile_id if snapshot else None
                record.calibration_snapshot = snapshot
                if snapshot is not None:
                    record.parameters["calibration_snapshot"] = snapshot.to_dict()
                else:
                    record.parameters.pop("calibration_snapshot", None)
                return
            record.physical_value = None
            record.secondary_physical_values.clear()
            record.unit = MeasurementUnit.PIXEL
            record.calibration_profile_id = None
            record.calibration_snapshot = None
            record.parameters.pop("calibration_snapshot", None)
            return

        record.calibration_snapshot = snapshot
        record.calibration_profile_id = snapshot.profile_id or snapshot.calibration_id
        record.parameters["calibration_snapshot"] = snapshot.to_dict()

        if record.quantity_kind == QuantityKind.ANGLE:
            if len(record.points) >= 3 and (snapshot.is_anisotropic or snapshot.transformation_matrix is not None):
                p0 = snapshot.point_to_physical_um(record.points[0])
                p1 = snapshot.point_to_physical_um(record.points[1])
                p2 = snapshot.point_to_physical_um(record.points[2])
                record.physical_value = angle_three_points_degrees(p0, p1, p2)
            else:
                record.physical_value = record.pixel_value
            record.unit = MeasurementUnit.PIXEL
            return

        effective_unit = (
            target_unit
            if (target_unit is not None and target_unit != MeasurementUnit.PIXEL)
            else MeasurementUnit.MILLIMETER
        )
        record.unit = effective_unit

        sx = snapshot.factor_x_in_unit(effective_unit)
        sy = snapshot.factor_y_in_unit(effective_unit)
        scale_iso = snapshot.factor_in_unit(effective_unit)
        scale_area = snapshot.area_factor_in_unit(effective_unit)

        mtype = record.measurement_type
        pts = record.points

        # Exact anisotropic / affine geometry evaluation in calibrated space
        if record.quantity_kind == QuantityKind.COORDINATE and pts:
            p_phys = snapshot.point_to_unit(pts[0], effective_unit)
            record.physical_value = math.hypot(p_phys.x, p_phys.y)
            record.secondary_physical_values = {
                "phys_x": p_phys.x,
                "phys_y": p_phys.y,
            }
            return

        if mtype == MeasurementToolType.DISTANCE and len(pts) >= 2:
            q0 = snapshot.point_to_unit(pts[0], effective_unit)
            q1 = snapshot.point_to_unit(pts[1], effective_unit)
            record.physical_value = q0.distance_to(q1)
            record.secondary_physical_values = {
                "dx": abs(q1.x - q0.x),
                "dy": abs(q1.y - q0.y),
            }
            return

        if mtype == MeasurementToolType.HORIZONTAL_DISTANCE and len(pts) >= 2:
            q0 = snapshot.point_to_unit(pts[0], effective_unit)
            q1 = snapshot.point_to_unit(pts[1], effective_unit)
            record.physical_value = abs(q1.x - q0.x)
            record.secondary_physical_values = {"euclidean": q0.distance_to(q1)}
            return

        if mtype == MeasurementToolType.VERTICAL_DISTANCE and len(pts) >= 2:
            q0 = snapshot.point_to_unit(pts[0], effective_unit)
            q1 = snapshot.point_to_unit(pts[1], effective_unit)
            record.physical_value = abs(q1.y - q0.y)
            record.secondary_physical_values = {"euclidean": q0.distance_to(q1)}
            return

        if mtype == MeasurementToolType.POLYLINE and len(pts) >= 2:
            q_pts = [snapshot.point_to_unit(p, effective_unit) for p in pts]
            record.physical_value = polyline_length(q_pts)
            record.secondary_physical_values = {"segment_count": float(len(pts) - 1)}
            return

        if mtype == MeasurementToolType.POLYGON and len(pts) >= 3:
            q_pts = [snapshot.point_to_unit(p, effective_unit) for p in pts]
            record.physical_value = polygon_area_shoelace(q_pts)
            record.secondary_physical_values = {
                "perimeter": polygon_perimeter(q_pts),
                "vertex_count": float(len(pts)),
            }
            return

        if mtype == MeasurementToolType.RECTANGLE and len(pts) >= 2:
            w_phys = record.secondary_pixel_values.get("width", 0.0) * sx
            h_phys = record.secondary_pixel_values.get("height", 0.0) * sy
            record.physical_value = record.pixel_value * scale_area
            record.secondary_physical_values = {
                "width": w_phys,
                "height": h_phys,
                "perimeter": 2.0 * (w_phys + h_phys),
            }
            return

        if record.quantity_kind == QuantityKind.AREA:
            record.physical_value = record.pixel_value * scale_area
        else:
            record.physical_value = record.pixel_value * scale_iso

        sec_phys: dict[str, float] = {}
        area_keys = {"area"}
        dimensionless_keys = {"segment_count", "vertex_count", "point_count", "central_angle_deg"}
        for key, val in record.secondary_pixel_values.items():
            if key in dimensionless_keys:
                sec_phys[key] = val
            elif key in area_keys:
                sec_phys[key] = val * scale_area
            elif key in ("dx", "width", "semi_axis_a"):
                sec_phys[key] = val * sx
            elif key in ("dy", "height", "semi_axis_b"):
                sec_phys[key] = val * sy
            else:
                sec_phys[key] = val * scale_iso
        record.secondary_physical_values = sec_phys

    @classmethod
    def apply_calibration_to_record(
        cls,
        record: MeasurementRecord,
        profile: CalibrationProfile | None,
        target_unit: MeasurementUnit | None = None,
    ) -> None:
        """Populate or clear calibrated physical values on a MeasurementRecord."""
        if profile is None or target_unit == MeasurementUnit.PIXEL:
            cls.apply_snapshot_to_record(record, None, target_unit=MeasurementUnit.PIXEL)
            return

        effective_unit = (
            target_unit
            if (target_unit is not None and target_unit != MeasurementUnit.PIXEL)
            else profile.unit
        )
        snap = profile.to_snapshot()
        cls.apply_snapshot_to_record(record, snap, target_unit=effective_unit)

    # ------------------------------------------------------------------
    # CRUD, Editing, & Recalibration Operations
    # ------------------------------------------------------------------

    def create_and_add(
        self,
        measurement_type: MeasurementToolType,
        points: Sequence[Point2D],
        calibration_profile: CalibrationProfile | None = None,
        label: str = "",
        color: str = Palette.OVERLAY_DEFAULT,
        associated_image_id: str | None = None,
        *,
        calibration_snapshot: CalibrationSnapshot | None = None,
        target_unit: MeasurementUnit | None = None,
    ) -> MeasurementRecord:
        """Compute a MeasurementRecord, assign a sequential default label if empty, and add it."""
        self._counter += 1
        default_label = label or f"{measurement_type.value[:3].upper()}-{self._counter:02d}"
        record = self.compute_measurement(
            measurement_type=measurement_type,
            points=points,
            calibration_profile=calibration_profile,
            label=default_label,
            color=color,
            associated_image_id=associated_image_id,
            calibration_snapshot=calibration_snapshot,
            target_unit=target_unit,
        )
        return self.add_measurement(record)

    def add_measurement(self, record: MeasurementRecord) -> MeasurementRecord:
        """Register a completed measurement and push undo snapshot."""
        self._push_undo()
        for existing in self._records:
            existing.selected = False
        record.selected = True
        self._records.append(record)
        return record

    def remove_measurement(self, measurement_id: str) -> bool:
        """Delete a measurement by its ID."""
        for idx, rec in enumerate(self._records):
            if rec.measurement_id == measurement_id:
                self._push_undo()
                del self._records[idx]
                return True
        return False

    def clear_all(self) -> None:
        """Remove all measurements."""
        if self._records:
            self._push_undo()
            self._records.clear()

    def replace_all(self, records: Sequence[MeasurementRecord]) -> None:
        """Replace all current measurements with a deep copy of `records` (e.g., when loading a project)."""
        self._push_undo()
        self._records = [copy.deepcopy(r) for r in records]
        self._counter = max(self._counter, len(self._records))

    def select_measurement(self, measurement_id: str | None) -> MeasurementRecord | None:
        """Select a single measurement by ID and deselect others."""
        selected_record: MeasurementRecord | None = None
        for rec in self._records:
            rec.selected = rec.measurement_id == measurement_id
            if rec.selected:
                selected_record = rec
        return selected_record

    def selected_measurement(self) -> MeasurementRecord | None:
        """Return currently selected MeasurementRecord, or None."""
        for rec in self._records:
            if rec.selected:
                return rec
        return None

    def translate_measurement(
        self,
        measurement_id: str,
        dx_image: float,
        dy_image: float,
        calibration_profile: CalibrationProfile | None = None,
        record_undo: bool = True,
    ) -> MeasurementRecord | None:
        """Translate all vertices of a measurement by (dx_image, dy_image) in image space."""
        rec = self.get_record(measurement_id)
        if rec is None:
            return None
        if record_undo:
            self._push_undo()
        new_pts = [Point2D(p.x + dx_image, p.y + dy_image) for p in rec.points]
        self._recompute_in_place(rec, new_pts, calibration_profile)
        return rec

    def move_vertex(
        self,
        measurement_id: str,
        vertex_index: int,
        new_point: Point2D,
        calibration_profile: CalibrationProfile | None = None,
        record_undo: bool = True,
    ) -> MeasurementRecord | None:
        """Move a single vertex of a measurement to `new_point` and recompute metrics."""
        rec = self.get_record(measurement_id)
        if rec is None or not (0 <= vertex_index < len(rec.points)):
            return None
        if record_undo:
            self._push_undo()
        new_pts = list(rec.points)
        new_pts[vertex_index] = new_point
        self._recompute_in_place(rec, new_pts, calibration_profile)
        return rec

    def update_label_and_notes(
        self,
        measurement_id: str,
        label: str | None = None,
        notes: str | None = None,
    ) -> bool:
        """Update label or notes of an existing measurement."""
        rec = self.get_record(measurement_id)
        if rec is None:
            return False
        self._push_undo()
        if label is not None:
            rec.label = label.strip()
        if notes is not None:
            rec.notes = notes.strip()
        return True

    def update_color(self, measurement_id: str, color_hex: str) -> bool:
        """Change the overlay rendering color of a measurement."""
        rec = self.get_record(measurement_id)
        if rec is None:
            return False
        self._push_undo()
        rec.color = color_hex
        return True

    def set_visibility(self, measurement_id: str, visible: bool) -> bool:
        """Toggle visibility of a measurement overlay on the viewport."""
        rec = self.get_record(measurement_id)
        if rec is None:
            return False
        rec.visible = bool(visible)
        return True

    def recalibrate_all(
        self,
        profile: CalibrationProfile | None,
        target_unit: MeasurementUnit | None = None,
    ) -> None:
        """Re-apply calibration (or uncalibrated pixel mode) across all stored measurements."""
        for rec in self._records:
            self.apply_calibration_to_record(rec, profile, target_unit=target_unit)

    def sync_calibration_preserving_snapshots(
        self,
        profile: CalibrationProfile | None,
        *,
        snapshot: CalibrationSnapshot | None = None,
        target_unit: MeasurementUnit | None = None,
    ) -> None:
        """Synchronize measurements with current calibration while preserving historical snapshots (Sections 7 & 10).

        - Measurements that already possess a validated `calibration_snapshot` keep their
          original snapshot and physical scale even if the active calibration later changes
          or becomes invalid. If `target_unit` is a physical unit, their display unit is
          converted using their OWN preserved `calibration_snapshot`.
        - Measurements created while uncalibrated (`rec.calibration_snapshot is None`) are
          calibrated if a valid `snapshot` or `profile` is now active.
        """
        eff_snap = snapshot if snapshot is not None else (profile.to_snapshot() if profile is not None else None)
        for rec in self._records:
            if rec.calibration_snapshot is not None and rec.calibration_snapshot.is_valid:
                # Preserve historical calibration snapshot; only convert display unit if requested
                unit_for_rec = (
                    target_unit
                    if (target_unit is not None and target_unit != MeasurementUnit.PIXEL)
                    else rec.unit
                )
                self.apply_snapshot_to_record(rec, rec.calibration_snapshot, target_unit=unit_for_rec)
            elif eff_snap is not None and eff_snap.is_valid:
                unit_for_rec = (
                    target_unit
                    if (target_unit is not None and target_unit != MeasurementUnit.PIXEL)
                    else (profile.unit if profile is not None else MeasurementUnit.MILLIMETER)
                )
                self.apply_snapshot_to_record(rec, eff_snap, target_unit=unit_for_rec)

    def _recompute_in_place(
        self,
        rec: MeasurementRecord,
        new_points: list[Point2D],
        calibration_profile: CalibrationProfile | None,
    ) -> None:
        preserved_snap = rec.calibration_snapshot
        preserved_unit = rec.unit if rec.unit != MeasurementUnit.PIXEL else None
        preserved_edge_snap = (
            copy.deepcopy(rec.parameters["edge_snapping"])
            if "edge_snapping" in rec.parameters
            else None
        )
        preserved_geom_refs = (
            copy.deepcopy(rec.parameters["geometry_references"])
            if "geometry_references" in rec.parameters
            else None
        )
        updated = self.compute_measurement(
            measurement_type=rec.measurement_type,
            points=new_points,
            calibration_profile=calibration_profile,
            label=rec.label,
            color=rec.color,
            associated_image_id=rec.associated_image_id,
            calibration_snapshot=preserved_snap,
            target_unit=preserved_unit,
        )
        rec.points = updated.points
        rec.pixel_value = updated.pixel_value
        rec.secondary_pixel_values = updated.secondary_pixel_values
        rec.physical_value = updated.physical_value
        rec.secondary_physical_values = updated.secondary_physical_values
        rec.unit = updated.unit
        rec.calibration_profile_id = updated.calibration_profile_id
        rec.calibration_snapshot = updated.calibration_snapshot
        rec.parameters = updated.parameters
        if preserved_edge_snap is not None:
            rec.parameters["edge_snapping"] = preserved_edge_snap
        if preserved_geom_refs is not None:
            rec.parameters["geometry_references"] = preserved_geom_refs

    # ------------------------------------------------------------------
    # Hit Testing in Image Space
    # ------------------------------------------------------------------

    def hit_test_vertex(
        self,
        image_point: Point2D,
        tolerance_image_px: float = 8.0,
    ) -> tuple[MeasurementRecord, int] | None:
        """Find (record, vertex_index) if `image_point` is within tolerance of a visible handle."""
        ordered = sorted(self._records, key=lambda r: 0 if r.selected else 1)
        for rec in ordered:
            if not rec.visible:
                continue
            for idx, pt in enumerate(rec.points):
                if image_point.distance_to(pt) <= tolerance_image_px:
                    return (rec, idx)
        return None

    def hit_test_measurement(
        self,
        image_point: Point2D,
        tolerance_image_px: float = 8.0,
    ) -> MeasurementRecord | None:
        """Find topmost visible measurement whose geometry lies within `tolerance_image_px`."""
        vertex_hit = self.hit_test_vertex(image_point, tolerance_image_px)
        if vertex_hit is not None:
            return vertex_hit[0]

        for rec in reversed(self._records):
            if not rec.visible or not rec.points:
                continue
            if self._distance_to_record_geometry(rec, image_point) <= tolerance_image_px:
                return rec
        return None

    @staticmethod
    def _distance_to_record_geometry(rec: MeasurementRecord, pt: Point2D) -> float:
        pts = rec.points
        mtype = rec.measurement_type

        if mtype == MeasurementToolType.POINT:
            return pt.distance_to(pts[0])

        if mtype in (
            MeasurementToolType.DISTANCE,
            MeasurementToolType.HORIZONTAL_DISTANCE,
            MeasurementToolType.VERTICAL_DISTANCE,
            MeasurementToolType.DIAMETER,
        ):
            return point_to_segment_distance(pt, pts[0], pts[1])

        if mtype == MeasurementToolType.PARALLEL_LINE and len(pts) >= 3:
            d1 = point_to_segment_distance(pt, pts[0], pts[1])
            foot = Point2D(
                float(rec.parameters.get("foot_x", pts[0].x)),
                float(rec.parameters.get("foot_y", pts[0].y)),
            )
            d2 = point_to_segment_distance(pt, foot, pts[2])
            return min(d1, d2)

        if mtype in (MeasurementToolType.POLYLINE, MeasurementToolType.ANGLE):
            return min(
                point_to_segment_distance(pt, pts[i], pts[i + 1])
                for i in range(len(pts) - 1)
            )

        if mtype in (MeasurementToolType.POLYGON, MeasurementToolType.FREEHAND_AREA):
            return min(
                point_to_segment_distance(pt, pts[i], pts[(i + 1) % len(pts)])
                for i in range(len(pts))
            )

        if mtype == MeasurementToolType.RECTANGLE and len(pts) >= 2:
            x0, x1 = min(pts[0].x, pts[1].x), max(pts[0].x, pts[1].x)
            y0, y1 = min(pts[0].y, pts[1].y), max(pts[0].y, pts[1].y)
            corners = [Point2D(x0, y0), Point2D(x1, y0), Point2D(x1, y1), Point2D(x0, y1)]
            return min(
                point_to_segment_distance(pt, corners[i], corners[(i + 1) % 4])
                for i in range(4)
            )

        if mtype in (
            MeasurementToolType.CIRCLE_CENTER,
            MeasurementToolType.CIRCLE_THREE_POINT,
            MeasurementToolType.RADIUS,
            MeasurementToolType.ARC,
        ):
            cx = float(rec.parameters.get("center_x", pts[0].x))
            cy = float(rec.parameters.get("center_y", pts[0].y))
            r = float(rec.secondary_pixel_values.get("radius", 0.0))
            dist_to_rim = abs(pt.distance_to(Point2D(cx, cy)) - r)
            if mtype == MeasurementToolType.RADIUS and len(pts) >= 2:
                return min(dist_to_rim, point_to_segment_distance(pt, pts[0], pts[1]))
            return dist_to_rim

        if mtype == MeasurementToolType.ELLIPSE and len(pts) >= 2:
            cx = float(rec.parameters.get("center_x", (pts[0].x + pts[1].x) * 0.5))
            cy = float(rec.parameters.get("center_y", (pts[0].y + pts[1].y) * 0.5))
            a = max(1.0, float(rec.secondary_pixel_values.get("semi_axis_a", 1.0)))
            b = max(1.0, float(rec.secondary_pixel_values.get("semi_axis_b", 1.0)))
            norm = math.hypot((pt.x - cx) / a, (pt.y - cy) / b)
            return abs(norm - 1.0) * min(a, b)

        return min(pt.distance_to(p) for p in pts)

    # ------------------------------------------------------------------
    # Undo / Redo Stack
    # ------------------------------------------------------------------

    def push_undo_snapshot(self) -> None:
        """Explicitly save current state onto the undo stack before an interactive drag."""
        self._push_undo()

    def _push_undo(self) -> None:
        self._undo_stack.append(copy.deepcopy(self._records))
        self._redo_stack.clear()

    def can_undo(self) -> bool:
        """Return True if an undo state is available."""
        return bool(self._undo_stack)

    def can_redo(self) -> bool:
        """Return True if a redo state is available."""
        return bool(self._redo_stack)

    def undo(self) -> bool:
        """Restore previous measurement list state."""
        if not self._undo_stack:
            return False
        self._redo_stack.append(copy.deepcopy(self._records))
        self._records = self._undo_stack.pop()
        return True

    def redo(self) -> bool:
        """Reapply an undone measurement list state."""
        if not self._redo_stack:
            return False
        self._undo_stack.append(copy.deepcopy(self._records))
        self._records = self._redo_stack.pop()
        return True
