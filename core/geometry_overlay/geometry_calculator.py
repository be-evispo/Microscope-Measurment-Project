"""Pure geometric and derived-dimension calculations for Geometry Overlays.

Coordinate Convention:
    Source-image pixel coordinates have ``+X`` pointing right and ``+Y``
    pointing downward.
    - ``line_orientation`` is measured in degrees in ``[0.0, 180.0)``
      relative to the positive image ``+X`` axis (undirected line angle
      in image space, where ``atan2(dy, dx)`` in degrees is normalized
      modulo ``180.0``).
    - ``line_to_line_angle`` is the acute unsigned angle in ``[0.0, 90.0]``
      degrees between two non-degenerate lines.

Calibration Convention:
    Calculations always compute full-precision image-space ``pixel_value``
    without premature rounding. An optional ``CalibrationSnapshot`` (from
    ``core.calibration.calibration_models``) may be supplied to convert
    pixel results into physical units. When calibration is ``None`` or
    invalid (``not snapshot.is_valid``), ``physical_value`` is ``None``.
"""

from __future__ import annotations

import math
from typing import Protocol, runtime_checkable

from app.constants import MeasurementUnit
from core.geometry_overlay.geometry_models import (
    CircleGeometry,
    DimensionStatus,
    GeometryDimension,
    GeometryDimensionType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.measurement.coordinate_transform import Point2D
from core.measurement.geometry import euclidean_distance, parallel_line_distance


@runtime_checkable
class CalibrationAdapter(Protocol):
    """Minimal read-only calibration interface required for physical conversion."""

    @property
    def calibration_id(self) -> str: ...

    @property
    def is_valid(self) -> bool: ...

    @property
    def is_anisotropic(self) -> bool: ...

    def distance_between_points(
        self, p1: Point2D, p2: Point2D, target_unit: MeasurementUnit = MeasurementUnit.MICROMETER
    ) -> float: ...

    def factor_in_unit(self, target_unit: MeasurementUnit) -> float: ...

    def area_factor_in_unit(self, target_unit: MeasurementUnit) -> float: ...


class GeometryCalculator:
    """Stateless pure calculator for all supported geometry overlay dimensions."""

    DEFAULT_PARALLEL_ANGLE_TOL_RAD: float = 1e-3
    DEGENERATE_LENGTH_TOL: float = 1e-9

    def __init__(self, parallel_angle_tol_rad: float = DEFAULT_PARALLEL_ANGLE_TOL_RAD) -> None:
        self.parallel_angle_tol_rad = float(parallel_angle_tol_rad)

    @staticmethod
    def _has_valid_calibration(calibration: CalibrationAdapter | None) -> bool:
        return calibration is not None and bool(calibration.is_valid)

    @staticmethod
    def _unit_for(calibration: CalibrationAdapter | None, target_unit: MeasurementUnit, valid_physical: bool) -> str:
        if valid_physical and calibration is not None:
            return target_unit.value
        return MeasurementUnit.PIXEL.value

    @staticmethod
    def _cal_ref(calibration: CalibrationAdapter | None, valid_physical: bool) -> str | None:
        if valid_physical and calibration is not None:
            return str(calibration.calibration_id)
        return None

    def point_to_point_distance(
        self,
        p1: PointGeometry,
        p2: PointGeometry,
        calibration: CalibrationAdapter | None = None,
        target_unit: MeasurementUnit = MeasurementUnit.MICROMETER,
    ) -> GeometryDimension:
        """Compute Euclidean distance between two PointGeometry objects."""
        px = euclidean_distance(p1.position, p2.position)
        phys: float | None = None
        has_cal = self._has_valid_calibration(calibration)
        if has_cal and calibration is not None:
            phys = calibration.distance_between_points(p1.position, p2.position, target_unit)

        return GeometryDimension(
            dimension_type=GeometryDimensionType.POINT_TO_POINT_DISTANCE,
            source_geometry_ids=(p1.geometry_id, p2.geometry_id),
            pixel_value=px,
            physical_value=phys,
            unit=self._unit_for(calibration, target_unit, has_cal),
            calibration_reference=self._cal_ref(calibration, has_cal),
            status=DimensionStatus.VALID,
            metadata={"coincident": px <= self.DEGENERATE_LENGTH_TOL},
        )

    def line_length(
        self,
        line: LineGeometry,
        calibration: CalibrationAdapter | None = None,
        target_unit: MeasurementUnit = MeasurementUnit.MICROMETER,
    ) -> GeometryDimension:
        """Compute Euclidean length of a LineGeometry."""
        px = euclidean_distance(line.start, line.end)
        is_deg = px <= self.DEGENERATE_LENGTH_TOL
        phys: float | None = None
        has_cal = self._has_valid_calibration(calibration)
        if has_cal and calibration is not None:
            phys = 0.0 if is_deg else calibration.distance_between_points(line.start, line.end, target_unit)

        return GeometryDimension(
            dimension_type=GeometryDimensionType.LINE_LENGTH,
            source_geometry_ids=(line.geometry_id,),
            pixel_value=px,
            physical_value=phys,
            unit=self._unit_for(calibration, target_unit, has_cal),
            calibration_reference=self._cal_ref(calibration, has_cal),
            status=DimensionStatus.DEGENERATE if is_deg else DimensionStatus.VALID,
            metadata={"degenerate": is_deg},
        )

    def line_orientation(self, line: LineGeometry) -> GeometryDimension:
        """Compute line orientation in [0°, 180°) relative to the positive image +X axis."""
        dx = line.end.x - line.start.x
        dy = line.end.y - line.start.y
        length = math.hypot(dx, dy)
        if length <= self.DEGENERATE_LENGTH_TOL:
            return GeometryDimension(
                dimension_type=GeometryDimensionType.LINE_ORIENTATION,
                source_geometry_ids=(line.geometry_id,),
                pixel_value=None,
                physical_value=None,
                unit="deg",
                status=DimensionStatus.DEGENERATE,
                metadata={"reason": "zero_length_line"},
            )

        angle_deg = math.degrees(math.atan2(dy, dx)) % 180.0
        if angle_deg >= 180.0 or math.isclose(angle_deg, 180.0, abs_tol=1e-12):
            angle_deg = 0.0
        return GeometryDimension(
            dimension_type=GeometryDimensionType.LINE_ORIENTATION,
            source_geometry_ids=(line.geometry_id,),
            pixel_value=angle_deg,
            physical_value=angle_deg,
            unit="deg",
            status=DimensionStatus.VALID,
            metadata={"convention": "image_plus_x_y_down_mod_180"},
        )

    def circle_radius(
        self,
        circle: CircleGeometry,
        calibration: CalibrationAdapter | None = None,
        target_unit: MeasurementUnit = MeasurementUnit.MICROMETER,
    ) -> GeometryDimension:
        """Compute circle radius; refuses single physical value if calibration is anisotropic."""
        r = float(circle.radius)
        is_deg = r <= self.DEGENERATE_LENGTH_TOL
        has_cal = self._has_valid_calibration(calibration)

        if has_cal and calibration is not None and calibration.is_anisotropic:
            return GeometryDimension(
                dimension_type=GeometryDimensionType.CIRCLE_RADIUS,
                source_geometry_ids=(circle.geometry_id,),
                pixel_value=r,
                physical_value=None,
                unit=MeasurementUnit.PIXEL.value,
                calibration_reference=None,
                status=DimensionStatus.ANISOTROPIC_AMBIGUOUS,
                metadata={"reason": "anisotropic_calibration_ambiguous_for_circle", "degenerate": is_deg},
            )

        phys: float | None = None
        if has_cal and calibration is not None:
            phys = r * calibration.factor_in_unit(target_unit)

        return GeometryDimension(
            dimension_type=GeometryDimensionType.CIRCLE_RADIUS,
            source_geometry_ids=(circle.geometry_id,),
            pixel_value=r,
            physical_value=phys,
            unit=self._unit_for(calibration, target_unit, has_cal),
            calibration_reference=self._cal_ref(calibration, has_cal),
            status=DimensionStatus.DEGENERATE if is_deg else DimensionStatus.VALID,
            metadata={"degenerate": is_deg},
        )

    def circle_diameter(
        self,
        circle: CircleGeometry,
        calibration: CalibrationAdapter | None = None,
        target_unit: MeasurementUnit = MeasurementUnit.MICROMETER,
    ) -> GeometryDimension:
        """Compute circle diameter (2 * radius); refuses single physical value if anisotropic."""
        d = 2.0 * float(circle.radius)
        is_deg = circle.radius <= self.DEGENERATE_LENGTH_TOL
        has_cal = self._has_valid_calibration(calibration)

        if has_cal and calibration is not None and calibration.is_anisotropic:
            return GeometryDimension(
                dimension_type=GeometryDimensionType.CIRCLE_DIAMETER,
                source_geometry_ids=(circle.geometry_id,),
                pixel_value=d,
                physical_value=None,
                unit=MeasurementUnit.PIXEL.value,
                calibration_reference=None,
                status=DimensionStatus.ANISOTROPIC_AMBIGUOUS,
                metadata={"reason": "anisotropic_calibration_ambiguous_for_circle", "degenerate": is_deg},
            )

        phys: float | None = None
        if has_cal and calibration is not None:
            phys = d * calibration.factor_in_unit(target_unit)

        return GeometryDimension(
            dimension_type=GeometryDimensionType.CIRCLE_DIAMETER,
            source_geometry_ids=(circle.geometry_id,),
            pixel_value=d,
            physical_value=phys,
            unit=self._unit_for(calibration, target_unit, has_cal),
            calibration_reference=self._cal_ref(calibration, has_cal),
            status=DimensionStatus.DEGENERATE if is_deg else DimensionStatus.VALID,
            metadata={"degenerate": is_deg},
        )

    def circle_center_distance(
        self,
        c1: CircleGeometry,
        c2: CircleGeometry,
        calibration: CalibrationAdapter | None = None,
        target_unit: MeasurementUnit = MeasurementUnit.MICROMETER,
    ) -> GeometryDimension:
        """Compute center-to-center distance between two circles."""
        px = euclidean_distance(c1.center, c2.center)
        has_cal = self._has_valid_calibration(calibration)
        phys: float | None = None
        if has_cal and calibration is not None:
            phys = calibration.distance_between_points(c1.center, c2.center, target_unit)

        return GeometryDimension(
            dimension_type=GeometryDimensionType.CIRCLE_CENTER_DISTANCE,
            source_geometry_ids=(c1.geometry_id, c2.geometry_id),
            pixel_value=px,
            physical_value=phys,
            unit=self._unit_for(calibration, target_unit, has_cal),
            calibration_reference=self._cal_ref(calibration, has_cal),
            status=DimensionStatus.VALID,
            metadata={"concentric": px <= self.DEGENERATE_LENGTH_TOL},
        )

    def circle_edge_clearance(
        self,
        c1: CircleGeometry,
        c2: CircleGeometry,
        calibration: CalibrationAdapter | None = None,
        target_unit: MeasurementUnit = MeasurementUnit.MICROMETER,
    ) -> GeometryDimension:
        """Compute outer edge-to-edge clearance: center_distance - r1 - r2.

        Positive = separate; 0 = externally tangent; negative = overlapping/intersecting.
        """
        center_dist_px = euclidean_distance(c1.center, c2.center)
        clearance_px = center_dist_px - c1.radius - c2.radius

        if c1.radius <= self.DEGENERATE_LENGTH_TOL or c2.radius <= self.DEGENERATE_LENGTH_TOL:
            rel = "degenerate_radius"
        elif math.isclose(clearance_px, 0.0, abs_tol=1e-9):
            rel = "externally_tangent"
        elif clearance_px > 0.0:
            rel = "separate"
        else:
            rel = "overlapping"

        has_cal = self._has_valid_calibration(calibration)
        if has_cal and calibration is not None and calibration.is_anisotropic:
            return GeometryDimension(
                dimension_type=GeometryDimensionType.CIRCLE_EDGE_CLEARANCE,
                source_geometry_ids=(c1.geometry_id, c2.geometry_id),
                pixel_value=clearance_px,
                physical_value=None,
                unit=MeasurementUnit.PIXEL.value,
                calibration_reference=None,
                status=DimensionStatus.ANISOTROPIC_AMBIGUOUS,
                metadata={
                    "relationship": rel,
                    "center_distance_px": center_dist_px,
                    "reason": "anisotropic_calibration_ambiguous_for_circle_clearance",
                },
            )

        phys: float | None = None
        if has_cal and calibration is not None:
            phys = clearance_px * calibration.factor_in_unit(target_unit)

        return GeometryDimension(
            dimension_type=GeometryDimensionType.CIRCLE_EDGE_CLEARANCE,
            source_geometry_ids=(c1.geometry_id, c2.geometry_id),
            pixel_value=clearance_px,
            physical_value=phys,
            unit=self._unit_for(calibration, target_unit, has_cal),
            calibration_reference=self._cal_ref(calibration, has_cal),
            status=DimensionStatus.VALID,
            metadata={"relationship": rel, "center_distance_px": center_dist_px},
        )

    def point_to_line_distance(
        self,
        point: PointGeometry,
        line: LineGeometry,
        calibration: CalibrationAdapter | None = None,
        target_unit: MeasurementUnit = MeasurementUnit.MICROMETER,
    ) -> GeometryDimension:
        """Compute perpendicular distance from a PointGeometry to the infinite line of LineGeometry."""
        if euclidean_distance(line.start, line.end) <= self.DEGENERATE_LENGTH_TOL:
            return GeometryDimension(
                dimension_type=GeometryDimensionType.POINT_TO_LINE_DISTANCE,
                source_geometry_ids=(point.geometry_id, line.geometry_id),
                pixel_value=None,
                physical_value=None,
                unit=MeasurementUnit.PIXEL.value,
                status=DimensionStatus.DEGENERATE,
                metadata={"reason": "zero_length_line"},
            )

        px, foot = parallel_line_distance(line.start, line.end, point.position)
        has_cal = self._has_valid_calibration(calibration)
        phys: float | None = None
        if has_cal and calibration is not None:
            phys = calibration.distance_between_points(point.position, foot, target_unit)

        return GeometryDimension(
            dimension_type=GeometryDimensionType.POINT_TO_LINE_DISTANCE,
            source_geometry_ids=(point.geometry_id, line.geometry_id),
            pixel_value=px,
            physical_value=phys,
            unit=self._unit_for(calibration, target_unit, has_cal),
            calibration_reference=self._cal_ref(calibration, has_cal),
            status=DimensionStatus.VALID,
            metadata={"foot": (foot.x, foot.y)},
        )

    def line_to_line_angle(self, l1: LineGeometry, l2: LineGeometry) -> GeometryDimension:
        """Compute acute unsigned angle in [0°, 90°] between two lines."""
        dx1, dy1 = l1.end.x - l1.start.x, l1.end.y - l1.start.y
        dx2, dy2 = l2.end.x - l2.start.x, l2.end.y - l2.start.y
        len1 = math.hypot(dx1, dy1)
        len2 = math.hypot(dx2, dy2)
        if len1 <= self.DEGENERATE_LENGTH_TOL or len2 <= self.DEGENERATE_LENGTH_TOL:
            return GeometryDimension(
                dimension_type=GeometryDimensionType.LINE_TO_LINE_ANGLE,
                source_geometry_ids=(l1.geometry_id, l2.geometry_id),
                pixel_value=None,
                physical_value=None,
                unit="deg",
                status=DimensionStatus.DEGENERATE,
                metadata={"reason": "zero_length_line"},
            )

        ux1, uy1 = dx1 / len1, dy1 / len1
        ux2, uy2 = dx2 / len2, dy2 / len2
        cross = abs(ux1 * uy2 - uy1 * ux2)
        dot = abs(ux1 * ux2 + uy1 * uy2)
        angle_deg = math.degrees(math.atan2(cross, dot))
        return GeometryDimension(
            dimension_type=GeometryDimensionType.LINE_TO_LINE_ANGLE,
            source_geometry_ids=(l1.geometry_id, l2.geometry_id),
            pixel_value=angle_deg,
            physical_value=angle_deg,
            unit="deg",
            status=DimensionStatus.VALID,
            metadata={"acute": True},
        )

    def parallel_line_separation(
        self,
        l1: LineGeometry,
        l2: LineGeometry,
        calibration: CalibrationAdapter | None = None,
        target_unit: MeasurementUnit = MeasurementUnit.MICROMETER,
    ) -> GeometryDimension:
        """Compute perpendicular separation between two parallel lines.

        Explicitly rejects degenerate or non-parallel lines without returning a
        misleading distance.
        """
        dx1, dy1 = l1.end.x - l1.start.x, l1.end.y - l1.start.y
        dx2, dy2 = l2.end.x - l2.start.x, l2.end.y - l2.start.y
        len1 = math.hypot(dx1, dy1)
        len2 = math.hypot(dx2, dy2)
        if len1 <= self.DEGENERATE_LENGTH_TOL or len2 <= self.DEGENERATE_LENGTH_TOL:
            return GeometryDimension(
                dimension_type=GeometryDimensionType.PARALLEL_LINE_SEPARATION,
                source_geometry_ids=(l1.geometry_id, l2.geometry_id),
                pixel_value=None,
                physical_value=None,
                unit=MeasurementUnit.PIXEL.value,
                status=DimensionStatus.DEGENERATE,
                metadata={"reason": "zero_length_line"},
            )

        sin_theta = abs((dx1 * dy2 - dy1 * dx2) / (len1 * len2))
        if sin_theta > math.sin(self.parallel_angle_tol_rad):
            angle_deg = math.degrees(math.asin(min(1.0, sin_theta)))
            return GeometryDimension(
                dimension_type=GeometryDimensionType.PARALLEL_LINE_SEPARATION,
                source_geometry_ids=(l1.geometry_id, l2.geometry_id),
                pixel_value=None,
                physical_value=None,
                unit=MeasurementUnit.PIXEL.value,
                status=DimensionStatus.NON_PARALLEL,
                metadata={"reason": "lines_not_parallel", "angle_deg": angle_deg},
            )

        px, foot = parallel_line_distance(l1.start, l1.end, l2.start)
        has_cal = self._has_valid_calibration(calibration)
        phys: float | None = None
        if has_cal and calibration is not None:
            phys = calibration.distance_between_points(l2.start, foot, target_unit)

        return GeometryDimension(
            dimension_type=GeometryDimensionType.PARALLEL_LINE_SEPARATION,
            source_geometry_ids=(l1.geometry_id, l2.geometry_id),
            pixel_value=px,
            physical_value=phys,
            unit=self._unit_for(calibration, target_unit, has_cal),
            calibration_reference=self._cal_ref(calibration, has_cal),
            status=DimensionStatus.VALID,
            metadata={"foot": (foot.x, foot.y)},
        )

    def rectangle_width(
        self,
        rect: RectangleGeometry,
        calibration: CalibrationAdapter | None = None,
        target_unit: MeasurementUnit = MeasurementUnit.MICROMETER,
    ) -> GeometryDimension:
        """Compute rectangle width along image +X axis."""
        w = float(rect.width)
        is_deg = w <= self.DEGENERATE_LENGTH_TOL
        has_cal = self._has_valid_calibration(calibration)
        phys: float | None = None
        if has_cal and calibration is not None:
            p_end = Point2D(rect.origin.x + w, rect.origin.y)
            phys = 0.0 if is_deg else calibration.distance_between_points(rect.origin, p_end, target_unit)

        return GeometryDimension(
            dimension_type=GeometryDimensionType.RECTANGLE_WIDTH,
            source_geometry_ids=(rect.geometry_id,),
            pixel_value=w,
            physical_value=phys,
            unit=self._unit_for(calibration, target_unit, has_cal),
            calibration_reference=self._cal_ref(calibration, has_cal),
            status=DimensionStatus.DEGENERATE if is_deg else DimensionStatus.VALID,
            metadata={"degenerate": is_deg},
        )

    def rectangle_height(
        self,
        rect: RectangleGeometry,
        calibration: CalibrationAdapter | None = None,
        target_unit: MeasurementUnit = MeasurementUnit.MICROMETER,
    ) -> GeometryDimension:
        """Compute rectangle height along image +Y axis."""
        h = float(rect.height)
        is_deg = h <= self.DEGENERATE_LENGTH_TOL
        has_cal = self._has_valid_calibration(calibration)
        phys: float | None = None
        if has_cal and calibration is not None:
            p_end = Point2D(rect.origin.x, rect.origin.y + h)
            phys = 0.0 if is_deg else calibration.distance_between_points(rect.origin, p_end, target_unit)

        return GeometryDimension(
            dimension_type=GeometryDimensionType.RECTANGLE_HEIGHT,
            source_geometry_ids=(rect.geometry_id,),
            pixel_value=h,
            physical_value=phys,
            unit=self._unit_for(calibration, target_unit, has_cal),
            calibration_reference=self._cal_ref(calibration, has_cal),
            status=DimensionStatus.DEGENERATE if is_deg else DimensionStatus.VALID,
            metadata={"degenerate": is_deg},
        )

    def rectangle_area(
        self,
        rect: RectangleGeometry,
        calibration: CalibrationAdapter | None = None,
        target_unit: MeasurementUnit = MeasurementUnit.MICROMETER,
    ) -> GeometryDimension:
        """Compute rectangle area (width * height)."""
        area_px = float(rect.width) * float(rect.height)
        is_deg = rect.width <= self.DEGENERATE_LENGTH_TOL or rect.height <= self.DEGENERATE_LENGTH_TOL
        has_cal = self._has_valid_calibration(calibration)
        phys: float | None = None
        if has_cal and calibration is not None:
            phys = area_px * calibration.area_factor_in_unit(target_unit)

        unit = f"{target_unit.value}^2" if has_cal else "px^2"
        return GeometryDimension(
            dimension_type=GeometryDimensionType.RECTANGLE_AREA,
            source_geometry_ids=(rect.geometry_id,),
            pixel_value=area_px,
            physical_value=phys,
            unit=unit,
            calibration_reference=self._cal_ref(calibration, has_cal),
            status=DimensionStatus.DEGENERATE if is_deg else DimensionStatus.VALID,
            metadata={"degenerate": is_deg},
        )

    def rectangle_perimeter(
        self,
        rect: RectangleGeometry,
        calibration: CalibrationAdapter | None = None,
        target_unit: MeasurementUnit = MeasurementUnit.MICROMETER,
    ) -> GeometryDimension:
        """Compute rectangle perimeter 2 * (width + height)."""
        perim_px = 2.0 * (float(rect.width) + float(rect.height))
        is_deg = rect.width <= self.DEGENERATE_LENGTH_TOL or rect.height <= self.DEGENERATE_LENGTH_TOL
        has_cal = self._has_valid_calibration(calibration)
        phys: float | None = None
        if has_cal and calibration is not None:
            w_dim = self.rectangle_width(rect, calibration, target_unit)
            h_dim = self.rectangle_height(rect, calibration, target_unit)
            if w_dim.physical_value is not None and h_dim.physical_value is not None:
                phys = 2.0 * (w_dim.physical_value + h_dim.physical_value)

        return GeometryDimension(
            dimension_type=GeometryDimensionType.RECTANGLE_PERIMETER,
            source_geometry_ids=(rect.geometry_id,),
            pixel_value=perim_px,
            physical_value=phys,
            unit=self._unit_for(calibration, target_unit, has_cal),
            calibration_reference=self._cal_ref(calibration, has_cal),
            status=DimensionStatus.DEGENERATE if is_deg else DimensionStatus.VALID,
            metadata={"degenerate": is_deg},
        )
