"""Phase 6.10.4 tests: Geometry Appearance & Offscreen Qt Rendering."""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from core.geometry_overlay import (
    AnnotationGeometryGenerator,
    CircleGeometry,
    GeometryAppearance,
    GeometryCalculator,
    GeometryDimensionDefinition,
    GeometryDimensionType,
    GeometryLinePattern,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
    create_default_annotation,
)
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from ui.dimension_annotation_renderer import (
    DimensionAnnotationRenderer,
    PreparedDimensionAnnotation,
)
from ui.geometry_overlay_renderer import GeometryOverlayRenderer, GeometryToolMode


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _qimage_to_rgba(img: QImage) -> np.ndarray:
    ptr = img.bits()
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape((img.height(), img.bytesPerLine() // 4, 4))
    # Format_ARGB32 on little-endian is BGRA in memory
    bgra = arr[:, : img.width(), :].copy()
    rgba = bgra[:, :, [2, 1, 0, 3]]
    return rgba


def _render_geometries(
    width: int,
    height: int,
    *,
    geometries,
    selected_ids=(),
    dimensions=(),
    transform: CoordinateTransform | None = None,
) -> QImage:
    _ensure_qapp()
    img = QImage(width, height, QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 255))
    painter = QPainter(img)
    GeometryOverlayRenderer.render(
        painter,
        geometries=geometries,
        selected_ids=set(selected_ids),
        dimensions=dimensions,
        transform=transform or CoordinateTransform(1.0, 0.0, 0.0),
    )
    painter.end()
    return img


def _measure_horizontal_stroke_thickness(img: QImage, x_sample: int) -> int:
    rgba = _qimage_to_rgba(img)
    col = rgba[:, x_sample, :3]
    return int(np.count_nonzero(np.any(col > 10, axis=1)))


# ---------------------------------------------------------------------------
# A. Pattern, Thickness, Opacity, Color, All 4 Primitives
# ---------------------------------------------------------------------------


def test_patterns_continuous_dashed_dotted_are_distinct() -> None:
    counts: dict[GeometryLinePattern, int] = {}
    for pat in (
        GeometryLinePattern.CONTINUOUS,
        GeometryLinePattern.DASHED,
        GeometryLinePattern.DOTTED,
    ):
        line = LineGeometry(
            geometry_id=f"L-{pat.value}",
            start=Point2D(20.0, 50.0),
            end=Point2D(220.0, 50.0),
            color="#FFFFFF",
            appearance=GeometryAppearance(line_width_px=2.0, line_pattern=pat, opacity=1.0),
        )
        img = _render_geometries(260, 100, geometries=[line])
        rgba = _qimage_to_rgba(img)
        counts[pat] = int(np.count_nonzero(rgba[50, 25:215, 0] > 100))

    # Continuous covers 100% of interior pixels; dashed has more lit pixels than dotted
    assert counts[GeometryLinePattern.CONTINUOUS] == 190
    assert 40 < counts[GeometryLinePattern.DASHED] < counts[GeometryLinePattern.CONTINUOUS]
    assert 15 < counts[GeometryLinePattern.DOTTED] < counts[GeometryLinePattern.DASHED]


def test_thickness_range_scales_rendered_stroke_width() -> None:
    measured: list[int] = []
    for width_px in (0.5, 1.6, 5.0):
        line = LineGeometry(
            geometry_id="L-THICK",
            start=Point2D(20.0, 60.0),
            end=Point2D(180.0, 60.0),
            color="#FFFFFF",
            appearance=GeometryAppearance(line_width_px=width_px),
        )
        img = _render_geometries(200, 120, geometries=[line])
        measured.append(_measure_horizontal_stroke_thickness(img, 100))

    assert measured[0] <= measured[1] < measured[2]
    assert measured[2] >= 5


def test_opacity_range_and_color_rendering() -> None:
    means: list[float] = []
    for alpha in (0.0, 0.5, 1.0):
        line = LineGeometry(
            geometry_id="L-OP",
            start=Point2D(20.0, 50.0),
            end=Point2D(180.0, 50.0),
            color="#FF4020",
            appearance=GeometryAppearance(line_width_px=2.0, opacity=alpha),
        )
        img = _render_geometries(200, 100, geometries=[line])
        rgba = _qimage_to_rgba(img)
        red_mean = float(np.mean(rgba[50, 40:160, 0]))
        blue_mean = float(np.mean(rgba[50, 40:160, 2]))
        means.append(red_mean)
        if alpha > 0.0:
            assert red_mean > blue_mean

    assert means[0] == 0.0
    assert 80.0 < means[1] < 160.0
    assert means[2] > 240.0


def test_all_primitives_selected_and_locked_respect_appearance() -> None:
    app_custom = GeometryAppearance(
        line_width_px=3.0,
        line_pattern=GeometryLinePattern.DASHED,
        opacity=0.8,
    )
    geoms = [
        PointGeometry(geometry_id="P1", position=Point2D(40.0, 40.0), color="#38BDF8", appearance=app_custom),
        LineGeometry(geometry_id="L1", start=Point2D(20.0, 90.0), end=Point2D(140.0, 90.0), color="#22C55E", appearance=app_custom),
        CircleGeometry(geometry_id="C1", center=Point2D(110.0, 150.0), radius=25.0, color="#F59E0B", appearance=app_custom),
        RectangleGeometry(geometry_id="R1", origin=Point2D(160.0, 40.0), width=60.0, height=50.0, color="#EF4444", appearance=app_custom, locked=True),
    ]
    for g in geoms:
        img_normal = _render_geometries(260, 220, geometries=[g])
        img_sel = _render_geometries(260, 220, geometries=[g], selected_ids={g.geometry_id})
        n_norm = int(np.count_nonzero(np.any(_qimage_to_rgba(img_normal)[:, :, :3] > 0, axis=2)))
        n_sel = int(np.count_nonzero(np.any(_qimage_to_rgba(img_sel)[:, :, :3] > 0, axis=2)))
        assert n_norm > 15
        assert n_sel > n_norm


# ---------------------------------------------------------------------------
# B. Zoom-Invariant Thickness (0.25x .. 10x)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("zoom", [0.25, 0.5, 1.0, 2.0, 5.0, 10.0])
def test_zoom_invariant_stroke_thickness(zoom: float) -> None:
    # Place a long horizontal line centered in the 240x120 viewport at every zoom
    half_len_img = 80.0 / zoom
    line = LineGeometry(
        geometry_id="L-ZOOM",
        start=Point2D(500.0 - half_len_img, 500.0),
        end=Point2D(500.0 + half_len_img, 500.0),
        color="#FFFFFF",
        appearance=GeometryAppearance(line_width_px=2.0, line_pattern=GeometryLinePattern.CONTINUOUS, opacity=1.0),
    )
    # Pan so image (500, 500) maps to viewport (120, 60)
    pan_x = 120.0 - 500.0 * zoom
    pan_y = 60.0 - 500.0 * zoom
    transform = CoordinateTransform(zoom=zoom, pan_x=pan_x, pan_y=pan_y)

    img = _render_geometries(240, 120, geometries=[line], transform=transform)
    thickness = _measure_horizontal_stroke_thickness(img, 120)
    # 2.0 logical viewport px should always rasterize to 2-3 px regardless of 40x zoom span
    assert 2 <= thickness <= 3


# ---------------------------------------------------------------------------
# C. Preview Rendering, Annotation Independence, Consecutive Paints
# ---------------------------------------------------------------------------


def test_preview_rendering_is_distinguishable_from_committed_solid_line() -> None:
    _ensure_qapp()
    transform = CoordinateTransform(1.0, 0.0, 0.0)

    committed = LineGeometry(
        geometry_id="L-COMMIT",
        start=Point2D(20.0, 50.0),
        end=Point2D(220.0, 50.0),
        color="#38BDF8",
        appearance=GeometryAppearance(line_width_px=1.6, line_pattern=GeometryLinePattern.CONTINUOUS, opacity=1.0),
    )
    img_committed = _render_geometries(260, 100, geometries=[committed], transform=transform)

    img_preview = QImage(260, 100, QImage.Format.Format_ARGB32)
    img_preview.fill(QColor(0, 0, 0, 255))
    p = QPainter(img_preview)
    GeometryOverlayRenderer.render_preview(
        p,
        tool_mode=GeometryToolMode.LINE,
        draft_points=[Point2D(20.0, 50.0)],
        cursor_img_pt=Point2D(220.0, 50.0),
        transform=transform,
    )
    p.end()

    lit_committed = int(np.count_nonzero(np.any(_qimage_to_rgba(img_committed)[50, 25:215, :3] > 20, axis=1)))
    lit_preview = int(np.count_nonzero(np.any(_qimage_to_rgba(img_preview)[50, 25:215, :3] > 20, axis=1)))
    assert lit_committed == 190
    assert 40 < lit_preview < lit_committed


def test_dimension_annotation_independence_and_no_opacity_accumulation() -> None:
    _ensure_qapp()
    transform = CoordinateTransform(1.0, 0.0, 0.0)
    calc = GeometryCalculator()
    gen = AnnotationGeometryGenerator()

    line_base = LineGeometry(
        geometry_id="L-ANN",
        start=Point2D(30.0, 120.0),
        end=Point2D(190.0, 120.0),
        color="#38BDF8",
        appearance=GeometryAppearance(line_width_px=1.6, line_pattern=GeometryLinePattern.CONTINUOUS, opacity=1.0),
    )
    line_faint = LineGeometry(
        geometry_id="L-ANN",
        start=Point2D(30.0, 120.0),
        end=Point2D(190.0, 120.0),
        color="#FF00FF",
        appearance=GeometryAppearance(line_width_px=5.0, line_pattern=GeometryLinePattern.DOTTED, opacity=0.0),
    )

    dim = calc.line_length(line_base, None)
    defn = GeometryDimensionDefinition(
        definition_id="DEF-1",
        dimension_type=GeometryDimensionType.LINE_LENGTH,
        source_geometry_ids=("L-ANN",),
    )
    ann = create_default_annotation(defn)
    generated = gen.generate({"L-ANN": line_base}, defn, dim, ann)
    prepared = [PreparedDimensionAnnotation(generated=generated, dimension=dim)]

    def _render_ann_after_geom(geom_obj: LineGeometry) -> QImage:
        img = QImage(260, 200, QImage.Format.Format_ARGB32)
        img.fill(QColor(0, 0, 0, 255))
        painter = QPainter(img)
        GeometryOverlayRenderer.render(
            painter,
            geometries=[geom_obj],
            selected_ids=set(),
            dimensions=(),
            transform=transform,
        )
        assert painter.opacity() == 1.0
        DimensionAnnotationRenderer.render(painter, prepared, transform)
        painter.end()
        return img

    img1 = _render_ann_after_geom(line_base)
    img2 = _render_ann_after_geom(line_faint)
    # Dimension annotation region (y < 110, above the line at y=120) must be identical
    arr1 = _qimage_to_rgba(img1)[:105, :, :]
    arr2 = _qimage_to_rgba(img2)[:105, :, :]
    assert np.array_equal(arr1, arr2)

    # Multiple consecutive paint operations on a single painter must not accumulate opacity
    semi = LineGeometry(
        geometry_id="L-SEMI",
        start=Point2D(20.0, 50.0),
        end=Point2D(180.0, 50.0),
        color="#FFFFFF",
        appearance=GeometryAppearance(line_width_px=2.0, opacity=0.5),
    )
    img_rep = QImage(200, 100, QImage.Format.Format_ARGB32)
    img_rep.fill(QColor(0, 0, 0, 255))
    painter_rep = QPainter(img_rep)
    for _ in range(5):
        GeometryOverlayRenderer.render(
            painter_rep,
            geometries=[semi],
            selected_ids=set(),
            dimensions=(),
            transform=transform,
        )
        assert painter_rep.opacity() == 1.0
    painter_rep.end()
