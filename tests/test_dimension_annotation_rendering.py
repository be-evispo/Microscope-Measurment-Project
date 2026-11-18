"""Tests for DimensionAnnotationRenderer and MicroscopeViewport integration (Phase 5C.4.4)."""

from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementUnit
from core.calibration.calibration_profile import CalibrationProfile
from core.geometry_overlay import (
    AnnotationGeometryGenerator,
    AnnotationGeometryStatus,
    DimensionStatus,
    GeneratedAnnotationGeometry,
    GeometryCalculator,
    GeometryDimension,
    GeometryDimensionType,
    LineGeometry,
    PointGeometry,
    create_default_annotation,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from ui.dimension_annotation_renderer import (
    DimensionAnnotationRenderer,
    PreparedDimensionAnnotation,
    format_dimension_annotation_text,
)
from ui.geometry_overlay_renderer import GeometryOverlayRenderer
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _render_ann_image(
    width: int,
    height: int,
    prepared: list[PreparedDimensionAnnotation],
    transform: CoordinateTransform | None = None,
) -> QImage:
    _ensure_qapp()
    img = QImage(width, height, QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 255))
    painter = QPainter(img)
    DimensionAnnotationRenderer.render(
        painter,
        prepared,
        transform or CoordinateTransform(1.0, 0.0, 0.0),
        decimal_places=2,
    )
    painter.end()
    return img


def _count_nonblack(qimg: QImage) -> int:
    ptr = qimg.bits()
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape((qimg.height(), qimg.bytesPerLine() // 4, 4))
    rgb = arr[:, : qimg.width(), :3]
    return int(np.count_nonzero(np.any(rgb > 0, axis=2)))


# ---------------------------------------------------------------------------
# 1. Text Formatting & Visibility Rules
# ---------------------------------------------------------------------------


def test_dimension_annotation_text_formatting_all_states() -> None:
    d_valid = GeometryDimension(
        dimension_type=GeometryDimensionType.LINE_LENGTH,
        source_geometry_ids=("L1",),
        pixel_value=100.0,
        physical_value=12.456,
        unit="mm",
        status=DimensionStatus.VALID,
        label="Gap",
    )
    assert format_dimension_annotation_text(d_valid, 2) == "Gap: 12.46 mm"

    d_uncal = GeometryDimension(
        dimension_type=GeometryDimensionType.LINE_LENGTH,
        source_geometry_ids=("L1",),
        pixel_value=124.5,
        physical_value=None,
        unit="px",
        status=DimensionStatus.VALID,
    )
    assert format_dimension_annotation_text(d_uncal, 1) == "124.5 px (uncalibrated)"

    d_aniso = GeometryDimension(
        dimension_type=GeometryDimensionType.CIRCLE_DIAMETER,
        source_geometry_ids=("C1",),
        pixel_value=50.0,
        physical_value=None,
        unit="px",
        status=DimensionStatus.ANISOTROPIC_AMBIGUOUS,
    )
    assert format_dimension_annotation_text(d_aniso, 1) == "50.0 px (anisotropic)"

    d_inv = GeometryDimension(
        dimension_type=GeometryDimensionType.POINT_TO_POINT_DISTANCE,
        source_geometry_ids=("P1", "P2"),
        pixel_value=None,
        status=DimensionStatus.INVALID_REFERENCE,
    )
    assert format_dimension_annotation_text(d_inv) == "Invalid reference"

    d_deg = GeometryDimension(
        dimension_type=GeometryDimensionType.LINE_LENGTH,
        source_geometry_ids=("L1",),
        pixel_value=0.0,
        status=DimensionStatus.DEGENERATE,
    )
    assert format_dimension_annotation_text(d_deg) == "Degenerate"

    d_np = GeometryDimension(
        dimension_type=GeometryDimensionType.PARALLEL_LINE_SEPARATION,
        source_geometry_ids=("L1", "L2"),
        pixel_value=None,
        status=DimensionStatus.NON_PARALLEL,
    )
    assert format_dimension_annotation_text(d_np) == "Not parallel"


def test_renderer_primitives_and_visibility_suppression() -> None:
    calc = GeometryCalculator()
    gen = AnnotationGeometryGenerator()

    l1 = LineGeometry(geometry_id="L1", start=Point2D(40.0, 120.0), end=Point2D(180.0, 120.0))
    l2 = LineGeometry(geometry_id="L2", start=Point2D(40.0, 120.0), end=Point2D(160.0, 200.0))
    pt = PointGeometry(geometry_id="P1", position=Point2D(220.0, 60.0))

    # Angle arc + intersection + segments + text
    from core.geometry_overlay import GeometryDimensionDefinition

    defn_ang = GeometryDimensionDefinition(
        dimension_type=GeometryDimensionType.LINE_TO_LINE_ANGLE,
        source_geometry_ids=("L1", "L2"),
        label="Theta",
    )
    dim_ang = calc.line_to_line_angle(l1, l2)
    ann_ang = create_default_annotation(defn_ang)
    gen_ang = gen.generate([l1, l2], defn_ang, dim_ang, ann_ang)

    # Point-to-line exterior projection + extension line + projection marker
    defn_p2l = GeometryDimensionDefinition(
        dimension_type=GeometryDimensionType.POINT_TO_LINE_DISTANCE,
        source_geometry_ids=("P1", "L1"),
    )
    dim_p2l = calc.point_to_line_distance(pt, l1)
    ann_p2l = create_default_annotation(defn_p2l)
    gen_p2l = gen.generate([pt, l1], defn_p2l, dim_p2l, ann_p2l)

    items = [
        PreparedDimensionAnnotation(generated=gen_ang, dimension=dim_ang, definition_visible=True, annotation_visible=True),
        PreparedDimensionAnnotation(generated=gen_p2l, dimension=dim_p2l, definition_visible=True, annotation_visible=True),
    ]
    img_vis = _render_ann_image(300, 260, items)
    assert _count_nonblack(img_vis) > 50

    # Hidden annotation or hidden definition renders zero pixels
    items_hidden_ann = [
        PreparedDimensionAnnotation(generated=gen_ang, dimension=dim_ang, definition_visible=True, annotation_visible=False),
    ]
    assert _count_nonblack(_render_ann_image(300, 260, items_hidden_ann)) == 0

    items_hidden_def = [
        PreparedDimensionAnnotation(generated=gen_ang, dimension=dim_ang, definition_visible=False, annotation_visible=True),
    ]
    assert _count_nonblack(_render_ann_image(300, 260, items_hidden_def)) == 0


# ---------------------------------------------------------------------------
# 2. Zoom/Pan Invariance, No Regeneration on Pan/Zoom, Suppression & Architecture
# ---------------------------------------------------------------------------


def test_mainwindow_annotation_sync_pan_zoom_and_intrinsic_suppression(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "cfg_ann_render.json")
    win = MainWindow(config_manager=cfg)
    win.resize(900, 700)
    win.viewport.resize(500, 400)
    win.viewport.set_image(np.full((300, 300, 3), 25, dtype=np.uint8), fit=True)

    line = win.geometry_controller.create_line(
        Point2D(50.0, 100.0), Point2D(200.0, 100.0), label="Span"
    )
    defn = win.geometry_controller.create_dimension_definition(
        GeometryDimensionType.LINE_LENGTH, (line.geometry_id,), label="Len"
    )
    assert len(win.viewport._dimension_annotations) == 1
    assert (line.geometry_id, GeometryDimensionType.LINE_LENGTH) in win.viewport._suppressed_intrinsic_keys

    # Intrinsic badge text for LINE_LENGTH is suppressed when explicit visible annotation exists
    text = GeometryOverlayRenderer._format_annotation_text(
        line,
        win.geometry_controller.cached_dimensions,
        decimal_places=2,
        suppressed_intrinsic_keys=win.viewport._suppressed_intrinsic_keys,
    )
    assert text == "Span"

    # Pan and zoom repaint WITHOUT regenerating annotation geometry
    with patch.object(win.geometry_controller.annotation_generator, "generate") as mock_gen:
        win.viewport.zoom_in()
        win.viewport.transform.pan_by(30.0, -15.0)
        win.viewport.resize(600, 480)
        grabbed = win.viewport.grab()
        assert not grabbed.isNull()
        mock_gen.assert_not_called()

    # Calibration update refreshes displayed physical value in prepared annotations
    cal = CalibrationProfile(
        profile_id="CAL-REND",
        profile_name="2um",
        reference_distance=20.0,
        pixel_distance=10.0,
        unit=MeasurementUnit.MICROMETER,
    )
    win.calibration_engine.register_profile(cal, set_active=True, save=False)
    win.calibration_controller._recalculate_and_sync_all()
    assert win.viewport._dimension_annotations[0].dimension.physical_value == pytest.approx(300.0)

    # Switching image clears stale annotation overlays
    win.geometry_controller.switch_active_image(
        ImageMetadata(image_id="IMG-CLR", filename="clr.png", width=300, height=300),
        save_pending=False,
    )
    assert win.viewport._dimension_annotations == []
    assert win.viewport._suppressed_intrinsic_keys == set()
    win.close()


def test_dimension_annotation_renderer_has_no_db_calc_or_generator_imports() -> None:
    path = Path("ui/dimension_annotation_renderer.py")
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    forbidden = ("database", "sqlalchemy")
    forbidden_names = {"GeometryCalculator", "AnnotationGeometryGenerator"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith(forbidden)
                assert alias.name not in forbidden_names
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith(forbidden)
            for alias in node.names:
                assert alias.name not in forbidden_names
