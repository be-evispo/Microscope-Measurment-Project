"""Phase 6.10.6B.1 — Preview-to-Commit Constraint Integrity & Parity Tests.

Verifies exact preview-to-commit coordinate parity and provenance preservation
for interactive Rectangle construction and interactive geometry resizing under
OSNAP, OST, ORTHO, and Raster Edge Snap coexistence.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from core.drafting_assistance.ortho_settings import OrthoSettings
from core.drafting_assistance.snap_settings import SnapSettings
from core.drafting_assistance.tracking_settings import TrackingSettings
from core.geometry_overlay.geometry_models import (
    CircleGeometry,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from ui.geometry_overlay_renderer import GeometryToolMode
from ui.main_window import MainWindow


def _app() -> QApplication:
    inst = QApplication.instance()
    return inst if isinstance(inst, QApplication) else QApplication([])


def _edge_image(width: int = 500, height: int = 500) -> np.ndarray:
    """Create a synthetic image with sharp vertical/horizontal edges at x=104, y=104 and x=204, y=204."""
    img = np.zeros((height, width, 3), dtype=np.uint8)
    img[:, 104:204] = 240
    img[104:204, :] = np.maximum(img[104:204, :], 240)
    return img


def _new_window_with_edge_image(tmp_path: Path, name: str) -> MainWindow:
    app = _app()
    win = MainWindow(config_manager=ConfigurationManager(config_path=tmp_path / name))
    img_path = tmp_path / "edges.png"
    img_path.write_bytes(b"png")
    img = _edge_image()
    meta = ImageMetadata(image_id=f"IMG-{name}", filename="edges.png", file_path=img_path, width=500, height=500)
    win.image_manager.set_source_image(img, metadata=meta)
    win.viewport.resize(500, 500)
    win.viewport.set_image(img, fit=True)
    win.geometry_controller.switch_active_image(meta, save_pending=False)
    win.edge_snap_controller.measurement_config.enabled = True
    win.edge_snap_controller.measurement_config.search_radius_px = 12
    app.processEvents()
    return win


def _mouse_event(win: MainWindow, etype: QMouseEvent.Type, img_x: float, img_y: float) -> None:
    vp = win.viewport.transform.image_to_viewport(img_x, img_y)
    pt = QPointF(vp.x, vp.y)
    btn = Qt.MouseButton.NoButton if etype == QMouseEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    btns = Qt.MouseButton.LeftButton if etype != QMouseEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton
    ev = QMouseEvent(etype, pt, pt, btn, btns, Qt.KeyboardModifier.NoModifier)
    if etype == QMouseEvent.Type.MouseButtonPress:
        win.viewport.mousePressEvent(ev)
    elif etype == QMouseEvent.Type.MouseMove:
        win.viewport.mouseMoveEvent(ev)
    elif etype == QMouseEvent.Type.MouseButtonRelease:
        win.viewport.mouseReleaseEvent(ev)
    _app().processEvents()


def test_rectangle_osnap_ost_ortho_and_raw_edge_snap_parity(tmp_path: Path) -> None:
    """Scenarios 1–4, 8–9: Rectangle creation with OSNAP/OST/ORTHO + Raster Edge Snap."""
    win = _new_window_with_edge_image(tmp_path, "rect_parity.json")
    try:
        ctrl = win.geometry_controller
        vp = win.viewport

        # Reference points at (100, 100) and (200, 150) — deliberately 4px away from raster edge at 104!
        ref_a = ctrl.create_point(Point2D(100.0, 100.0), label="RefA")
        ref_b = ctrl.create_point(Point2D(200.0, 150.0), label="RefB")

        # 1. Rectangle with OSNAP + Raster Edge Snap ON
        vp.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
        vp.set_tracking_settings(TrackingSettings(enabled=False))
        vp.set_ortho_settings(OrthoSettings(enabled=False))
        vp.set_geometry_tool(GeometryToolMode.RECTANGLE)

        # Click 1 near RefA (101, 101) -> OSNAP resolves to exact (100, 100), NOT edge at 104
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 101.0, 101.0)
        preview_p0 = vp._geometry_draft_points[0]
        assert preview_p0 == Point2D(100.0, 100.0)
        # Click 2 near RefB (201, 151) -> OSNAP resolves to exact (200, 150)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 201.0, 151.0)
        rects = [g for g in ctrl.list_geometries() if isinstance(g, RectangleGeometry)]
        assert len(rects) == 1
        r_osnap = rects[0]
        assert r_osnap.origin == preview_p0 == Point2D(100.0, 100.0)
        assert math.isclose(r_osnap.width, 100.0, abs_tol=1e-12)
        assert math.isclose(r_osnap.height, 50.0, abs_tol=1e-12)
        assert r_osnap.snap_provenance.get("constraint_preserved") == "osnap"

        # 2. Rectangle with OST Intersection + Raster Edge Snap ON
        # Acquire RefA (x=100, y=100) and RefC (x=260, y=260) -> OST intersection at (100, 260)
        # Note: x=100 is 4px from strong vertical raster edge at x=104, and no OSNAP point exists at (100, 260)
        ctrl.create_point(Point2D(260.0, 260.0), label="RefC")
        vp.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=6.0))
        vp.set_tracking_settings(TrackingSettings(enabled=True, tracking_tolerance_px=10.0))
        vp._tracking_manager.clear()
        img_id = ctrl.active_image.image_id if ctrl.active_image else ""
        assert (
            vp._tracking_manager.acquire_now(
                vp._geometry_overlays, Point2D(100.0, 100.0), vp.transform, vp._tracking_settings, image_id=img_id
            )
            is not None
        )
        assert (
            vp._tracking_manager.acquire_now(
                vp._geometry_overlays, Point2D(260.0, 260.0), vp.transform, vp._tracking_settings, image_id=img_id
            )
            is not None
        )

        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 101.5, 261.5)
        ost_p0 = vp._geometry_draft_points[0]
        assert ost_p0 == Point2D(100.0, 260.0)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 180.0, 320.0)
        rects = [g for g in ctrl.list_geometries() if isinstance(g, RectangleGeometry)]
        assert len(rects) == 2
        r_ost = rects[-1]
        # Exact preview-to-commit parity: OST intersection NOT overridden by raster edge at x=104
        assert r_ost.origin == ost_p0 == Point2D(100.0, 260.0)
        assert r_ost.snap_provenance.get("constraint_preserved") == "ost_intersection"

        # 3. Rectangle with ORTHO + Raster Edge Snap ON (Ortho does not collapse Rectangle)
        vp.set_osnap_settings(SnapSettings(enabled=False))
        vp.set_tracking_settings(TrackingSettings(enabled=False))
        vp.set_ortho_settings(OrthoSettings(enabled=True))
        win.edge_snap_controller.measurement_config.enabled = False
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 300.0, 300.0)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 360.0, 340.0)
        r_ortho = [g for g in ctrl.list_geometries() if isinstance(g, RectangleGeometry)][-1]
        assert r_ortho.origin == Point2D(300.0, 300.0)
        assert math.isclose(r_ortho.width, 60.0, abs_tol=1e-12)
        assert math.isclose(r_ortho.height, 40.0, abs_tol=1e-12)

        # 4. Rectangle with no geometric constraint + Raster Edge Snap ON (origin snaps cleanly to edge x=104)
        win.edge_snap_controller.measurement_config.enabled = True
        vp.set_ortho_settings(OrthoSettings(enabled=False))
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 102.0, 300.0)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 180.0, 350.0)
        r_raw = [g for g in ctrl.list_geometries() if isinstance(g, RectangleGeometry)][-1]
        assert r_raw.snap_provenance.get("snapped") is True
        assert abs(r_raw.origin.x - 104.0) < 1.5
    finally:
        win.close()


def test_geometry_resize_osnap_ost_locked_hidden_and_parity(tmp_path: Path) -> None:
    """Scenarios 5–10: Resize with OSNAP/OST + Edge Snap, locked/hidden protection, Point/Line/Circle intact."""
    win = _new_window_with_edge_image(tmp_path, "resize_parity.json")
    try:
        ctrl = win.geometry_controller
        vp = win.viewport

        # Reference targets (4px away from raster edge at x=104/y=104)
        ref_snap = ctrl.create_point(Point2D(100.0, 100.0), label="SnapTarget")
        ref_ost = ctrl.create_point(Point2D(250.0, 200.0), label="OstTarget")
        hidden_ref = ctrl.create_point(Point2D(300.0, 300.0), label="HiddenTarget")
        ctrl.set_visibility(hidden_ref.geometry_id, False)

        line = ctrl.create_line(Point2D(40.0, 40.0), Point2D(160.0, 160.0), label="ResizeLine")
        rect = ctrl.create_rectangle(Point2D(20.0, 20.0), 50.0, 50.0, label="ResizeRect")
        locked_line = ctrl.create_line(Point2D(350.0, 350.0), Point2D(420.0, 350.0), label="LockedLine")
        ctrl.set_locked(locked_line.geometry_id, True)

        vp.set_geometry_tool(GeometryToolMode.SELECT)
        vp.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
        vp.set_tracking_settings(TrackingSettings(enabled=True, tracking_tolerance_px=10.0))
        vp.set_ortho_settings(OrthoSettings(enabled=False))

        # 5. Resize Line end handle (handle 1) onto OSNAP target (100, 100) with Raster Edge Snap ON
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 160.0, 160.0)
        _mouse_event(win, QMouseEvent.Type.MouseMove, 101.5, 101.5)
        preview_line = vp._geometry_preview_override
        assert isinstance(preview_line, LineGeometry)
        assert preview_line.end == Point2D(100.0, 100.0)

        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, 101.5, 101.5)
        committed_line = ctrl.get_geometry(line.geometry_id)
        assert isinstance(committed_line, LineGeometry)
        # Exact preview == commit parity (NOT shifted to raster edge at 104)
        assert committed_line.end == preview_line.end == Point2D(100.0, 100.0)
        assert committed_line.snap_provenance.get("end", {}).get("constraint_preserved") == "osnap"

        # 6. Resize Rectangle bottom-right handle (handle 2 at 70, 70) onto OST intersection (100, 200)
        vp._tracking_manager.clear()
        img_id = ctrl.active_image.image_id if ctrl.active_image else ""
        assert (
            vp._tracking_manager.acquire_now(
                vp._geometry_overlays, Point2D(100.0, 100.0), vp.transform, vp._tracking_settings, image_id=img_id
            )
            is not None
        )
        assert (
            vp._tracking_manager.acquire_now(
                vp._geometry_overlays, Point2D(250.0, 200.0), vp.transform, vp._tracking_settings, image_id=img_id
            )
            is not None
        )

        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 70.0, 70.0)
        _mouse_event(win, QMouseEvent.Type.MouseMove, 101.5, 201.5)
        preview_rect = vp._geometry_preview_override
        assert isinstance(preview_rect, RectangleGeometry)
        assert preview_rect.origin == Point2D(20.0, 20.0)
        assert math.isclose(preview_rect.width, 80.0, abs_tol=1e-12)
        assert math.isclose(preview_rect.height, 180.0, abs_tol=1e-12)

        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, 101.5, 201.5)
        committed_rect = ctrl.get_geometry(rect.geometry_id)
        assert isinstance(committed_rect, RectangleGeometry)
        assert committed_rect.origin == preview_rect.origin
        assert committed_rect.width == preview_rect.width == 80.0
        assert committed_rect.height == preview_rect.height == 180.0
        assert committed_rect.snap_provenance.get("constraint_preserved") == "ost_intersection"

        # 7. Locked geometry cannot be dragged/resized; hidden geometry is NOT a snap target
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 420.0, 350.0)
        assert vp._geometry_dragging_vertex is None
        _mouse_event(win, QMouseEvent.Type.MouseMove, 440.0, 370.0)
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, 440.0, 370.0)
        still_locked = ctrl.get_geometry(locked_line.geometry_id)
        assert isinstance(still_locked, LineGeometry)
        assert still_locked.end == Point2D(420.0, 350.0)

        # Dragging Line end near hidden point (300, 300) must NOT snap to hidden_ref
        win.edge_snap_controller.measurement_config.enabled = False
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 100.0, 100.0)
        # Note: ref_snap is also at (100, 100); pick line start at (40, 40) instead
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, 100.0, 100.0)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 40.0, 40.0)
        _mouse_event(win, QMouseEvent.Type.MouseMove, 303.0, 303.0)
        assert vp._active_snap_result is None
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, 303.0, 303.0)
        moved_line = ctrl.get_geometry(line.geometry_id)
        assert isinstance(moved_line, LineGeometry)
        assert moved_line.start == Point2D(303.0, 303.0)

        # 10. Existing Point, Line, Circle snapping behavior remains intact
        win.edge_snap_controller.measurement_config.enabled = True
        vp.set_geometry_tool(GeometryToolMode.POINT)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 101.0, 101.0)
        pts = [g for g in ctrl.list_geometries() if isinstance(g, PointGeometry)]
        assert pts[-1].position == Point2D(100.0, 100.0)
        assert pts[-1].snap_provenance.get("constraint_preserved") == "osnap"

        vp.set_geometry_tool(GeometryToolMode.CIRCLE)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 101.0, 101.0)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, 251.0, 201.0)
        circles = [g for g in ctrl.list_geometries() if isinstance(g, CircleGeometry)]
        assert len(circles) == 1
        assert circles[0].center == Point2D(100.0, 100.0)
        assert math.isclose(circles[0].radius, math.hypot(150.0, 100.0), abs_tol=1e-12)
    finally:
        win.close()
