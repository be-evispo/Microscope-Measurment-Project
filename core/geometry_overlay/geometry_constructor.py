"""Qt-independent Exact Geometry Construction Engine for MicroMeasure.

Coordinate & Angle Convention:
    Source-image pixel coordinates have ``+X`` pointing right and ``+Y``
    pointing downward.
    - For a line starting at ``(x0, y0)`` with image-space length ``L`` and
      angle ``theta`` relative to ``+X``:
          ``x1 = x0 + L * cos(theta)``
          ``y1 = y0 + L * sin(theta)``
    - Because ``+Y`` points downward on screen, positive angles
      (``0 < theta < 180 deg``) rotate **clockwise** on screen.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import math
from typing import Any

from app.constants import MeasurementUnit
from core.calibration.calibration_models import (
    CalibrationSnapshot,
    unit_to_um_factor,
)
from core.geometry_overlay.geometry_models import (
    GEOMETRY_SUPPORTED_UNITS,
    CircleGeometry,
    GeometryAppearance,
    GeometryDefinitionSpec,
    GeometryInputMode,
    GeometryObject,
    GeometryType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    _coerce_supported_unit,
    _validate_finite_float,
)
from core.measurement.coordinate_transform import Point2D


class ConstructionStatus(str, Enum):
    """Typed status codes for exact geometry construction and refinement."""

    VALID = "valid"
    INVALID_PARAMETER = "invalid_parameter"
    CALIBRATION_REQUIRED = "calibration_required"
    ANISOTROPIC_CALIBRATION_UNSUPPORTED = "anisotropic_calibration_unsupported"
    GEOMETRY_LOCKED = "geometry_locked"
    UNSUPPORTED_GEOMETRY_TYPE = "unsupported_geometry_type"


class GeometryConstructionError(ValueError):
    """Deterministic typed error raised when exact geometry construction fails."""

    def __init__(self, status: ConstructionStatus, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class LineAngleRelationship(str, Enum):
    """Angular relationship between a constructed line and a reference line."""

    PARALLEL = "parallel"
    PERPENDICULAR = "perpendicular"
    RELATIVE_ANGLE = "relative_angle"


@dataclass(frozen=True)
class ReferenceLineSnapshot:
    """Immutable point-in-time snapshot of a reference LineGeometry."""

    geometry_id: str
    image_id: str | None
    start: Point2D
    end: Point2D
    reference_orientation_deg: float
    acquired_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(frozen=True)
class ReferenceAngleResult:
    """Immutable result of computing a construction angle from a reference line."""

    reference_orientation_deg: float
    resulting_angle_deg: float
    relationship: LineAngleRelationship
    direction: int
    angular_offset_deg: float
    angle_in_physical_space: bool


def compute_reference_line_angle(
    reference: LineGeometry | ReferenceLineSnapshot,
    relationship: LineAngleRelationship | str,
    *,
    direction: int = 1,
    angular_offset_deg: float = 0.0,
    angle_in_physical_space: bool = False,
    calibration: CalibrationSnapshot | None = None,
) -> ReferenceAngleResult:
    """Compute a directed construction angle in [0°, 360°) from a reference line.

    Image coordinates use +X right and +Y down; positive angular offsets rotate
    visually clockwise. Reference orientation is normalized to [0°, 180°) so the
    result is invariant to reversing reference line endpoints.
    """
    if isinstance(reference, (LineGeometry, ReferenceLineSnapshot)):
        start = GeometryConstructionEngine._validate_point(reference.start, "reference.start")
        end = GeometryConstructionEngine._validate_point(reference.end, "reference.end")
    else:
        raise GeometryConstructionError(
            ConstructionStatus.UNSUPPORTED_GEOMETRY_TYPE,
            f"Expected LineGeometry or ReferenceLineSnapshot, got {type(reference).__name__}.",
        )

    try:
        rel = (
            relationship
            if isinstance(relationship, LineAngleRelationship)
            else LineAngleRelationship(relationship)
        )
    except ValueError as exc:
        raise GeometryConstructionError(
            ConstructionStatus.INVALID_PARAMETER,
            f"Unsupported line angle relationship: {relationship!r}.",
        ) from exc

    if isinstance(direction, bool) or direction not in (1, -1):
        raise GeometryConstructionError(
            ConstructionStatus.INVALID_PARAMETER,
            f"direction must be +1 or -1, got {direction!r}.",
        )

    offset = GeometryConstructionEngine._validate_finite(angular_offset_deg, "angular_offset_deg")

    dx_px = end.x - start.x
    dy_px = end.y - start.y
    if math.hypot(dx_px, dy_px) <= GeometryConstructionEngine.DEGENERATE_TOL:
        raise GeometryConstructionError(
            ConstructionStatus.INVALID_PARAMETER,
            "Reference line has zero length and cannot define an orientation.",
        )

    if angle_in_physical_space:
        cal = GeometryConstructionEngine._require_valid_calibration(
            calibration, MeasurementUnit.MICROMETER
        )
        assert cal is not None
        # Validate non-singular linear calibration matrix
        GeometryConstructionEngine._extract_linear_2x2(cal)
        ps = cal.point_to_physical_um(start)
        pe = cal.point_to_physical_um(end)
        dx_um = pe.x - ps.x
        dy_um = pe.y - ps.y
        if math.hypot(dx_um, dy_um) <= GeometryConstructionEngine.DEGENERATE_TOL:
            raise GeometryConstructionError(
                ConstructionStatus.INVALID_PARAMETER,
                "Reference line has zero physical length under active calibration.",
            )
        ref_orient = math.degrees(math.atan2(dy_um, dx_um)) % 180.0
    else:
        ref_orient = math.degrees(math.atan2(dy_px, dx_px)) % 180.0

    if ref_orient >= 180.0 or math.isclose(ref_orient, 180.0, abs_tol=1e-12):
        ref_orient = 0.0

    if rel == LineAngleRelationship.PARALLEL:
        raw_out = ref_orient if direction == 1 else (ref_orient + 180.0)
        effective_offset = 0.0 if direction == 1 else 180.0
    elif rel == LineAngleRelationship.PERPENDICULAR:
        effective_offset = 90.0 if direction == 1 else -90.0
        raw_out = ref_orient + effective_offset
    else:  # RELATIVE_ANGLE
        effective_offset = offset
        raw_out = ref_orient + offset

    resulting_angle = GeometryConstructionEngine._normalize_angle_deg(raw_out)
    return ReferenceAngleResult(
        reference_orientation_deg=float(ref_orient),
        resulting_angle_deg=float(resulting_angle),
        relationship=rel,
        direction=int(direction),
        angular_offset_deg=float(effective_offset),
        angle_in_physical_space=bool(angle_in_physical_space),
    )


@dataclass(frozen=True)
class ConstructionResult:
    """Immutable preview/result returned by ``GeometryConstructionEngine``."""

    geometry: GeometryObject
    status: ConstructionStatus = ConstructionStatus.VALID
    pixel_metrics: dict[str, float] = field(default_factory=dict)
    physical_metrics: dict[str, float] | None = None
    warnings: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


class GeometryConstructionEngine:
    """Pure domain engine for exact numeric construction and interactive refinement."""

    DIAMETER_REL_TOL: float = 1e-9
    DIAMETER_ABS_TOL: float = 1e-12
    DEGENERATE_TOL: float = 1e-12

    @staticmethod
    def _validate_point(pt: Point2D, name: str) -> Point2D:
        if not isinstance(pt, Point2D):
            raise GeometryConstructionError(
                ConstructionStatus.INVALID_PARAMETER,
                f"{name} must be a Point2D instance.",
            )
        x = _validate_finite_float(pt.x, f"{name}.x")
        y = _validate_finite_float(pt.y, f"{name}.y")
        return Point2D(x, y)

    @staticmethod
    def _validate_positive(value: Any, name: str) -> float:
        try:
            num = _validate_finite_float(value, name)
        except ValueError as exc:
            raise GeometryConstructionError(ConstructionStatus.INVALID_PARAMETER, str(exc)) from exc
        if num <= 0.0:
            raise GeometryConstructionError(
                ConstructionStatus.INVALID_PARAMETER,
                f"{name} must be > 0, got {num}.",
            )
        return num

    @staticmethod
    def _validate_finite(value: Any, name: str) -> float:
        try:
            return _validate_finite_float(value, name)
        except ValueError as exc:
            raise GeometryConstructionError(ConstructionStatus.INVALID_PARAMETER, str(exc)) from exc

    @staticmethod
    def _validate_unit(unit: MeasurementUnit | str) -> MeasurementUnit:
        try:
            coerced = _coerce_supported_unit(unit, "unit")
        except ValueError as exc:
            raise GeometryConstructionError(ConstructionStatus.INVALID_PARAMETER, str(exc)) from exc
        if coerced not in GEOMETRY_SUPPORTED_UNITS:
            raise GeometryConstructionError(
                ConstructionStatus.INVALID_PARAMETER,
                f"Unsupported geometry construction unit: {coerced.value!r}.",
            )
        return coerced

    @staticmethod
    def _require_valid_calibration(
        calibration: CalibrationSnapshot | None,
        unit: MeasurementUnit,
    ) -> CalibrationSnapshot | None:
        if unit == MeasurementUnit.PIXEL:
            return calibration if (calibration is not None and calibration.is_valid) else None
        if calibration is None or not calibration.is_valid:
            raise GeometryConstructionError(
                ConstructionStatus.CALIBRATION_REQUIRED,
                f"A valid calibration is required for physical-unit construction in '{unit.value}'.",
            )
        return calibration

    @staticmethod
    def _extract_linear_2x2(
        calibration: CalibrationSnapshot,
    ) -> tuple[float, float, float, float]:
        """Return linear 2x2 Jacobian (a00, a01, a10, a11) in um/pixel."""
        mat = calibration.transformation_matrix
        if mat is None:
            return (
                float(calibration.scale_x_um_per_pixel),
                0.0,
                0.0,
                float(calibration.scale_y_um_per_pixel),
            )
        if len(mat) == 2 and len(mat[0]) == 3 and len(mat[1]) == 3:
            a00, a01 = float(mat[0][0]), float(mat[0][1])
            a10, a11 = float(mat[1][0]), float(mat[1][1])
            det = a00 * a11 - a01 * a10
            if not math.isfinite(det) or abs(det) <= 1e-15:
                raise GeometryConstructionError(
                    ConstructionStatus.INVALID_PARAMETER,
                    "Calibration affine transformation matrix is singular.",
                )
            return (a00, a01, a10, a11)
        raise GeometryConstructionError(
            ConstructionStatus.ANISOTROPIC_CALIBRATION_UNSUPPORTED,
            "Projective 3x3 calibration transformation is not supported for exact physical construction.",
        )

    @classmethod
    def _is_anisotropic_or_sheared(cls, calibration: CalibrationSnapshot) -> bool:
        if calibration.transformation_matrix is None:
            return calibration.is_anisotropic
        a00, a01, a10, a11 = cls._extract_linear_2x2(calibration)
        col1_sq = a00 * a00 + a10 * a10
        col2_sq = a01 * a01 + a11 * a11
        dot = a00 * a01 + a10 * a11
        return not (
            math.isclose(col1_sq, col2_sq, rel_tol=1e-6, abs_tol=1e-9)
            and math.isclose(dot, 0.0, abs_tol=1e-9)
        )

    @staticmethod
    def _normalize_angle_deg(angle_deg: float) -> float:
        norm = angle_deg % 360.0
        if math.isclose(norm, 360.0, abs_tol=1e-12):
            return 0.0
        return norm

    # ------------------------------------------------------------------
    # Point Construction
    # ------------------------------------------------------------------

    def construct_point(
        self,
        position: Point2D,
        *,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.NUMERIC,
        label: str = "",
        color: str = "#38BDF8",
        visible: bool = True,
        locked: bool = False,
        snap_provenance: dict[str, Any] | None = None,
        appearance: GeometryAppearance | None = None,
        geometry_id: str | None = None,
        created_at: datetime | None = None,
    ) -> ConstructionResult:
        """Construct a ``PointGeometry`` at exact image or physical coordinates."""
        pos = self._validate_point(position, "position")
        coerced_unit = self._validate_unit(unit)
        cal = self._require_valid_calibration(calibration, coerced_unit)

        if coerced_unit == MeasurementUnit.PIXEL:
            p_img = pos
            physical_metrics: dict[str, float] | None = None
            if cal is not None:
                p_um = cal.point_to_physical_um(p_img)
                physical_metrics = {"x_um": float(p_um.x), "y_um": float(p_um.y)}
        else:
            assert cal is not None
            a00, a01, a10, a11 = self._extract_linear_2x2(cal)
            factor = unit_to_um_factor(coerced_unit)
            x_um = pos.x * factor
            y_um = pos.y * factor
            tx_um = float(cal.transformation_matrix[0][2]) if cal.transformation_matrix is not None else 0.0
            ty_um = float(cal.transformation_matrix[1][2]) if cal.transformation_matrix is not None else 0.0
            rhs_x = x_um - tx_um
            rhs_y = y_um - ty_um
            det = a00 * a11 - a01 * a10
            x_px = (a11 * rhs_x - a01 * rhs_y) / det
            y_px = (-a10 * rhs_x + a00 * rhs_y) / det
            p_img = Point2D(x_px, y_px)
            physical_metrics = {
                "x": float(pos.x),
                "y": float(pos.y),
                "x_um": float(x_um),
                "y_um": float(y_um),
            }

        now = datetime.now(timezone.utc)
        spec = GeometryDefinitionSpec(
            input_mode=input_mode,
            unit=coerced_unit,
            parameters={},
            calibration_id=cal.calibration_id if (cal is not None and coerced_unit != MeasurementUnit.PIXEL) else None,
            calibration_version=cal.version if (cal is not None and coerced_unit != MeasurementUnit.PIXEL) else None,
            created_at=created_at or now,
            updated_at=now,
        )
        kwargs: dict[str, Any] = {
            "position": p_img,
            "label": label,
            "color": color,
            "visible": bool(visible),
            "locked": bool(locked),
            "snap_provenance": dict(snap_provenance or {}),
            "definition_spec": spec,
            "appearance": appearance if appearance is not None else GeometryAppearance(),
        }
        if geometry_id is not None:
            kwargs["geometry_id"] = geometry_id
        if created_at is not None:
            kwargs["created_at"] = created_at
        pt = PointGeometry(**kwargs)

        return ConstructionResult(
            geometry=pt,
            status=ConstructionStatus.VALID,
            pixel_metrics={"x_px": float(p_img.x), "y_px": float(p_img.y)},
            physical_metrics=physical_metrics,
            metadata={
                "is_anisotropic": bool(cal.is_anisotropic) if cal is not None else False,
                "calibration_id": cal.calibration_id if cal is not None else None,
                "calibration_version": cal.version if cal is not None else None,
            },
        )

    def refine_point(
        self,
        existing: PointGeometry,
        *,
        x: float | None = None,
        y: float | None = None,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.HYBRID,
    ) -> ConstructionResult:
        """Refine an existing ``PointGeometry`` to exact coordinates."""
        if not isinstance(existing, PointGeometry):
            raise GeometryConstructionError(
                ConstructionStatus.UNSUPPORTED_GEOMETRY_TYPE,
                f"Expected PointGeometry, got {type(existing).__name__}.",
            )
        if existing.locked:
            raise GeometryConstructionError(
                ConstructionStatus.GEOMETRY_LOCKED,
                f"Geometry '{existing.geometry_id}' is locked and cannot be refined.",
            )

        coerced_unit = self._validate_unit(unit)
        cal = self._require_valid_calibration(calibration, coerced_unit)

        if coerced_unit == MeasurementUnit.PIXEL:
            cur_x, cur_y = existing.position.x, existing.position.y
        else:
            assert cal is not None
            cur_phys = cal.point_to_unit(existing.position, coerced_unit)
            cur_x, cur_y = cur_phys.x, cur_phys.y

        target_x = cur_x if x is None else x
        target_y = cur_y if y is None else y

        prov = dict(existing.snap_provenance or {})
        res = self.construct_point(
            Point2D(target_x, target_y),
            unit=coerced_unit,
            calibration=cal,
            input_mode=input_mode,
            label=existing.label,
            color=existing.color,
            visible=existing.visible,
            locked=existing.locked,
            snap_provenance=prov,
            appearance=existing.appearance,
            geometry_id=existing.geometry_id,
            created_at=existing.created_at,
        )
        assert isinstance(res.geometry, PointGeometry)
        # Preserve untouched axis bit-for-bit without unit round-trip drift
        final_x = existing.position.x if x is None else res.geometry.position.x
        final_y = existing.position.y if y is None else res.geometry.position.y
        res.geometry.position = Point2D(final_x, final_y)
        moved = not (
            math.isclose(res.geometry.position.x, existing.position.x, abs_tol=1e-12)
            and math.isclose(res.geometry.position.y, existing.position.y, abs_tol=1e-12)
        )
        if moved and prov:
            res.geometry.snap_provenance = {"refined_numerically": True}
        res.geometry.reference_dimension = existing.reference_dimension
        return res

    # ------------------------------------------------------------------
    # Line Construction & Refinement
    # ------------------------------------------------------------------

    def construct_line(
        self,
        start: Point2D,
        length: float,
        angle_deg: float,
        *,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.NUMERIC,
        angle_in_physical_space: bool = False,
        label: str = "",
        color: str = "#38BDF8",
        visible: bool = True,
        locked: bool = False,
        snap_provenance: dict[str, Any] | None = None,
        appearance: GeometryAppearance | None = None,
        geometry_id: str | None = None,
        created_at: datetime | None = None,
    ) -> ConstructionResult:
        """Construct a ``LineGeometry`` from fixed ``start``, exact ``length``, and ``angle_deg``."""
        p0 = self._validate_point(start, "start")
        target_length = self._validate_positive(length, "length")
        raw_angle_deg = self._validate_finite(angle_deg, "angle_deg")
        coerced_unit = self._validate_unit(unit)
        cal = self._require_valid_calibration(
            calibration,
            MeasurementUnit.MICROMETER if angle_in_physical_space else coerced_unit,
        )

        if coerced_unit == MeasurementUnit.PIXEL:
            length_px = target_length
            physical_angle_deg: float | None = None
            physical_metrics: dict[str, float] | None = None
            if angle_in_physical_space:
                assert cal is not None
                a00, a01, a10, a11 = self._extract_linear_2x2(cal)
                det = a00 * a11 - a01 * a10
                theta_phys_rad = math.radians(raw_angle_deg)
                ux_um = math.cos(theta_phys_rad)
                uy_um = math.sin(theta_phys_rad)
                vx_px = (a11 * ux_um - a01 * uy_um) / det
                vy_px = (-a10 * ux_um + a00 * uy_um) / det
                v_norm = math.hypot(vx_px, vy_px)
                if v_norm <= self.DEGENERATE_TOL:
                    raise GeometryConstructionError(
                        ConstructionStatus.INVALID_PARAMETER,
                        "Calibration transformation along requested physical angle is degenerate.",
                    )
                dx_px = length_px * (vx_px / v_norm)
                dy_px = length_px * (vy_px / v_norm)
                p1 = Point2D(p0.x + dx_px, p0.y + dy_px)
                image_angle_deg = self._normalize_angle_deg(math.degrees(math.atan2(dy_px, dx_px)))
                physical_angle_deg = self._normalize_angle_deg(raw_angle_deg)
                phys_vec = cal.point_to_physical_um(p1)
                phys_start = cal.point_to_physical_um(p0)
                physical_metrics = {
                    "length_um": math.hypot(phys_vec.x - phys_start.x, phys_vec.y - phys_start.y),
                }
            else:
                theta_img_rad = math.radians(raw_angle_deg)
                dx_px = length_px * math.cos(theta_img_rad)
                dy_px = length_px * math.sin(theta_img_rad)
                p1 = Point2D(p0.x + dx_px, p0.y + dy_px)
                image_angle_deg = self._normalize_angle_deg(raw_angle_deg)
                if cal is not None:
                    phys_vec = cal.point_to_physical_um(p1)
                    phys_start = cal.point_to_physical_um(p0)
                    d_x_um = phys_vec.x - phys_start.x
                    d_y_um = phys_vec.y - phys_start.y
                    physical_angle_deg = self._normalize_angle_deg(
                        math.degrees(math.atan2(d_y_um, d_x_um))
                    )
                    physical_metrics = {
                        "length_um": math.hypot(d_x_um, d_y_um),
                    }
        else:
            assert cal is not None
            a00, a01, a10, a11 = self._extract_linear_2x2(cal)
            length_um = target_length * unit_to_um_factor(coerced_unit)
            theta_rad = math.radians(raw_angle_deg)

            if angle_in_physical_space:
                dx_um = length_um * math.cos(theta_rad)
                dy_um = length_um * math.sin(theta_rad)
                det = a00 * a11 - a01 * a10
                dx_px = (a11 * dx_um - a01 * dy_um) / det
                dy_px = (-a10 * dx_um + a00 * dy_um) / det
                length_px = math.hypot(dx_px, dy_px)
                image_angle_deg = self._normalize_angle_deg(math.degrees(math.atan2(dy_px, dx_px)))
                physical_angle_deg = self._normalize_angle_deg(raw_angle_deg)
            else:
                ux = math.cos(theta_rad)
                uy = math.sin(theta_rad)
                px_um_x = a00 * ux + a01 * uy
                px_um_y = a10 * ux + a11 * uy
                um_per_px_along_dir = math.hypot(px_um_x, px_um_y)
                if um_per_px_along_dir <= self.DEGENERATE_TOL:
                    raise GeometryConstructionError(
                        ConstructionStatus.INVALID_PARAMETER,
                        "Calibration scale along requested line direction is degenerate.",
                    )
                length_px = length_um / um_per_px_along_dir
                dx_px = length_px * ux
                dy_px = length_px * uy
                image_angle_deg = self._normalize_angle_deg(raw_angle_deg)
                physical_angle_deg = self._normalize_angle_deg(
                    math.degrees(math.atan2(px_um_y, px_um_x))
                )

            p1 = Point2D(p0.x + dx_px, p0.y + dy_px)
            physical_metrics = {
                "length": target_length,
                "length_um": length_um,
            }

        now = datetime.now(timezone.utc)
        uses_cal = cal is not None and (coerced_unit != MeasurementUnit.PIXEL or angle_in_physical_space)
        spec = GeometryDefinitionSpec(
            input_mode=input_mode,
            unit=coerced_unit,
            parameters={"length": target_length, "angle_deg": float(raw_angle_deg)},
            calibration_id=cal.calibration_id if uses_cal else None,
            calibration_version=cal.version if uses_cal else None,
            created_at=created_at or now,
            updated_at=now,
        )
        kwargs: dict[str, Any] = {
            "start": p0,
            "end": p1,
            "label": label,
            "color": color,
            "visible": bool(visible),
            "locked": bool(locked),
            "snap_provenance": dict(snap_provenance or {}),
            "definition_spec": spec,
            "appearance": appearance if appearance is not None else GeometryAppearance(),
        }
        if geometry_id is not None:
            kwargs["geometry_id"] = geometry_id
        if created_at is not None:
            kwargs["created_at"] = created_at
        line = LineGeometry(**kwargs)

        return ConstructionResult(
            geometry=line,
            status=ConstructionStatus.VALID,
            pixel_metrics={"length_px": float(length_px), "angle_deg": float(image_angle_deg)},
            physical_metrics=physical_metrics,
            metadata={
                "image_angle_deg": float(image_angle_deg),
                "physical_angle_deg": physical_angle_deg,
                "angle_in_physical_space": bool(angle_in_physical_space),
                "is_anisotropic": bool(cal.is_anisotropic) if cal is not None else False,
                "calibration_id": cal.calibration_id if cal is not None else None,
                "calibration_version": cal.version if cal is not None else None,
            },
        )

    def construct_line_from_reference(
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
        input_mode: GeometryInputMode = GeometryInputMode.HYBRID,
        angle_in_physical_space: bool = False,
        label: str = "",
        color: str = "#38BDF8",
        visible: bool = True,
        locked: bool = False,
        snap_provenance: dict[str, Any] | None = None,
        appearance: GeometryAppearance | None = None,
        geometry_id: str | None = None,
        created_at: datetime | None = None,
    ) -> ConstructionResult:
        """Construct a ``LineGeometry`` using an immutable reference-line snapshot for orientation."""
        if not isinstance(reference, ReferenceLineSnapshot):
            raise GeometryConstructionError(
                ConstructionStatus.INVALID_PARAMETER,
                f"Expected ReferenceLineSnapshot, got {type(reference).__name__}.",
            )
        angle_res = compute_reference_line_angle(
            reference,
            relationship,
            direction=direction,
            angular_offset_deg=angular_offset_deg,
            angle_in_physical_space=angle_in_physical_space,
            calibration=calibration,
        )
        res = self.construct_line(
            start,
            length,
            angle_res.resulting_angle_deg,
            unit=unit,
            calibration=calibration,
            input_mode=input_mode,
            angle_in_physical_space=angle_in_physical_space,
            label=label,
            color=color,
            visible=visible,
            locked=locked,
            snap_provenance=snap_provenance,
            appearance=appearance,
            geometry_id=geometry_id,
            created_at=created_at,
        )
        assert isinstance(res.geometry, LineGeometry)
        if res.geometry.definition_spec is not None:
            cal_used = (
                calibration
                if (
                    calibration is not None
                    and calibration.is_valid
                    and (self._validate_unit(unit) != MeasurementUnit.PIXEL or angle_in_physical_space)
                )
                else None
            )
            res.geometry.definition_spec.metadata["angle_reference"] = {
                "reference_geometry_id": reference.geometry_id,
                "image_id": reference.image_id,
                "reference_start_px": {"x": float(reference.start.x), "y": float(reference.start.y)},
                "reference_end_px": {"x": float(reference.end.x), "y": float(reference.end.y)},
                "reference_orientation_deg": float(angle_res.reference_orientation_deg),
                "relationship": angle_res.relationship.value,
                "direction": int(angle_res.direction),
                "angular_offset_deg": float(angle_res.angular_offset_deg),
                "resulting_angle_deg": float(angle_res.resulting_angle_deg),
                "angle_space": "physical" if angle_in_physical_space else "image",
                "acquired_at": reference.acquired_at.astimezone(timezone.utc).isoformat(),
                "calibration_id": cal_used.calibration_id if cal_used is not None else None,
                "calibration_version": cal_used.version if cal_used is not None else None,
            }
        return res

    def refine_line(
        self,
        existing: LineGeometry,
        *,
        start_x: float | None = None,
        start_y: float | None = None,
        length: float | None = None,
        angle_deg: float | None = None,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.HYBRID,
        angle_in_physical_space: bool = False,
    ) -> ConstructionResult:
        """Refine an existing ``LineGeometry``, preserving untouched parameters exactly."""
        if not isinstance(existing, LineGeometry):
            raise GeometryConstructionError(
                ConstructionStatus.UNSUPPORTED_GEOMETRY_TYPE,
                f"Expected LineGeometry, got {type(existing).__name__}.",
            )
        if existing.locked:
            raise GeometryConstructionError(
                ConstructionStatus.GEOMETRY_LOCKED,
                f"Geometry '{existing.geometry_id}' is locked and cannot be refined.",
            )

        coerced_unit = self._validate_unit(unit)
        cal = self._require_valid_calibration(calibration, coerced_unit)

        sx = existing.start.x if start_x is None else self._validate_finite(start_x, "start_x")
        sy = existing.start.y if start_y is None else self._validate_finite(start_y, "start_y")
        new_start = Point2D(sx, sy)

        if length is None:
            if coerced_unit == MeasurementUnit.PIXEL:
                resolved_length = existing.start.distance_to(existing.end)
            else:
                assert cal is not None
                resolved_length = cal.distance_between_points(existing.start, existing.end, coerced_unit)
        else:
            resolved_length = length

        if angle_deg is None:
            if angle_in_physical_space and cal is not None:
                ps = cal.point_to_physical_um(existing.start)
                pe = cal.point_to_physical_um(existing.end)
                resolved_angle = math.degrees(math.atan2(pe.y - ps.y, pe.x - ps.x))
            else:
                resolved_angle = math.degrees(
                    math.atan2(existing.end.y - existing.start.y, existing.end.x - existing.start.x)
                )
        else:
            resolved_angle = angle_deg

        prov = dict(existing.snap_provenance or {})
        res = self.construct_line(
            new_start,
            resolved_length,
            resolved_angle,
            unit=coerced_unit,
            calibration=cal,
            input_mode=input_mode,
            angle_in_physical_space=angle_in_physical_space,
            label=existing.label,
            color=existing.color,
            visible=existing.visible,
            locked=existing.locked,
            snap_provenance=prov,
            appearance=existing.appearance,
            geometry_id=existing.geometry_id,
            created_at=existing.created_at,
        )
        assert isinstance(res.geometry, LineGeometry)
        # If neither length nor angle was modified, translate end exactly by anchor delta (zero trig drift)
        if length is None and angle_deg is None:
            dx = new_start.x - existing.start.x
            dy = new_start.y - existing.start.y
            res.geometry.end = Point2D(existing.end.x + dx, existing.end.y + dy)
        start_moved = not (
            math.isclose(res.geometry.start.x, existing.start.x, abs_tol=1e-12)
            and math.isclose(res.geometry.start.y, existing.start.y, abs_tol=1e-12)
        )
        end_moved = not (
            math.isclose(res.geometry.end.x, existing.end.x, abs_tol=1e-12)
            and math.isclose(res.geometry.end.y, existing.end.y, abs_tol=1e-12)
        )
        if (start_moved or end_moved) and ("start" in prov or "end" in prov):
            updated_prov = dict(prov)
            if start_moved and "start" in updated_prov:
                updated_prov["start"] = {"refined_numerically": True}
            if end_moved:
                updated_prov["end"] = {"refined_numerically": True, "anchor": "start"}
            res.geometry.snap_provenance = updated_prov
        res.geometry.reference_dimension = existing.reference_dimension
        return res

    # ------------------------------------------------------------------
    # Circle Construction & Refinement
    # ------------------------------------------------------------------

    def construct_circle(
        self,
        center: Point2D,
        *,
        radius: float | None = None,
        diameter: float | None = None,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.NUMERIC,
        label: str = "",
        color: str = "#38BDF8",
        visible: bool = True,
        locked: bool = False,
        snap_provenance: dict[str, Any] | None = None,
        appearance: GeometryAppearance | None = None,
        geometry_id: str | None = None,
        created_at: datetime | None = None,
    ) -> ConstructionResult:
        """Construct a ``CircleGeometry`` from fixed ``center`` and ``radius`` or ``diameter``."""
        c0 = self._validate_point(center, "center")
        if radius is None and diameter is None:
            raise GeometryConstructionError(
                ConstructionStatus.INVALID_PARAMETER,
                "Circle construction requires either 'radius' or 'diameter'.",
            )

        r_val = self._validate_positive(radius, "radius") if radius is not None else None
        d_val = self._validate_positive(diameter, "diameter") if diameter is not None else None

        if r_val is not None and d_val is not None:
            if not math.isclose(
                d_val,
                2.0 * r_val,
                rel_tol=self.DIAMETER_REL_TOL,
                abs_tol=self.DIAMETER_ABS_TOL,
            ):
                raise GeometryConstructionError(
                    ConstructionStatus.INVALID_PARAMETER,
                    f"Circle diameter ({d_val}) must equal 2 * radius ({2.0 * r_val}).",
                )
            resolved_radius_in_unit = r_val
            spec_params = {"radius": r_val, "diameter": d_val}
        elif r_val is not None:
            resolved_radius_in_unit = r_val
            spec_params = {"radius": r_val}
        else:
            assert d_val is not None
            resolved_radius_in_unit = d_val * 0.5
            spec_params = {"diameter": d_val}

        coerced_unit = self._validate_unit(unit)
        cal = self._require_valid_calibration(calibration, coerced_unit)

        if coerced_unit == MeasurementUnit.PIXEL:
            radius_px = resolved_radius_in_unit
            physical_metrics: dict[str, float] | None = None
            if cal is not None and not self._is_anisotropic_or_sheared(cal):
                radius_um = radius_px * cal.isotropic_scale_um_per_pixel
                physical_metrics = {"radius_um": radius_um, "diameter_um": 2.0 * radius_um}
        else:
            assert cal is not None
            if self._is_anisotropic_or_sheared(cal):
                raise GeometryConstructionError(
                    ConstructionStatus.ANISOTROPIC_CALIBRATION_UNSUPPORTED,
                    "Physical-unit circle construction is rejected under anisotropic calibration; "
                    "a physical circle does not map to a circular image-space primitive.",
                )
            radius_um = resolved_radius_in_unit * unit_to_um_factor(coerced_unit)
            a00, _, a10, _ = self._extract_linear_2x2(cal)
            scale_um_per_px = math.hypot(a00, a10)
            radius_px = radius_um / scale_um_per_px
            physical_metrics = {
                "radius": resolved_radius_in_unit,
                "diameter": 2.0 * resolved_radius_in_unit,
                "radius_um": radius_um,
            }

        now = datetime.now(timezone.utc)
        spec = GeometryDefinitionSpec(
            input_mode=input_mode,
            unit=coerced_unit,
            parameters=spec_params,
            calibration_id=cal.calibration_id if (cal is not None and coerced_unit != MeasurementUnit.PIXEL) else None,
            calibration_version=cal.version if (cal is not None and coerced_unit != MeasurementUnit.PIXEL) else None,
            created_at=created_at or now,
            updated_at=now,
        )
        kwargs: dict[str, Any] = {
            "center": c0,
            "radius": radius_px,
            "label": label,
            "color": color,
            "visible": bool(visible),
            "locked": bool(locked),
            "snap_provenance": dict(snap_provenance or {}),
            "definition_spec": spec,
            "appearance": appearance if appearance is not None else GeometryAppearance(),
        }
        if geometry_id is not None:
            kwargs["geometry_id"] = geometry_id
        if created_at is not None:
            kwargs["created_at"] = created_at
        circle = CircleGeometry(**kwargs)

        return ConstructionResult(
            geometry=circle,
            status=ConstructionStatus.VALID,
            pixel_metrics={"radius_px": float(radius_px), "diameter_px": float(2.0 * radius_px)},
            physical_metrics=physical_metrics,
            metadata={
                "is_anisotropic": bool(cal.is_anisotropic) if cal is not None else False,
                "calibration_id": cal.calibration_id if cal is not None else None,
                "calibration_version": cal.version if cal is not None else None,
            },
        )

    def refine_circle(
        self,
        existing: CircleGeometry,
        *,
        center_x: float | None = None,
        center_y: float | None = None,
        radius: float | None = None,
        diameter: float | None = None,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.HYBRID,
    ) -> ConstructionResult:
        """Refine an existing ``CircleGeometry``, preserving untouched parameters exactly."""
        if not isinstance(existing, CircleGeometry):
            raise GeometryConstructionError(
                ConstructionStatus.UNSUPPORTED_GEOMETRY_TYPE,
                f"Expected CircleGeometry, got {type(existing).__name__}.",
            )
        if existing.locked:
            raise GeometryConstructionError(
                ConstructionStatus.GEOMETRY_LOCKED,
                f"Geometry '{existing.geometry_id}' is locked and cannot be refined.",
            )

        coerced_unit = self._validate_unit(unit)
        cal = self._require_valid_calibration(calibration, coerced_unit)

        cx = existing.center.x if center_x is None else self._validate_finite(center_x, "center_x")
        cy = existing.center.y if center_y is None else self._validate_finite(center_y, "center_y")
        new_center = Point2D(cx, cy)

        size_untouched = radius is None and diameter is None
        if size_untouched:
            if coerced_unit == MeasurementUnit.PIXEL:
                radius = existing.radius
            else:
                assert cal is not None
                if self._is_anisotropic_or_sheared(cal):
                    raise GeometryConstructionError(
                        ConstructionStatus.ANISOTROPIC_CALIBRATION_UNSUPPORTED,
                        "Physical-unit circle refinement is rejected under anisotropic calibration.",
                    )
                radius = cal.distance_between_points(
                    existing.center,
                    Point2D(existing.center.x + existing.radius, existing.center.y),
                    coerced_unit,
                )

        prov = dict(existing.snap_provenance or {})
        res = self.construct_circle(
            new_center,
            radius=radius,
            diameter=diameter,
            unit=coerced_unit,
            calibration=cal,
            input_mode=input_mode,
            label=existing.label,
            color=existing.color,
            visible=existing.visible,
            locked=existing.locked,
            snap_provenance=prov,
            appearance=existing.appearance,
            geometry_id=existing.geometry_id,
            created_at=existing.created_at,
        )
        assert isinstance(res.geometry, CircleGeometry)
        if size_untouched:
            res.geometry.radius = existing.radius
        center_moved = not (
            math.isclose(res.geometry.center.x, existing.center.x, abs_tol=1e-12)
            and math.isclose(res.geometry.center.y, existing.center.y, abs_tol=1e-12)
        )
        radius_changed = not math.isclose(res.geometry.radius, existing.radius, abs_tol=1e-12)
        if (center_moved or radius_changed) and prov:
            updated_prov = dict(prov)
            if center_moved:
                if "center" in updated_prov:
                    updated_prov["center"] = {"refined_numerically": True}
                elif updated_prov.get("target") == "center":
                    updated_prov = {"refined_numerically": True}
            if radius_changed:
                if "edge" in updated_prov:
                    updated_prov["edge"] = {"refined_numerically": True, "anchor": "center"}
                if "radius_point" in updated_prov:
                    updated_prov["radius_point"] = {"refined_numerically": True, "anchor": "center"}
                if updated_prov.get("target") in ("edge", "radius_point"):
                    updated_prov = {"refined_numerically": True, "anchor": "center"}
            res.geometry.snap_provenance = updated_prov
        res.geometry.reference_dimension = existing.reference_dimension
        return res

    # ------------------------------------------------------------------
    # Rectangle Construction & Refinement (Axis-Aligned Only)
    # ------------------------------------------------------------------

    def construct_rectangle(
        self,
        origin: Point2D,
        width: float,
        height: float,
        *,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.NUMERIC,
        label: str = "",
        color: str = "#38BDF8",
        visible: bool = True,
        locked: bool = False,
        snap_provenance: dict[str, Any] | None = None,
        appearance: GeometryAppearance | None = None,
        geometry_id: str | None = None,
        created_at: datetime | None = None,
    ) -> ConstructionResult:
        """Construct an axis-aligned ``RectangleGeometry`` from ``origin``, ``width``, and ``height``."""
        o0 = self._validate_point(origin, "origin")
        w_val = self._validate_positive(width, "width")
        h_val = self._validate_positive(height, "height")
        coerced_unit = self._validate_unit(unit)
        cal = self._require_valid_calibration(calibration, coerced_unit)

        if coerced_unit == MeasurementUnit.PIXEL:
            width_px = w_val
            height_px = h_val
            physical_metrics: dict[str, float] | None = None
            if cal is not None:
                a00, a01, a10, a11 = self._extract_linear_2x2(cal)
                if math.isclose(a01, 0.0, abs_tol=1e-12) and math.isclose(a10, 0.0, abs_tol=1e-12):
                    physical_metrics = {
                        "width_um": width_px * abs(a00),
                        "height_um": height_px * abs(a11),
                    }
        else:
            assert cal is not None
            a00, a01, a10, a11 = self._extract_linear_2x2(cal)
            if not (math.isclose(a01, 0.0, abs_tol=1e-12) and math.isclose(a10, 0.0, abs_tol=1e-12)):
                raise GeometryConstructionError(
                    ConstructionStatus.ANISOTROPIC_CALIBRATION_UNSUPPORTED,
                    "Axis-aligned physical rectangle construction requires a non-sheared calibration.",
                )
            w_um = w_val * unit_to_um_factor(coerced_unit)
            h_um = h_val * unit_to_um_factor(coerced_unit)
            width_px = w_um / abs(a00)
            height_px = h_um / abs(a11)
            physical_metrics = {
                "width": w_val,
                "height": h_val,
                "width_um": w_um,
                "height_um": h_um,
            }

        now = datetime.now(timezone.utc)
        spec = GeometryDefinitionSpec(
            input_mode=input_mode,
            unit=coerced_unit,
            parameters={"width": w_val, "height": h_val, "rotation_deg": 0.0},
            calibration_id=cal.calibration_id if (cal is not None and coerced_unit != MeasurementUnit.PIXEL) else None,
            calibration_version=cal.version if (cal is not None and coerced_unit != MeasurementUnit.PIXEL) else None,
            created_at=created_at or now,
            updated_at=now,
        )
        kwargs: dict[str, Any] = {
            "origin": o0,
            "width": width_px,
            "height": height_px,
            "label": label,
            "color": color,
            "visible": bool(visible),
            "locked": bool(locked),
            "snap_provenance": dict(snap_provenance or {}),
            "definition_spec": spec,
            "appearance": appearance if appearance is not None else GeometryAppearance(),
        }
        if geometry_id is not None:
            kwargs["geometry_id"] = geometry_id
        if created_at is not None:
            kwargs["created_at"] = created_at
        rect = RectangleGeometry(**kwargs)

        return ConstructionResult(
            geometry=rect,
            status=ConstructionStatus.VALID,
            pixel_metrics={"width_px": float(width_px), "height_px": float(height_px)},
            physical_metrics=physical_metrics,
            metadata={
                "rotation_deg": 0.0,
                "is_anisotropic": bool(cal.is_anisotropic) if cal is not None else False,
                "calibration_id": cal.calibration_id if cal is not None else None,
                "calibration_version": cal.version if cal is not None else None,
            },
        )

    def refine_rectangle(
        self,
        existing: RectangleGeometry,
        *,
        origin_x: float | None = None,
        origin_y: float | None = None,
        width: float | None = None,
        height: float | None = None,
        unit: MeasurementUnit | str = MeasurementUnit.PIXEL,
        calibration: CalibrationSnapshot | None = None,
        input_mode: GeometryInputMode = GeometryInputMode.HYBRID,
    ) -> ConstructionResult:
        """Refine an existing ``RectangleGeometry``, preserving untouched parameters exactly."""
        if not isinstance(existing, RectangleGeometry):
            raise GeometryConstructionError(
                ConstructionStatus.UNSUPPORTED_GEOMETRY_TYPE,
                f"Expected RectangleGeometry, got {type(existing).__name__}.",
            )
        if existing.locked:
            raise GeometryConstructionError(
                ConstructionStatus.GEOMETRY_LOCKED,
                f"Geometry '{existing.geometry_id}' is locked and cannot be refined.",
            )

        coerced_unit = self._validate_unit(unit)
        cal = self._require_valid_calibration(calibration, coerced_unit)

        ox = existing.origin.x if origin_x is None else self._validate_finite(origin_x, "origin_x")
        oy = existing.origin.y if origin_y is None else self._validate_finite(origin_y, "origin_y")
        new_origin = Point2D(ox, oy)

        if width is None:
            if coerced_unit == MeasurementUnit.PIXEL:
                resolved_width = existing.width
            else:
                assert cal is not None
                resolved_width = cal.distance_between_points(
                    existing.origin,
                    Point2D(existing.origin.x + existing.width, existing.origin.y),
                    coerced_unit,
                )
        else:
            resolved_width = width

        if height is None:
            if coerced_unit == MeasurementUnit.PIXEL:
                resolved_height = existing.height
            else:
                assert cal is not None
                resolved_height = cal.distance_between_points(
                    existing.origin,
                    Point2D(existing.origin.x, existing.origin.y + existing.height),
                    coerced_unit,
                )
        else:
            resolved_height = height

        prov = dict(existing.snap_provenance or {})
        res = self.construct_rectangle(
            new_origin,
            resolved_width,
            resolved_height,
            unit=coerced_unit,
            calibration=cal,
            input_mode=input_mode,
            label=existing.label,
            color=existing.color,
            visible=existing.visible,
            locked=existing.locked,
            snap_provenance=prov,
            appearance=existing.appearance,
            geometry_id=existing.geometry_id,
            created_at=existing.created_at,
        )
        assert isinstance(res.geometry, RectangleGeometry)
        # Preserve untouched dimensions bit-for-bit without unit round-trip drift
        if width is None:
            res.geometry.width = existing.width
        if height is None:
            res.geometry.height = existing.height
        origin_moved = not (
            math.isclose(res.geometry.origin.x, existing.origin.x, abs_tol=1e-12)
            and math.isclose(res.geometry.origin.y, existing.origin.y, abs_tol=1e-12)
        )
        size_changed = not (
            math.isclose(res.geometry.width, existing.width, abs_tol=1e-12)
            and math.isclose(res.geometry.height, existing.height, abs_tol=1e-12)
        )
        if (origin_moved or size_changed) and prov:
            updated_prov = dict(prov)
            if origin_moved:
                if "origin" in updated_prov:
                    updated_prov["origin"] = {"refined_numerically": True}
                else:
                    updated_prov = {"refined_numerically": True}
            if size_changed:
                for key in ("opposite_corner", "end", "width", "height"):
                    if key in updated_prov:
                        updated_prov[key] = {"refined_numerically": True, "anchor": "origin"}
            res.geometry.snap_provenance = updated_prov
        res.geometry.reference_dimension = existing.reference_dimension
        return res
