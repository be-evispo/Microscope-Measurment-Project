"""Phase 6.10.5C tests: Viewport Numeric Geometry Preview Infrastructure."""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QColor, QImage, QKeyEvent, QPainter
from PySide6.QtWidgets import QApplication

from app.constants import MeasurementToolType, MeasurementUnit
from core.drafting_assistance import SnapSettings
from core.geometry_overlay import (
    CircleGeometry,
    GeometryAppearance,
    GeometryConstructionError,
    GeometryLinePattern,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from features.geometry.geometry_controller import GeometryController
from ui.geometry_overlay_renderer import GeometryOverlayRenderer, GeometryToolMode
from ui.viewport import MicroscopeViewport


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_viewport_with_image(w: int = 320, h: int = 240) -> tuple[MicroscopeViewport, GeometryController]:
    _ensure_qapp()
    vp = MicroscopeViewport()
    vp.resize(w, h)
    ctrl = GeometryController()
    vp.bind_geometry_manager(ctrl.manager)
    vp.bind_geometry_controller(ctrl)
    # Dark image so overlay pixels are clearly distinguishable
    img = np.zeros((h, w, 3), dtype=np.uint8)
    vp.set_image(img, fit=False)
    vp.transform = CoordinateTransform(zoom=1.0, pan_x=0.0, pan_y=0.0)
    return vp, ctrl


def _count_lit_pixels(vp: MicroscopeViewport) -> int:
    qimg = vp.grab().toImage()
    ptr = qimg.bits()
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape((qimg.height(), qimg.bytesPerLine() // 4, 4))
    rgb = arr[:, : qimg.width(), :3]
    return int(np.count_nonzero(np.any(rgb > 30, axis=2)))


# ---------------------------------------------------------------------------
# A. All 4 Primitive Previews + Non-Mutation + Non-Selectable + Non-Snappable
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "geom",
    [
        PointGeometry(geometry_id="PREV-P", position=Point2D(80.0, 80.0), color="#38BDF8"),
        LineGeometry(geometry_id="PREV-L", start=Point2D(30.0, 60.0), end=Point2D(200.0, 60.0), color="#38BDF8"),
        CircleGeometry(geometry_id="PREV-C", center=Point2D(120.0, 120.0), radius=40.0, color="#38BDF8"),
        RectangleGeometry(geometry_id="PREV-R", origin=Point2D(40.0, 40.0), width=120.0, height=80.0, color="#38BDF8"),
    ],
)
def test_new_geometry_preview_renders_all_four_types_without_mutating_state(geom) -> None:
    vp, ctrl = _make_viewport_with_image()
    baseline_lit = _count_lit_pixels(vp)

    vp.set_numeric_geometry_preview(geom)
    assert vp.numeric_geometry_preview is not None
    assert vp.numeric_geometry_preview.geometry_id == geom.geometry_id

    # Must NOT mutate GeometryManager, _geometry_overlays, or selection
    assert ctrl.manager.list_geometries() == []
    assert vp._geometry_overlays == []
    assert ctrl.manager.selected_ids == []
    assert ctrl.manager.hit_test(Point2D(80.0, 80.0), tolerance=200.0) is None

    # Must NOT be snap-eligible (no geometries in manager -> snap does not snap to preview)
    vp.set_osnap_settings(SnapSettings(enabled=True))
    res = vp._resolve_drafting_point(Point2D(80.0, 80.0))
    assert res.snap_result is None or not res.snap_result.snapped

    # Must render visibly
    assert _count_lit_pixels(vp) > baseline_lit


# ---------------------------------------------------------------------------
# B. Existing Geometry Refinement Preview, Apply, Failed Apply, Cancel
# ---------------------------------------------------------------------------


def test_existing_geometry_refinement_preview_apply_failed_apply_and_cancel() -> None:
    vp, ctrl = _make_viewport_with_image()
    committed = ctrl.create_line(Point2D(40.0, 60.0), Point2D(100.0, 60.0), label="Base")
    vp.set_geometry_overlays(ctrl.list_geometries(include_hidden=False), ctrl.selected_ids, ctrl.cached_dimensions)

    # Preview refinement (longer line)
    preview_res = ctrl.preview_refine_geometry(committed.geometry_id, length=180.0, angle_deg=0.0)
    vp.set_numeric_geometry_preview(preview_res.geometry)

    # Committed geometry in manager remains unchanged during preview
    stored = ctrl.get_geometry(committed.geometry_id)
    assert isinstance(stored, LineGeometry)
    assert stored.end == Point2D(100.0, 60.0)
    assert vp._geometry_preview_override is not None
    assert vp._numeric_geometry_preview is None

    # Cancel restores committed geometry visually
    vp.clear_numeric_geometry_preview()
    assert vp.numeric_geometry_preview is None
    assert vp._geometry_preview_override is None

    # New geometry preview: Failed Apply preserves preview; Successful Apply clears preview
    new_preview = ctrl.preview_numeric_line(Point2D(20.0, 120.0), length=90.0, angle_deg=0.0)
    vp.set_numeric_geometry_preview(new_preview.geometry)
    assert vp.numeric_geometry_preview is not None

    with pytest.raises(GeometryConstructionError):
        ctrl.preview_numeric_line(Point2D(20.0, 120.0), length=-10.0, angle_deg=0.0)
    # Preview is still preserved after failed Apply!
    assert vp.numeric_geometry_preview is not None

    # Successful Apply commits and syncs overlays -> clears transient preview
    ctrl.commit_construction(new_preview)
    vp.set_geometry_overlays(ctrl.list_geometries(include_hidden=False), ctrl.selected_ids, ctrl.cached_dimensions)
    assert vp.numeric_geometry_preview is None
    assert len(ctrl.list_geometries()) == 2


# ---------------------------------------------------------------------------
# C. Lifecycle: Escape, Image Switch, Tool Switch, Repaint Persistence
# ---------------------------------------------------------------------------


def test_preview_lifecycle_escape_image_switch_tool_switch_and_repaint() -> None:
    vp, ctrl = _make_viewport_with_image()
    prev = ctrl.preview_numeric_circle(Point2D(150.0, 120.0), radius=35.0)
    vp.set_numeric_geometry_preview(prev.geometry)

    # Repeated repaint must NOT clear preview
    for _ in range(3):
        vp.repaint()
        assert vp.numeric_geometry_preview is not None

    # Escape clears preview
    esc = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    vp.keyPressEvent(esc)
    assert vp.numeric_geometry_preview is None

    # Image switch clears preview
    vp.set_numeric_geometry_preview(prev.geometry)
    assert vp.numeric_geometry_preview is not None
    vp.set_image(np.zeros((240, 320, 3), dtype=np.uint8), fit=False)
    assert vp.numeric_geometry_preview is None

    # Tool switch clears incompatible preview
    vp.set_numeric_geometry_preview(prev.geometry)
    vp.set_geometry_tool(GeometryToolMode.LINE)
    assert vp.numeric_geometry_preview is None

    vp.set_numeric_geometry_preview(prev.geometry)
    vp.set_active_tool(MeasurementToolType.DISTANCE)
    assert vp.numeric_geometry_preview is None


# ---------------------------------------------------------------------------
# D. Appearance Rendering & Interactive Drag Preview Intact
# ---------------------------------------------------------------------------


def test_preview_respects_appearance_and_drag_preview_remains_intact() -> None:
    _ensure_qapp()
    transform = CoordinateTransform(1.0, 0.0, 0.0)

    thin = LineGeometry(
        geometry_id="PREV-THIN",
        start=Point2D(20.0, 60.0),
        end=Point2D(200.0, 60.0),
        color="#FF4020",
        appearance=GeometryAppearance(line_width_px=1.0, line_pattern=GeometryLinePattern.DASHED, opacity=0.3),
    )
    thick = LineGeometry(
        geometry_id="PREV-THICK",
        start=Point2D(20.0, 60.0),
        end=Point2D(200.0, 60.0),
        color="#FF4020",
        appearance=GeometryAppearance(line_width_px=4.5, line_pattern=GeometryLinePattern.DASHED, opacity=1.0),
    )

    def _render_prev(g: LineGeometry) -> int:
        img = QImage(240, 120, QImage.Format.Format_ARGB32)
        img.fill(QColor(0, 0, 0, 255))
        p = QPainter(img)
        GeometryOverlayRenderer.render_numeric_preview(p, g, transform)
        p.end()
        arr = np.frombuffer(img.bits(), dtype=np.uint8).reshape((120, img.bytesPerLine() // 4, 4))
        return int(np.sum(arr[:, :240, 2]))  # Red channel sum in BGRA

    assert _render_prev(thick) > _render_prev(thin) > 0

    # Existing drag preview remains intact
    vp, ctrl = _make_viewport_with_image()
    line = ctrl.create_line(Point2D(40.0, 80.0), Point2D(120.0, 80.0))
    vp.set_geometry_overlays(ctrl.list_geometries(include_hidden=False), {line.geometry_id}, ctrl.cached_dimensions)
    vp._geometry_dragging_vertex = (line.geometry_id, 1, line)
    vp._update_geometry_vertex_preview(Point2D(160.0, 80.0))
    assert isinstance(vp._geometry_preview_override, LineGeometry)
    assert vp._geometry_preview_override.end == Point2D(160.0, 80.0)
    vp._commit_geometry_drag(Point2D(160.0, 80.0))
    assert vp._geometry_preview_override is None
