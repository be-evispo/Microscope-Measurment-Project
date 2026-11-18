"""Reusable deterministic validation fixtures for Geometry Dimension Annotations (Phase 5C.4.6)."""

from __future__ import annotations

from dataclasses import dataclass

from core.geometry_overlay import (
    CircleGeometry,
    GeometryDimensionAnnotation,
    GeometryDimensionDefinition,
    GeometryDimensionType,
    GeometryManager,
    GeometryObject,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.measurement.coordinate_transform import Point2D


@dataclass(frozen=True)
class AnnotationValidationScenario:
    """Deterministic bundle of geometries, dimension definitions, and annotations."""

    name: str
    geometries: tuple[GeometryObject, ...]
    definitions: tuple[GeometryDimensionDefinition, ...]
    annotations: tuple[GeometryDimensionAnnotation, ...]


def build_points_scenario() -> AnnotationValidationScenario:
    """B.1: Separated, coincident, and crowded points."""
    p_sep1 = PointGeometry(geometry_id="P_SEP1", position=Point2D(50.0, 60.0), label="P_sep1")
    p_sep2 = PointGeometry(geometry_id="P_SEP2", position=Point2D(250.0, 60.0), label="P_sep2")
    p_coin1 = PointGeometry(geometry_id="P_COIN1", position=Point2D(120.0, 140.0), label="P_coin1")
    p_coin2 = PointGeometry(geometry_id="P_COIN2", position=Point2D(120.0, 140.0), label="P_coin2")
    p_crowd1 = PointGeometry(geometry_id="P_CR1", position=Point2D(300.0, 200.0), label="P_cr1")
    p_crowd2 = PointGeometry(geometry_id="P_CR2", position=Point2D(304.0, 202.0), label="P_cr2")
    p_crowd3 = PointGeometry(geometry_id="P_CR3", position=Point2D(308.0, 199.0), label="P_cr3")

    d_sep = GeometryDimensionDefinition(
        definition_id="DEF_P_SEP",
        dimension_type=GeometryDimensionType.POINT_TO_POINT_DISTANCE,
        source_geometry_ids=("P_SEP1", "P_SEP2"),
        label="SepPts",
    )
    d_coin = GeometryDimensionDefinition(
        definition_id="DEF_P_COIN",
        dimension_type=GeometryDimensionType.POINT_TO_POINT_DISTANCE,
        source_geometry_ids=("P_COIN1", "P_COIN2"),
        label="CoinPts",
    )
    d_crowd = GeometryDimensionDefinition(
        definition_id="DEF_P_CROWD",
        dimension_type=GeometryDimensionType.POINT_TO_POINT_DISTANCE,
        source_geometry_ids=("P_CR1", "P_CR2"),
        label="CrowdPts",
    )
    return AnnotationValidationScenario(
        name="points",
        geometries=(p_sep1, p_sep2, p_coin1, p_coin2, p_crowd1, p_crowd2, p_crowd3),
        definitions=(d_sep, d_coin, d_crowd),
        annotations=(
            GeometryDimensionAnnotation(definition_id="DEF_P_SEP", annotation_id="ANN_P_SEP"),
            GeometryDimensionAnnotation(definition_id="DEF_P_COIN", annotation_id="ANN_P_COIN"),
            GeometryDimensionAnnotation(definition_id="DEF_P_CROWD", annotation_id="ANN_P_CROWD"),
        ),
    )


def build_lines_scenario() -> AnnotationValidationScenario:
    """B.2: Horizontal, vertical, diagonal, short, zero-length, parallel, nearly parallel, intersecting, acute, obtuse."""
    l_horiz = LineGeometry(geometry_id="L_HORIZ", start=Point2D(20.0, 40.0), end=Point2D(220.0, 40.0), label="Horiz")
    l_horiz2 = LineGeometry(geometry_id="L_HORIZ2", start=Point2D(20.0, 90.0), end=Point2D(220.0, 90.0), label="Horiz2")
    l_vert = LineGeometry(geometry_id="L_VERT", start=Point2D(260.0, 20.0), end=Point2D(260.0, 180.0), label="Vert")
    l_diag = LineGeometry(geometry_id="L_DIAG", start=Point2D(300.0, 30.0), end=Point2D(420.0, 150.0), label="Diag")
    l_short = LineGeometry(geometry_id="L_SHORT", start=Point2D(40.0, 130.0), end=Point2D(44.0, 133.0), label="Short")
    l_zero = LineGeometry(geometry_id="L_ZERO", start=Point2D(80.0, 130.0), end=Point2D(80.0, 130.0), label="Zero")
    l_near_par = LineGeometry(geometry_id="L_NPAR", start=Point2D(20.0, 91.0), end=Point2D(220.0, 92.5), label="NearPar")
    l_acute = LineGeometry(geometry_id="L_ACUTE", start=Point2D(300.0, 30.0), end=Point2D(440.0, 80.0), label="Acute")
    l_obtuse = LineGeometry(geometry_id="L_OBTUSE", start=Point2D(300.0, 30.0), end=Point2D(200.0, 80.0), label="Obtuse")
    p_off = PointGeometry(geometry_id="P_OFF_LINE", position=Point2D(120.0, 140.0), label="P_off")

    defs = (
        GeometryDimensionDefinition(definition_id="DEF_L_LEN", dimension_type=GeometryDimensionType.LINE_LENGTH, source_geometry_ids=("L_HORIZ",), label="Len"),
        GeometryDimensionDefinition(definition_id="DEF_L_ORI", dimension_type=GeometryDimensionType.LINE_ORIENTATION, source_geometry_ids=("L_DIAG",), label="Ori"),
        GeometryDimensionDefinition(definition_id="DEF_L_SHORT", dimension_type=GeometryDimensionType.LINE_LENGTH, source_geometry_ids=("L_SHORT",), label="ShortLen"),
        GeometryDimensionDefinition(definition_id="DEF_L_ZERO", dimension_type=GeometryDimensionType.LINE_LENGTH, source_geometry_ids=("L_ZERO",), label="ZeroLen"),
        GeometryDimensionDefinition(definition_id="DEF_L_PAR", dimension_type=GeometryDimensionType.PARALLEL_LINE_SEPARATION, source_geometry_ids=("L_HORIZ", "L_HORIZ2"), label="ParSep"),
        GeometryDimensionDefinition(definition_id="DEF_L_NONPAR", dimension_type=GeometryDimensionType.PARALLEL_LINE_SEPARATION, source_geometry_ids=("L_HORIZ", "L_NPAR"), label="NonPar"),
        GeometryDimensionDefinition(definition_id="DEF_L_ACUTE", dimension_type=GeometryDimensionType.LINE_TO_LINE_ANGLE, source_geometry_ids=("L_DIAG", "L_ACUTE"), label="AcuteAng"),
        GeometryDimensionDefinition(definition_id="DEF_L_OBTUSE", dimension_type=GeometryDimensionType.LINE_TO_LINE_ANGLE, source_geometry_ids=("L_DIAG", "L_OBTUSE"), label="ObtuseAng"),
        GeometryDimensionDefinition(definition_id="DEF_P_TO_L", dimension_type=GeometryDimensionType.POINT_TO_LINE_DISTANCE, source_geometry_ids=("P_OFF_LINE", "L_HORIZ2"), label="PtToLine"),
    )
    anns = tuple(
        GeometryDimensionAnnotation(definition_id=d.definition_id, annotation_id=f"ANN_{d.definition_id}")
        for d in defs
    )
    return AnnotationValidationScenario(
        name="lines",
        geometries=(l_horiz, l_horiz2, l_vert, l_diag, l_short, l_zero, l_near_par, l_acute, l_obtuse, p_off),
        definitions=defs,
        annotations=anns,
    )


def build_circles_scenario() -> AnnotationValidationScenario:
    """B.3: Separated, tangent, overlapping, concentric, zero-radius, large/small circles."""
    c_a = CircleGeometry(geometry_id="C_A", center=Point2D(100.0, 120.0), radius=30.0, label="C_a")
    c_b = CircleGeometry(geometry_id="C_B", center=Point2D(200.0, 120.0), radius=30.0, label="C_b")
    c_tan = CircleGeometry(geometry_id="C_TAN", center=Point2D(160.0, 120.0), radius=30.0, label="C_tan")
    c_ovl = CircleGeometry(geometry_id="C_OVL", center=Point2D(125.0, 120.0), radius=30.0, label="C_ovl")
    c_con = CircleGeometry(geometry_id="C_CON", center=Point2D(100.0, 120.0), radius=50.0, label="C_con")
    c_zero = CircleGeometry(geometry_id="C_ZERO", center=Point2D(300.0, 120.0), radius=0.0, label="C_zero")
    c_large = CircleGeometry(geometry_id="C_LARGE", center=Point2D(420.0, 200.0), radius=110.0, label="C_large")
    c_small = CircleGeometry(geometry_id="C_SMALL", center=Point2D(320.0, 260.0), radius=4.0, label="C_small")

    defs = (
        GeometryDimensionDefinition(definition_id="DEF_C_RAD", dimension_type=GeometryDimensionType.CIRCLE_RADIUS, source_geometry_ids=("C_A",), label="Rad"),
        GeometryDimensionDefinition(definition_id="DEF_C_DIA", dimension_type=GeometryDimensionType.CIRCLE_DIAMETER, source_geometry_ids=("C_LARGE",), label="Dia"),
        GeometryDimensionDefinition(definition_id="DEF_C_ZERO", dimension_type=GeometryDimensionType.CIRCLE_RADIUS, source_geometry_ids=("C_ZERO",), label="ZeroRad"),
        GeometryDimensionDefinition(definition_id="DEF_C_CDIST", dimension_type=GeometryDimensionType.CIRCLE_CENTER_DISTANCE, source_geometry_ids=("C_A", "C_B"), label="CtrDist"),
        GeometryDimensionDefinition(definition_id="DEF_C_CLR_SEP", dimension_type=GeometryDimensionType.CIRCLE_EDGE_CLEARANCE, source_geometry_ids=("C_A", "C_B"), label="ClrSep"),
        GeometryDimensionDefinition(definition_id="DEF_C_CLR_TAN", dimension_type=GeometryDimensionType.CIRCLE_EDGE_CLEARANCE, source_geometry_ids=("C_A", "C_TAN"), label="ClrTan"),
        GeometryDimensionDefinition(definition_id="DEF_C_CLR_OVL", dimension_type=GeometryDimensionType.CIRCLE_EDGE_CLEARANCE, source_geometry_ids=("C_A", "C_OVL"), label="ClrOvl"),
        GeometryDimensionDefinition(definition_id="DEF_C_CLR_CON", dimension_type=GeometryDimensionType.CIRCLE_EDGE_CLEARANCE, source_geometry_ids=("C_A", "C_CON"), label="ClrCon"),
    )
    anns = tuple(
        GeometryDimensionAnnotation(definition_id=d.definition_id, annotation_id=f"ANN_{d.definition_id}")
        for d in defs
    )
    return AnnotationValidationScenario(
        name="circles",
        geometries=(c_a, c_b, c_tan, c_ovl, c_con, c_zero, c_large, c_small),
        definitions=defs,
        annotations=anns,
    )


def build_rectangles_scenario() -> AnnotationValidationScenario:
    """B.4: Square, wide, tall, very small, degenerate rectangles."""
    r_sq = RectangleGeometry(geometry_id="R_SQ", origin=Point2D(40.0, 40.0), width=60.0, height=60.0, label="Square")
    r_wide = RectangleGeometry(geometry_id="R_WIDE", origin=Point2D(140.0, 40.0), width=180.0, height=30.0, label="Wide")
    r_tall = RectangleGeometry(geometry_id="R_TALL", origin=Point2D(360.0, 40.0), width=30.0, height=160.0, label="Tall")
    r_tiny = RectangleGeometry(geometry_id="R_TINY", origin=Point2D(40.0, 150.0), width=3.0, height=3.0, label="Tiny")
    r_deg = RectangleGeometry(geometry_id="R_DEG", origin=Point2D(100.0, 150.0), width=0.0, height=40.0, label="Degenerate")

    defs = (
        GeometryDimensionDefinition(definition_id="DEF_R_W", dimension_type=GeometryDimensionType.RECTANGLE_WIDTH, source_geometry_ids=("R_WIDE",), label="W"),
        GeometryDimensionDefinition(definition_id="DEF_R_H", dimension_type=GeometryDimensionType.RECTANGLE_HEIGHT, source_geometry_ids=("R_TALL",), label="H"),
        GeometryDimensionDefinition(definition_id="DEF_R_A", dimension_type=GeometryDimensionType.RECTANGLE_AREA, source_geometry_ids=("R_SQ",), label="Area"),
        GeometryDimensionDefinition(definition_id="DEF_R_P", dimension_type=GeometryDimensionType.RECTANGLE_PERIMETER, source_geometry_ids=("R_TINY",), label="Perim"),
        GeometryDimensionDefinition(definition_id="DEF_R_DEG", dimension_type=GeometryDimensionType.RECTANGLE_WIDTH, source_geometry_ids=("R_DEG",), label="DegW"),
    )
    anns = tuple(
        GeometryDimensionAnnotation(definition_id=d.definition_id, annotation_id=f"ANN_{d.definition_id}")
        for d in defs
    )
    return AnnotationValidationScenario(
        name="rectangles",
        geometries=(r_sq, r_wide, r_tall, r_tiny, r_deg),
        definitions=defs,
        annotations=anns,
    )


def build_dense_all_types_scenario() -> AnnotationValidationScenario:
    """B.5: Dense layout covering all 14 dimension types, nearby/boundary labels, selected/locked/hidden states."""
    p1 = PointGeometry(geometry_id="D_P1", position=Point2D(10.0, 15.0), label="P1")
    p2 = PointGeometry(geometry_id="D_P2", position=Point2D(150.0, 15.0), label="P2")
    l1 = LineGeometry(geometry_id="D_L1", start=Point2D(40.0, 80.0), end=Point2D(240.0, 80.0), label="L1")
    l2 = LineGeometry(geometry_id="D_L2", start=Point2D(40.0, 120.0), end=Point2D(240.0, 120.0), label="L2")
    l3 = LineGeometry(geometry_id="D_L3", start=Point2D(80.0, 50.0), end=Point2D(200.0, 170.0), label="L3")
    c1 = CircleGeometry(geometry_id="D_C1", center=Point2D(360.0, 110.0), radius=40.0, label="C1")
    c2 = CircleGeometry(geometry_id="D_C2", center=Point2D(480.0, 110.0), radius=30.0, label="C2")
    r1 = RectangleGeometry(geometry_id="D_R1", origin=Point2D(60.0, 220.0), width=140.0, height=80.0, label="R1")

    defs = (
        GeometryDimensionDefinition(definition_id="D_01", dimension_type=GeometryDimensionType.POINT_TO_POINT_DISTANCE, source_geometry_ids=("D_P1", "D_P2"), label="01_P2P"),
        GeometryDimensionDefinition(definition_id="D_02", dimension_type=GeometryDimensionType.LINE_LENGTH, source_geometry_ids=("D_L1",), label="02_Len"),
        GeometryDimensionDefinition(definition_id="D_03", dimension_type=GeometryDimensionType.LINE_ORIENTATION, source_geometry_ids=("D_L3",), label="03_Ori"),
        GeometryDimensionDefinition(definition_id="D_04", dimension_type=GeometryDimensionType.CIRCLE_RADIUS, source_geometry_ids=("D_C1",), label="04_Rad"),
        GeometryDimensionDefinition(definition_id="D_05", dimension_type=GeometryDimensionType.CIRCLE_DIAMETER, source_geometry_ids=("D_C2",), label="05_Dia"),
        GeometryDimensionDefinition(definition_id="D_06", dimension_type=GeometryDimensionType.CIRCLE_CENTER_DISTANCE, source_geometry_ids=("D_C1", "D_C2"), label="06_CC"),
        GeometryDimensionDefinition(definition_id="D_07", dimension_type=GeometryDimensionType.CIRCLE_EDGE_CLEARANCE, source_geometry_ids=("D_C1", "D_C2"), label="07_Clr"),
        GeometryDimensionDefinition(definition_id="D_08", dimension_type=GeometryDimensionType.POINT_TO_LINE_DISTANCE, source_geometry_ids=("D_P1", "D_L1"), label="08_P2L"),
        GeometryDimensionDefinition(definition_id="D_09", dimension_type=GeometryDimensionType.PARALLEL_LINE_SEPARATION, source_geometry_ids=("D_L1", "D_L2"), label="09_Par"),
        GeometryDimensionDefinition(definition_id="D_10", dimension_type=GeometryDimensionType.LINE_TO_LINE_ANGLE, source_geometry_ids=("D_L1", "D_L3"), label="10_Ang"),
        GeometryDimensionDefinition(definition_id="D_11", dimension_type=GeometryDimensionType.RECTANGLE_WIDTH, source_geometry_ids=("D_R1",), label="11_W"),
        GeometryDimensionDefinition(definition_id="D_12", dimension_type=GeometryDimensionType.RECTANGLE_HEIGHT, source_geometry_ids=("D_R1",), label="12_H"),
        GeometryDimensionDefinition(definition_id="D_13", dimension_type=GeometryDimensionType.RECTANGLE_AREA, source_geometry_ids=("D_R1",), label="13_Area"),
        GeometryDimensionDefinition(definition_id="D_14", dimension_type=GeometryDimensionType.RECTANGLE_PERIMETER, source_geometry_ids=("D_R1",), label="14_Perim"),
    )
    anns = (
        GeometryDimensionAnnotation(definition_id="D_01", annotation_id="DA_01", offset_x=0.0, offset_y=-10.0),
        GeometryDimensionAnnotation(definition_id="D_02", annotation_id="DA_02", locked=True),
        GeometryDimensionAnnotation(definition_id="D_03", annotation_id="DA_03", visible=False),
        GeometryDimensionAnnotation(definition_id="D_04", annotation_id="DA_04"),
        GeometryDimensionAnnotation(definition_id="D_05", annotation_id="DA_05"),
        GeometryDimensionAnnotation(definition_id="D_06", annotation_id="DA_06"),
        GeometryDimensionAnnotation(definition_id="D_07", annotation_id="DA_07"),
        GeometryDimensionAnnotation(definition_id="D_08", annotation_id="DA_08"),
        GeometryDimensionAnnotation(definition_id="D_09", annotation_id="DA_09"),
        GeometryDimensionAnnotation(definition_id="D_10", annotation_id="DA_10"),
        GeometryDimensionAnnotation(definition_id="D_11", annotation_id="DA_11"),
        GeometryDimensionAnnotation(definition_id="D_12", annotation_id="DA_12"),
        GeometryDimensionAnnotation(definition_id="D_13", annotation_id="DA_13"),
        GeometryDimensionAnnotation(definition_id="D_14", annotation_id="DA_14"),
    )
    return AnnotationValidationScenario(
        name="dense_all_types",
        geometries=(p1, p2, l1, l2, l3, c1, c2, r1),
        definitions=defs,
        annotations=anns,
    )


def populate_manager(manager: GeometryManager, scenario: AnnotationValidationScenario) -> None:
    """Load a deterministic scenario into a GeometryManager."""
    manager.clear()
    for g in scenario.geometries:
        manager.add_geometry(g)
    for d in scenario.definitions:
        manager.add_dimension_definition(d)
    for a in scenario.annotations:
        manager.add_annotation(a)
