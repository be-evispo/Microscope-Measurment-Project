"""Phase 6.6.7.2 tests: Shared Variable-Length Measurement Foundation."""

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
    MeasurementPointProvenance,
    OrthoSettings,
    SnapCandidate,
    SnapMode,
    SnapSettings,
    TrackingSettings,
    acquire_geometry_reference,
)
from core.geometry_overlay.geometry_models import GeometryType
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from ui.geometry_overlay_renderer import GeometryToolMode
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_window(tmp_path: Path) -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "settings.json")
    win = MainWindow(config_manager=cfg)
    win.resize(1200, 800)
    win.viewport.resize(600, 400)
    win.show()

    img = np.zeros((400, 600, 3), dtype=np.uint8)
    meta = ImageMetadata(
        image_id="IMG-6672-MAIN",
        width=600,
        height=400,
        filename="phase6672.png",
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


# ---------------------------------------------------------------------------
# 1. Scope Guard & Reference Mapping
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", [MeasurementToolType.POLYLINE, MeasurementToolType.POLYGON])
def test_scope_guard_snapping_still_disabled_and_variable_reference_mapping(
    tmp_path: Path, tool: MeasurementToolType
) -> None:
    win = _make_window(tmp_path)
    try:
        win.measurement_controller.select_tool(tool)
        assert win.viewport._measurement_reference_point_and_index() == (None, None)  # noqa: SLF001

        pts = [
            Point2D(100.0, 100.0),
            Point2D(200.0, 100.0),
            Point2D(200.0, 200.0),
            Point2D(100.0, 200.0),
            Point2D(50.0, 150.0),
        ]
        for idx, pt in enumerate(pts):
            _click(win, pt.x, pt.y)
            ref_pt, ref_idx = win.viewport._measurement_reference_point_and_index()  # noqa: SLF001
            assert ref_pt is not None
            assert ref_pt.x == pytest.approx(pt.x, abs=1e-6)
            assert ref_pt.y == pytest.approx(pt.y, abs=1e-6)
            assert ref_idx == idx

        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 1
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 2. Completion Lifecycle & Provenance Finalization
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", [MeasurementToolType.POLYLINE, MeasurementToolType.POLYGON])
def test_completion_lifecycle_provenance_capture_and_invalid_reference_rejection(
    tmp_path: Path, tool: MeasurementToolType
) -> None:
    win = _make_window(tmp_path)
    try:
        win.measurement_controller.select_tool(tool)
        pts = [Point2D(100.0, 100.0), Point2D(200.0, 100.0), Point2D(200.0, 200.0)]
        for idx, pt in enumerate(pts):
            _click(win, pt.x, pt.y)
            if len(win.viewport._measurement_draft_provenance) <= idx:  # noqa: SLF001
                win.viewport._measurement_draft_provenance.append(  # noqa: SLF001
                    MeasurementPointProvenance.from_raw(
                        point_index=idx,
                        raw_cursor_point=pt,
                        acquired_point=pt,
                        source_image_id="IMG-6672-MAIN",
                    )
                )

        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 1
        assert len(win.viewport.last_measurement_commit_provenance) == 3
        assert [p.point_index for p in win.viewport.last_measurement_commit_provenance] == [0, 1, 2]
        assert win.viewport._draft_points == []  # noqa: SLF001
        assert win.viewport._measurement_draft_provenance == []  # noqa: SLF001

        # Invalid pending geometry reference blocks completion and cleans state
        geom = win.geometry_controller.create_point(pts[1], label="P_ref")
        for idx, pt in enumerate(pts):
            _click(win, pt.x, pt.y)
            if idx == 1:
                acq_ref = acquire_geometry_reference(
                    SnapCandidate(
                        position=pt,
                        snap_mode=SnapMode.ENDPOINT,
                        geometry_id=geom.geometry_id,
                        distance_px=0.0,
                        source_geometry_type=GeometryType.POINT,
                    ),
                    [geom],
                    active_image_id="IMG-6672-MAIN",
                )
                prov_entry = MeasurementPointProvenance.from_geometry_reference(
                    point_index=idx,
                    raw_cursor_point=pt,
                    reference=acq_ref,
                )
                if len(win.viewport._measurement_draft_provenance) > idx:  # noqa: SLF001
                    win.viewport._measurement_draft_provenance[idx] = prov_entry  # noqa: SLF001
                else:
                    win.viewport._measurement_draft_provenance.append(prov_entry)  # noqa: SLF001
            elif len(win.viewport._measurement_draft_provenance) <= idx:  # noqa: SLF001
                win.viewport._measurement_draft_provenance.append(  # noqa: SLF001
                    MeasurementPointProvenance.from_raw(
                        point_index=idx,
                        raw_cursor_point=pt,
                        acquired_point=pt,
                        source_image_id="IMG-6672-MAIN",
                    )
                )

        # Delete source geometry -> _validate_pending_measurement_draft_references() fails
        win.geometry_controller.delete_geometry(geom.geometry_id)
        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 1
        assert win.viewport._draft_points == []  # noqa: SLF001
        assert win.viewport._measurement_draft_provenance == []  # noqa: SLF001
        assert win.viewport.last_measurement_commit_provenance == ()
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 3. Construction Validation (POLYLINE & POLYGON)
# ---------------------------------------------------------------------------


def test_polyline_construction_validation(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        win.measurement_controller.select_tool(MeasurementToolType.POLYLINE)

        # Insufficient points (1 vertex)
        _click(win, 100.0, 100.0)
        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 0
        assert win.viewport._draft_points == []  # noqa: SLF001

        # Zero-total-length rejected
        _click(win, 100.0, 100.0)
        _click(win, 100.0, 100.0)
        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 0
        assert win.viewport._draft_points == []  # noqa: SLF001

        # Valid 2-point construction
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 1
        assert win.measurement_engine.records[0].pixel_value == pytest.approx(100.0)

        # Duplicate consecutive vertices are not silently removed
        _click(win, 100.0, 100.0)
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 2
        assert len(win.measurement_engine.records[1].points) == 3

        # Self-intersecting polyline preserved
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 200.0)
        _click(win, 200.0, 100.0)
        _click(win, 100.0, 200.0)
        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 3
    finally:
        win.close()


def test_polygon_construction_validation(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        win.measurement_controller.select_tool(MeasurementToolType.POLYGON)

        # Insufficient points (2 vertices)
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 0

        # Fewer than 3 distinct vertices rejected
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _click(win, 200.0, 100.0)
        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 0

        # Zero-area collinear polygon rejected
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _click(win, 300.0, 100.0)
        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 0

        # Valid triangle
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _click(win, 100.0, 200.0)
        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 1
        assert win.measurement_engine.records[0].pixel_value == pytest.approx(5000.0)

        # Duplicate consecutive vertices preserved when >= 3 distinct & area > 0
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _click(win, 200.0, 100.0)
        _click(win, 100.0, 200.0)
        _press_key(win, Qt.Key.Key_Return)
        assert len(win.measurement_engine.records) == 2
        assert len(win.measurement_engine.records[1].points) == 4
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 4. Right-Click Completion vs. OST Conflict & Lifecycle Isolation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", [MeasurementToolType.POLYLINE, MeasurementToolType.POLYGON])
def test_right_click_completes_multipoint_draft_with_active_ost_and_cleans_up(
    tmp_path: Path, tool: MeasurementToolType
) -> None:
    win = _make_window(tmp_path)
    try:
        pt_geom = win.geometry_controller.create_point(Point2D(300.0, 300.0), label="OST_Ref")
        win.measurement_controller.select_tool(tool)

        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _click(win, 200.0, 200.0)

        # Simulate active OST tracking reference & dwell timer during multi-point draft
        win.viewport.set_tracking_settings(TrackingSettings(enabled=True, dwell_ms=100))
        win.viewport._tracking_manager.acquire_now(  # noqa: SLF001
            [pt_geom],
            Point2D(300.0, 300.0),
            win.viewport.transform,
            win.viewport.tracking_settings,
        )
        win.viewport._ost_dwell_timer.start(500)  # noqa: SLF001
        assert len(win.viewport.tracking_manager.references) == 1

        # Right-click must complete the draft (NOT cancel it!) and clean OST state
        _click(win, 250.0, 250.0, button=Qt.MouseButton.RightButton)
        assert len(win.measurement_engine.records) == 1
        assert win.viewport.tracking_manager.references == ()
        assert not win.viewport._ost_dwell_timer.isActive()  # noqa: SLF001
        assert win.viewport._draft_points == []  # noqa: SLF001
    finally:
        win.close()


def test_right_click_preserves_geometry_drag_and_non_multipoint_cancel_and_dblclick(
    tmp_path: Path,
) -> None:
    win = _make_window(tmp_path)
    try:
        # 1) Double-click completes POLYGON
        win.measurement_controller.select_tool(MeasurementToolType.POLYGON)
        _click(win, 100.0, 100.0)
        _click(win, 200.0, 100.0)
        _dblclick(win, 150.0, 200.0)
        assert len(win.measurement_engine.records) == 1

        # 2) Right-click on DISTANCE still cancels draft
        win.measurement_controller.select_tool(MeasurementToolType.DISTANCE)
        _click(win, 100.0, 100.0)
        assert len(win.viewport._draft_points) == 1  # noqa: SLF001
        _click(win, 150.0, 150.0, button=Qt.MouseButton.RightButton)
        assert win.viewport._draft_points == []  # noqa: SLF001
        assert len(win.measurement_engine.records) == 1

        # 3) Right-click during geometry overlay draft still cancels geometry interaction
        win.viewport.set_geometry_tool(GeometryToolMode.LINE)
        _click(win, 100.0, 100.0)
        assert len(win.viewport._geometry_draft_points) == 1  # noqa: SLF001
        _click(win, 150.0, 150.0, button=Qt.MouseButton.RightButton)
        assert win.viewport._geometry_draft_points == []  # noqa: SLF001

        # 4) Escape, tool switch, image switch clear multi-point draft cleanly
        win.viewport.set_geometry_tool(GeometryToolMode.NONE)
        win.measurement_controller.select_tool(MeasurementToolType.POLYLINE)
        _click(win, 100.0, 100.0)
        _press_key(win, Qt.Key.Key_Escape)
        assert win.viewport._draft_points == []  # noqa: SLF001

        _click(win, 100.0, 100.0)
        win.measurement_controller.select_tool(MeasurementToolType.POLYGON)
        assert win.viewport._draft_points == []  # noqa: SLF001

        _click(win, 100.0, 100.0)
        win.viewport.set_active_tracking_image_id("IMG-OTHER")
        assert win.viewport._draft_points == []  # noqa: SLF001
    finally:
        win.close()
