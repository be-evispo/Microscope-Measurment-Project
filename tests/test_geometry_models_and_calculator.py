"""Unit and architecture tests for Geometry Overlay models and GeometryCalculator."""

from __future__ import annotations

import ast
import math
from pathlib import Path

import pytest

from app.constants import MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.geometry_overlay import (
    CircleGeometry,
    DimensionStatus,
    GeometryCalculator,
    GeometryDimensionType,
    GeometryType,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.measurement.coordinate_transform import Point2D


def test_geometry_primitives_and_validation() -> None:
    pt = PointGeometry(geometry_id="P1", position=Point2D(10.25, 20.75), label="Pt")
    assert pt.geometry_type == GeometryType.POINT
    assert pt.position == Point2D(10.25, 20.75)

    line = LineGeometry(geometry_id="L1", start=Point2D(0.0, 0.0), end=Point2D(3.0, 4.0))
    assert line.geometry_type == GeometryType.LINE

    circle = CircleGeometry(geometry_id="C1", center=Point2D(50.0, 60.0), radius=12.5)
    assert circle.geometry_type == GeometryType.CIRCLE
    assert circle.radius == 12.5

    rect = RectangleGeometry(geometry_id="R1", origin=Point2D(5.0, 10.0), width=30.0, height=40.0)
    assert rect.geometry_type == GeometryType.RECTANGLE
    assert rect.bottom_right == Point2D(35.0, 50.0)
    assert rect.center == Point2D(20.0, 30.0)

    with pytest.raises(ValueError):
        PointGeometry(position=Point2D(float("nan"), 0.0))
    with pytest.raises(ValueError):
        LineGeometry(start=Point2D(0.0, 0.0), end=Point2D(float("inf"), 1.0))
    with pytest.raises(ValueError):
        CircleGeometry(center=Point2D(0.0, 0.0), radius=-1.0)
    with pytest.raises(ValueError):
        RectangleGeometry(origin=Point2D(0.0, 0.0), width=-5.0, height=10.0)
    with pytest.raises(ValueError):
        RectangleGeometry(origin=Point2D(0.0, 0.0), width=5.0, height=-1.0)


def test_point_to_point_and_line_length_precision() -> None:
    calc = GeometryCalculator()
    p1 = PointGeometry(geometry_id="P1", position=Point2D(1.123456, 2.654321))
    p2 = PointGeometry(geometry_id="P2", position=Point2D(4.123456, 6.654321))
    dim = calc.point_to_point_distance(p1, p2)
    assert dim.status == DimensionStatus.VALID
    assert dim.pixel_value == pytest.approx(5.0, abs=1e-12)
    assert dim.physical_value is None
    assert dim.unit == "px"
    assert dim.source_geometry_ids == ("P1", "P2")

    # Coincident points
    dim_zero = calc.point_to_point_distance(p1, PointGeometry(geometry_id="P3", position=p1.position))
    assert dim_zero.pixel_value == 0.0
    assert dim_zero.metadata["coincident"] is True

    # Line length
    line = LineGeometry(geometry_id="L1", start=Point2D(0.0, 0.0), end=Point2D(1.0, 1.0))
    l_dim = calc.line_length(line)
    assert l_dim.pixel_value == pytest.approx(math.sqrt(2.0), rel=1e-12)
    assert l_dim.status == DimensionStatus.VALID


def test_line_orientation_and_acute_angle() -> None:
    calc = GeometryCalculator()

    # Horizontal (+X) -> 0 deg
    l_horiz = LineGeometry(geometry_id="LH", start=Point2D(0.0, 0.0), end=Point2D(10.0, 0.0))
    assert calc.line_orientation(l_horiz).pixel_value == pytest.approx(0.0)

    # Reverse horizontal (-X) -> still 0 deg under [0, 180)
    l_rev = LineGeometry(geometry_id="LR", start=Point2D(10.0, 0.0), end=Point2D(0.0, 0.0))
    assert calc.line_orientation(l_rev).pixel_value == pytest.approx(0.0)

    # Image +Y downward -> 90 deg
    l_vert = LineGeometry(geometry_id="LV", start=Point2D(0.0, 0.0), end=Point2D(0.0, 10.0))
    assert calc.line_orientation(l_vert).pixel_value == pytest.approx(90.0)

    # Image (-1, +1) -> 135 deg
    l_diag = LineGeometry(geometry_id="LD", start=Point2D(0.0, 0.0), end=Point2D(-5.0, 5.0))
    assert calc.line_orientation(l_diag).pixel_value == pytest.approx(135.0)

    # Acute angle between 0 deg and 135 deg lines must be 45 deg
    ang = calc.line_to_line_angle(l_horiz, l_diag)
    assert ang.status == DimensionStatus.VALID
    assert ang.pixel_value == pytest.approx(45.0)
    assert 0.0 <= ang.pixel_value <= 90.0

    # Perpendicular lines -> 90 deg
    ang90 = calc.line_to_line_angle(l_horiz, l_vert)
    assert ang90.pixel_value == pytest.approx(90.0)


def test_circle_dimensions_clearance_tangency_and_overlap() -> None:
    calc = GeometryCalculator()
    c1 = CircleGeometry(geometry_id="C1", center=Point2D(0.0, 0.0), radius=10.0)
    c2_sep = CircleGeometry(geometry_id="C2", center=Point2D(30.0, 0.0), radius=5.0)
    c2_tan = CircleGeometry(geometry_id="C3", center=Point2D(15.0, 0.0), radius=5.0)
    c2_ovl = CircleGeometry(geometry_id="C4", center=Point2D(12.0, 0.0), radius=5.0)

    assert calc.circle_radius(c1).pixel_value == 10.0
    assert calc.circle_diameter(c1).pixel_value == 20.0

    # Separate: center dist = 30, clearance = 30 - 10 - 5 = 15
    cd_sep = calc.circle_center_distance(c1, c2_sep)
    cl_sep = calc.circle_edge_clearance(c1, c2_sep)
    assert cd_sep.pixel_value == pytest.approx(30.0)
    assert cl_sep.pixel_value == pytest.approx(15.0)
    assert cl_sep.metadata["relationship"] == "separate"
    assert cd_sep.pixel_value != cl_sep.pixel_value

    # Externally tangent: center dist = 15, clearance = 0
    cl_tan = calc.circle_edge_clearance(c1, c2_tan)
    assert cl_tan.pixel_value == pytest.approx(0.0)
    assert cl_tan.metadata["relationship"] == "externally_tangent"

    # Overlapping: center dist = 12, clearance = 12 - 10 - 5 = -3
    cl_ovl = calc.circle_edge_clearance(c1, c2_ovl)
    assert cl_ovl.pixel_value == pytest.approx(-3.0)
    assert cl_ovl.metadata["relationship"] == "overlapping"


def test_point_to_line_and_parallel_lines() -> None:
    calc = GeometryCalculator()
    l1 = LineGeometry(geometry_id="L1", start=Point2D(0.0, 10.0), end=Point2D(20.0, 10.0))
    l2_par = LineGeometry(geometry_id="L2", start=Point2D(5.0, 25.0), end=Point2D(30.0, 25.0))
    l3_skew = LineGeometry(geometry_id="L3", start=Point2D(0.0, 0.0), end=Point2D(10.0, 5.0))
    pt = PointGeometry(geometry_id="P1", position=Point2D(100.0, 22.5))

    p2l = calc.point_to_line_distance(pt, l1)
    assert p2l.status == DimensionStatus.VALID
    assert p2l.pixel_value == pytest.approx(12.5)

    par = calc.parallel_line_separation(l1, l2_par)
    assert par.status == DimensionStatus.VALID
    assert par.pixel_value == pytest.approx(15.0)

    non_par = calc.parallel_line_separation(l1, l3_skew)
    assert non_par.status == DimensionStatus.NON_PARALLEL
    assert non_par.pixel_value is None
    assert non_par.physical_value is None


def test_rectangle_dimensions() -> None:
    calc = GeometryCalculator()
    rect = RectangleGeometry(geometry_id="R1", origin=Point2D(10.0, 20.0), width=12.5, height=8.0)

    assert calc.rectangle_width(rect).pixel_value == pytest.approx(12.5)
    assert calc.rectangle_height(rect).pixel_value == pytest.approx(8.0)
    assert calc.rectangle_area(rect).pixel_value == pytest.approx(100.0)
    assert calc.rectangle_perimeter(rect).pixel_value == pytest.approx(41.0)


def test_degenerate_geometry_handling() -> None:
    calc = GeometryCalculator()
    zero_line = LineGeometry(geometry_id="LZ", start=Point2D(5.0, 5.0), end=Point2D(5.0, 5.0))
    normal_line = LineGeometry(geometry_id="LN", start=Point2D(0.0, 0.0), end=Point2D(10.0, 0.0))
    pt = PointGeometry(geometry_id="P1", position=Point2D(8.0, 9.0))
    zero_circle = CircleGeometry(geometry_id="CZ", center=Point2D(0.0, 0.0), radius=0.0)
    zero_rect = RectangleGeometry(geometry_id="RZ", origin=Point2D(0.0, 0.0), width=0.0, height=10.0)

    assert calc.line_length(zero_line).status == DimensionStatus.DEGENERATE
    assert calc.line_length(zero_line).pixel_value == 0.0
    assert calc.line_orientation(zero_line).status == DimensionStatus.DEGENERATE
    assert calc.line_orientation(zero_line).pixel_value is None
    assert calc.line_to_line_angle(zero_line, normal_line).status == DimensionStatus.DEGENERATE
    assert calc.point_to_line_distance(pt, zero_line).status == DimensionStatus.DEGENERATE
    assert calc.parallel_line_separation(zero_line, normal_line).status == DimensionStatus.DEGENERATE
    assert calc.circle_radius(zero_circle).status == DimensionStatus.DEGENERATE
    assert calc.circle_diameter(zero_circle).status == DimensionStatus.DEGENERATE
    assert calc.rectangle_width(zero_rect).status == DimensionStatus.DEGENERATE
    assert calc.rectangle_area(zero_rect).status == DimensionStatus.DEGENERATE


def test_calibration_isotropic_anisotropic_and_invalid() -> None:
    calc = GeometryCalculator()

    iso_cal = CalibrationSnapshot(
        calibration_id="CSNAP-ISO",
        scale_x_um_per_pixel=2.0,
        scale_y_um_per_pixel=2.0,
        calibration_status=CalibrationStatus.VALID.value,
    )
    aniso_cal = CalibrationSnapshot(
        calibration_id="CSNAP-ANISO",
        scale_x_um_per_pixel=2.0,
        scale_y_um_per_pixel=4.0,
        calibration_status=CalibrationStatus.VALID.value,
    )
    invalid_cal = CalibrationSnapshot(
        calibration_id="CSNAP-INV",
        scale_x_um_per_pixel=2.0,
        scale_y_um_per_pixel=2.0,
        calibration_status=CalibrationStatus.INVALID.value,
    )

    line = LineGeometry(geometry_id="L1", start=Point2D(0.0, 0.0), end=Point2D(3.0, 4.0))
    # Isotropic: 5 px * 2 um/px = 10 um
    dim_iso = calc.line_length(line, iso_cal, MeasurementUnit.MICROMETER)
    assert dim_iso.physical_value == pytest.approx(10.0)
    assert dim_iso.unit == "µm"
    assert dim_iso.calibration_reference == "CSNAP-ISO"

    # Anisotropic: dx=3*2=6 um, dy=4*4=16 um -> hypot(6, 16) = sqrt(292)
    dim_aniso = calc.line_length(line, aniso_cal, MeasurementUnit.MICROMETER)
    assert dim_aniso.physical_value == pytest.approx(math.hypot(6.0, 16.0))

    # Circle under anisotropic calibration must not report ambiguous physical diameter/radius
    circle = CircleGeometry(geometry_id="C1", center=Point2D(0.0, 0.0), radius=10.0)
    c_iso = calc.circle_diameter(circle, iso_cal, MeasurementUnit.MICROMETER)
    assert c_iso.status == DimensionStatus.VALID
    assert c_iso.physical_value == pytest.approx(40.0)

    c_aniso = calc.circle_diameter(circle, aniso_cal, MeasurementUnit.MICROMETER)
    assert c_aniso.status == DimensionStatus.ANISOTROPIC_AMBIGUOUS
    assert c_aniso.pixel_value == pytest.approx(20.0)
    assert c_aniso.physical_value is None

    # Invalid calibration must never report physical value
    dim_inv = calc.line_length(line, invalid_cal, MeasurementUnit.MICROMETER)
    assert dim_inv.pixel_value == pytest.approx(5.0)
    assert dim_inv.physical_value is None
    assert dim_inv.unit == "px"
    assert dim_inv.calibration_reference is None


def test_geometry_domain_has_no_qt_db_or_ui_imports() -> None:
    domain_dir = Path("core/geometry_overlay")
    forbidden_prefixes = ("PySide6", "PyQt", "database", "ui")
    for py_file in domain_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden_prefixes), f"Forbidden import {alias.name} in {py_file}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden_prefixes), f"Forbidden import {node.module} in {py_file}"
