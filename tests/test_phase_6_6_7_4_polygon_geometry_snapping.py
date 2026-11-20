"""Phase 6.6.7.4 tests: POLYGON geometry-aware snapping."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType
from core.drafting_assistance import (
    MeasurementPointAcquisitionMethod,
    OrthoSettings,
    SnapMode,
    SnapSettings,
    TrackingSettings,
    deserialize_measurement_geometry_references,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_window(tmp_path: Path, *, with_vertical_edge_at_x: int | None = None) -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "settings.json")
    win = MainWindow(config_manager=cfg)
    win.resize(1200, 800)
    win.viewport.resize(600, 400)
    win.show()

    img = np.zeros((400, 600, 3), dtype=np.uint8)
    if with_vertical_edge_at_x is not None:
        img[:, with_vertical_edge_at_x:] = 220
    meta = ImageMetadata(
        image_id="IMG-6674-MAIN",
        width=600,
        height=400,
        filename="phase6674.png",
    )
    win.image_manager._active_image = img  # noqa: SLF001
    win.image_manager._metadata = meta  # noqa: SLF001
    win.viewport.set_image(img, fit=True)
    win.geometry_controller.switch_active_image(meta, save_pending=False)
    win.viewport.set_active_tracking_image_id(meta.image_id)
    win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
    win.viewport.set_ortho_settings(OrthoSettings(enabled=False))
    win.viewport.set_tracking_settings(TrackingSettings(enabled=False))
    QApplication.processEvents()
    return win


def _vp_point(win: MainWindow, img_x: float, img_y: float) -> QPointF:
    vp = win.viewport.transform.image_to_viewport(img_x, img_y)
    return QPointF(vp.x, vp.y)


def _mouse_event(
    win: MainWindow,
    etype: QEvent.Type,
    pos: QPointF,
    *,
    button: Qt.MouseButton = Qt.MouseButton.LeftButton,
    buttons: Qt.MouseButton = Qt.MouseButton.LeftButton,
) -> None:
    ev = QMouseEvent(etype, pos, pos, button, buttons, Qt.KeyboardModifier.NoModifier)
    if etype == QEvent.Type.MouseButtonPress:
        win.viewport.mousePressEvent(ev)
    elif etype == QEvent.Type.MouseMove:
        win.viewport.mouseMoveEvent(ev)
    elif etype == QEvent.Type.MouseButtonRelease:
        win.viewport.mouseReleaseEvent(ev)
    elif etype == QEvent.Type.MouseButtonDblClick:
        win.viewport.mouseDoubleClickEvent(ev)
    QApplication.processEvents()


def _move(win: MainWindow, img_x: float, img_y: float) -> None:
    _mouse_event(win, QEvent.Type.MouseMove, _vp_point(win, img_x, img_y), buttons=Qt.MouseButton.NoButton)


def _click(
    win: MainWindow,
    img_x: float,
    img_y: float,
    *,
    button: Qt.MouseButton = Qt.MouseButton.LeftButton,
) -> None:
    pt = _vp_point(win, img_x, img_y)
    _mouse_event(win, QEvent.Type.MouseMove, pt, buttons=Qt.MouseButton.NoButton)
    _mouse_event(win, QEvent.Type.MouseButtonPress, pt, button=button, buttons=button)
    _mouse_event(win, QEvent.Type.MouseButtonRelease, pt, button=button, buttons=Qt.MouseButton.NoButton)


def _dblclick(win: MainWindow, img_x: float, img_y: float) -> None:
    pt = _vp_point(win, img_x, img_y)
    _mouse_event(win, QEvent.Type.MouseButtonPress, pt)
    _mouse_event(win, QEvent.Type.MouseButtonRelease, pt, buttons=Qt.MouseButton.NoButton)
    _mouse_event(win, QEvent.Type.MouseButtonDblClick, pt)
    _mouse_event(win, QEvent.Type.MouseButtonRelease, pt, buttons=Qt.MouseButton.NoButton)


def _press_key(win: MainWindow, key: Qt.Key) -> None:
    ev = QKeyEvent(QKeyEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
    win.viewport.keyPressEvent(ev)
    QApplication.processEvents()


def _acquire_ost_ref(win: MainWindow, img_x: float, img_y: float) -> None:
    win.viewport.set_tracking_settings(TrackingSettings(enabled=True, dwell_ms=0))
    _move(win, img_x, img_y)
    _move(win, img_x, img_y)
    QApplication.processEvents()


def _set_only_snap_mode(win: MainWindow, mode: SnapMode) -> None:
    modes = {m: (m == mode) for m in SnapMode}
    win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0, enabled_modes=modes))


# ---------------------------------------------------------------------------
# A & B. Snap Eligibility, 10-Vertex Mapping & Closing Segment Integrity
# ---------------------------------------------------------------------------


def test_polygon_all_eight_snap_modes_and_freehand_remains_excluded(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        win.measurement_controller.select_tool(MeasurementToolType.FREEHAND_AREA)
        assert win.viewport._is_measurement_snap_tool() is False  # noqa: SLF001

        win.measurement_controller.select_tool(MeasurementToolType.POLYGON)
        assert win.viewport._is_measurement_snap_tool() is True  # noqa: SLF001

        l1 = win.geometry_controller.create_line(Point2D(100.0, 100.0), Point2D(200.0, 100.0), label="L1")
        l2 = win.geometry_controller.create_line(Point2D(150.0, 50.0), Point2D(150.0, 150.0), label="L2")
        c1 = win.geometry_controller.create_circle(Point2D(300.0, 200.0), 40.0, label="C1")
        l_vert = win.geometry_controller.create_line(Point2D(400.0, 50.0), Point2D(400.0, 350.0), label="L_vert")
        l_bot = win.geometry_controller.create_line(Point2D(300.0, 300.0), Point2D(500.0, 300.0), label="L_bot")
        hidden_pt = win.geometry_controller.create_point(Point2D(101.0, 101.0), label="Hidden")
        win.geometry_controller.set_visibility(hidden_pt.geometry_id, False)

        # V0 excludes PERPENDICULAR & TANGENT
        _set_only_snap_mode(win, SnapMode.PERPENDICULAR)
        _r, prov_perp0 = win.viewport._resolve_measurement_constraints(Point2D(400.0, 100.0))  # noqa: SLF001
        assert prov_perp0 is None
        _set_only_snap_mode(win, SnapMode.TANGENT)
        _r, prov_tan0 = win.viewport._resolve_measurement_constraints(Point2D(300.0, 160.0))  # noqa: SLF001
        assert prov_tan0 is None

        # V0..V7 exercising all 8 snap modes
        _set_only_snap_mode(win, SnapMode.ENDPOINT)
        _click(win, 101.0, 101.0)
        _set_only_snap_mode(win, SnapMode.INTERSECTION)
        _click(win, 150.5, 100.5)
        _set_only_snap_mode(win, SnapMode.CENTER)
        _click(win, 301.0, 199.0)
        _set_only_snap_mode(win, SnapMode.QUADRANT)
        _click(win, 339.0, 201.0)
        _set_only_snap_mode(win, SnapMode.NEAREST)
        _click(win, 401.0, 220.0)
        _set_only_snap_mode(win, SnapMode.PERPENDICULAR)
        _click(win, 401.0, 299.0)
        _set_only_snap_mode(win, SnapMode.TANGENT)
        _click(win, 281.0, 235.0)
        _set_only_snap_mode(win, SnapMode.MIDPOINT)
        _click(win, 401.0, 301.0)

        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert rec.measurement_type == MeasurementToolType.POLYGON
        assert len(rec.points) == 8
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        # Closing segment V7->V0 creates NO extra provenance entry
        assert len(prov) == 8
        assert [p.point_index for p in prov] == list(range(8))
        assert [p.snap_mode for p in prov] == [
            SnapMode.ENDPOINT,
            SnapMode.INTERSECTION,
            SnapMode.CENTER,
            SnapMode.QUADRANT,
            SnapMode.NEAREST,
            SnapMode.PERPENDICULAR,
            SnapMode.TANGENT,
            SnapMode.MIDPOINT,
        ]
        assert prov[0].source_geometry_id == l1.geometry_id
        assert prov[5].geometry_reference is not None
        assert prov[5].geometry_reference.snapshot.provenance["construction_reference_geometry_id"] == l_vert.geometry_id
        assert prov[6].geometry_reference is not None
        assert prov[6].geometry_reference.snapshot.provenance["construction_reference_geometry_id"] == l_bot.geometry_id
        assert l2 is not None and c1 is not None
    finally:
        win.close()


def test_polygon_ten_vertex_reference_mapping_and_final_vertex_references_v9(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        win.measurement_controller.select_tool(MeasurementToolType.POLYGON)
        # 10-gon vertices around (250, 200), radius 80
        angles = np.linspace(0.0, 2.0 * np.pi, 10, endpoint=False)
        pts = [Point2D(250.0 + 80.0 * float(np.cos(a)), 200.0 + 80.0 * float(np.sin(a))) for a in angles]
        geom_ids = [win.geometry_controller.create_point(p, label=f"V{i}").geometry_id for i, p in enumerate(pts)]

        for idx, pt in enumerate(pts):
            ref_pt, ref_idx = win.viewport._measurement_reference_point_and_index()  # noqa: SLF001
            if idx == 0:
                assert (ref_pt, ref_idx) == (None, None)
            else:
                assert ref_idx == idx - 1
                assert ref_pt is not None
                assert ref_pt.x == pytest.approx(pts[idx - 1].x, abs=1e-6)
                assert ref_pt.y == pytest.approx(pts[idx - 1].y, abs=1e-6)
            _click(win, pt.x, pt.y)

        # Final vertex V9 was acquired relative to V8 (not V0)
        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert len(prov) == 10
        assert [p.source_geometry_id for p in prov] == geom_ids
    finally:
        win.close()


# ---------------------------------------------------------------------------
# C, D & F. Constraint Priority, Mixed Provenance & Preview/Commit Parity
# ---------------------------------------------------------------------------


def test_polygon_constraint_priority_mixed_provenance_and_preview_parity(tmp_path: Path) -> None:
    win = _make_window(tmp_path, with_vertical_edge_at_x=255)
    try:
        p_osnap = win.geometry_controller.create_point(Point2D(250.0, 150.0), label="P_osnap")
        win.geometry_controller.create_point(Point2D(400.0, 240.0), label="P_ost_h")
        win.geometry_controller.create_point(Point2D(320.0, 320.0), label="P_ost_v")
        win.edge_snap_controller.measurement_config.enabled = True
        win.edge_snap_controller.measurement_config.auto_accept = True
        win.measurement_controller.select_tool(MeasurementToolType.POLYGON)

        # V0: RAW (100.25, 100.5)
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.edge_snap_controller.measurement_config.enabled = False
        _click(win, 100.25, 100.5)

        # V1: Explicit OSNAP (250, 150) beats OST/Ortho/EdgeSnap
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=True))
        win.edge_snap_controller.measurement_config.enabled = True
        _move(win, 252.0, 151.0)
        assert win.viewport._active_snap_result is not None  # noqa: SLF001
        assert win.viewport._active_snap_result.resolved_position == Point2D(250.0, 150.0)  # noqa: SLF001
        _click(win, 252.0, 151.0)

        # V2: Ortho horizontal from V1 (y=150) beats EdgeSnap & Raw
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        _click(win, 310.0, 158.0)

        # V3: OST intersection at (320, 240)
        win.viewport.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
        _acquire_ost_ref(win, 400.0, 240.0)
        _acquire_ost_ref(win, 320.0, 320.0)
        _click(win, 321.0, 241.0)

        # V4: Raster Edge Snap (OSNAP/Ortho/OST off) -> snaps to x=255
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))
        win.viewport.set_ortho_settings(OrthoSettings(enabled=False))
        win.viewport.set_tracking_settings(TrackingSettings(enabled=False))
        _click(win, 253.0, 260.0)

        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 1
        rec = win.measurement_engine.records[0]
        assert len(rec.points) == 5
        assert rec.points[0].x == pytest.approx(100.25, abs=1e-6)
        assert rec.points[0].y == pytest.approx(100.5, abs=1e-6)
        assert rec.points[1] == Point2D(250.0, 150.0)
        assert rec.points[2].y == pytest.approx(150.0, abs=1e-6)
        assert rec.points[3].x == pytest.approx(320.0, abs=1e-6)
        assert rec.points[3].y == pytest.approx(240.0, abs=1e-6)
        assert rec.points[4].x == pytest.approx(255.0, abs=1.5)

        prov = deserialize_measurement_geometry_references(rec.parameters["geometry_references"])
        assert [p.point_index for p in prov] == [0, 1, 2, 3, 4]
        assert [p.acquisition_method for p in prov] == [
            MeasurementPointAcquisitionMethod.RAW,
            MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE,
            MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT,
            MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT,
            MeasurementPointAcquisitionMethod.EDGE_SNAP,
        ]
        assert prov[1].source_geometry_id == p_osnap.geometry_id
        assert prov[2].geometry_reference is None
        assert prov[3].geometry_reference is None
        assert prov[4].geometry_reference is None
    finally:
        win.close()


# ---------------------------------------------------------------------------
# E & G. Winding Order, Self-Intersection, Validation & Completion Modes
# ---------------------------------------------------------------------------


def test_polygon_winding_order_self_intersection_validation_and_completion_modes(
    tmp_path: Path,
) -> None:
    win = _make_window(tmp_path)
    try:
        win.measurement_controller.select_tool(MeasurementToolType.POLYGON)
        win.viewport.set_osnap_settings(SnapSettings(enabled=False))

        # 1) Clockwise vs Counterclockwise 100x50 rectangle -> identical area & perimeter
        cw = [(100.0, 100.0), (200.0, 100.0), (200.0, 150.0), (100.0, 150.0)]
        ccw = [(100.0, 100.0), (100.0, 150.0), (200.0, 150.0), (200.0, 100.0)]
        for x, y in cw:
            _click(win, x, y)
        _press_key(win, Qt.Key.Key_Return)
        for x, y in ccw:
            _click(win, x, y)
        _dblclick(win, 200.0, 100.0)
        # Note: _dblclick clicks (200,100) again as duplicate consecutive vertex; let's use right-click for exact 4-pt CCW
        assert len(win.measurement_engine.records) == 2
        rec_cw = win.measurement_engine.records[0]
        rec_ccw = win.measurement_engine.records[1]
        assert rec_cw.pixel_value == pytest.approx(5000.0)
        assert rec_ccw.pixel_value == pytest.approx(5000.0)
        assert rec_cw.secondary_pixel_values["perimeter"] == pytest.approx(300.0)
        assert rec_ccw.secondary_pixel_values["perimeter"] == pytest.approx(300.0)

        # 2) Asymmetric self-intersecting bowtie preserved (existing Shoelace net-area behavior)
        for x, y in [(100.0, 100.0), (200.0, 200.0), (200.0, 100.0), (100.0, 150.0)]:
            _click(win, x, y)
        _click(win, 250.0, 250.0, button=Qt.MouseButton.RightButton)
        assert len(win.measurement_engine.records) == 3

        # 3) Collinear / insufficient distinct vertices rejected, then clean retry succeeds
        for x, y in [(100.0, 100.0), (200.0, 100.0), (300.0, 100.0)]:
            _click(win, x, y)
        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 3
        assert win.viewport._draft_points == []  # noqa: SLF001

        for x, y in [(100.0, 100.0), (200.0, 100.0), (150.0, 200.0)]:
            _click(win, x, y)
        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 4
    finally:
        win.close()
