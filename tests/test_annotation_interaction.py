"""Tests for Phase 5C.4.5: Annotation Selection, Placement, Hit-Testing, Inspector & Persistence."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from core.geometry_overlay import (
    AnnotationArc,
    AnnotationArcRole,
    AnnotationGeometryStatus,
    AnnotationHitKind,
    AnnotationHitTarget,
    AnnotationHitTester,
    AnnotationPoint,
    AnnotationSegment,
    AnnotationSegmentRole,
    GeneratedAnnotationGeometry,
    GeometryDimensionType,
    PointGeometry,
)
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
    meta = ImageMetadata(width=600, height=400, filename="sample.png")
    win.viewport.set_image(img, fit=True)
    win.geometry_controller.switch_active_image(meta)
    win.viewport.set_geometry_tool(GeometryToolMode.SELECT)
    QApplication.processEvents()
    return win


def _vp_point(win: MainWindow, img_x: float, img_y: float) -> QPointF:
    vp = win.viewport.transform.image_to_viewport(img_x, img_y)
    return QPointF(vp.x, vp.y)


def _mouse_event(
    win: MainWindow,
    etype: QMouseEvent.Type,
    pos: QPointF,
    *,
    button: Qt.MouseButton = Qt.MouseButton.LeftButton,
    buttons: Qt.MouseButton = Qt.MouseButton.LeftButton,
    modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
) -> None:
    ev = QMouseEvent(etype, pos, pos, button, buttons, modifiers)
    if etype == QMouseEvent.Type.MouseButtonPress:
        win.viewport.mousePressEvent(ev)
    elif etype == QMouseEvent.Type.MouseMove:
        win.viewport.mouseMoveEvent(ev)
    elif etype == QMouseEvent.Type.MouseButtonRelease:
        win.viewport.mouseReleaseEvent(ev)
    QApplication.processEvents()


def _key_press(win: MainWindow, key: Qt.Key) -> None:
    ev = QKeyEvent(QKeyEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
    win.viewport.keyPressEvent(ev)
    QApplication.processEvents()


def _setup_two_points_and_dimension(win: MainWindow) -> tuple[str, str, str, str]:
    p1 = win.geometry_controller.create_point(Point2D(100.0, 150.0), label="P1")
    p2 = win.geometry_controller.create_point(Point2D(300.0, 150.0), label="P2")
    defn = win.geometry_controller.create_dimension_definition(
        GeometryDimensionType.POINT_TO_POINT_DISTANCE,
        (p1.geometry_id, p2.geometry_id),
        label="Span",
    )
    anns = win.geometry_controller.list_annotations()
    assert len(anns) == 1
    return p1.geometry_id, p2.geometry_id, defn.definition_id, anns[0].annotation_id


# ---------------------------------------------------------------------------
# 1. Pure Hit-Testing Tests (AnnotationHitTester)
# ---------------------------------------------------------------------------


def test_hit_tester_prioritizes_label_over_graphics_and_handles_arcs() -> None:
    gen = GeneratedAnnotationGeometry(
        definition_id="def-1",
        annotation_id="ann-1",
        dimension_type=GeometryDimensionType.LINE_TO_LINE_ANGLE,
        status=AnnotationGeometryStatus.VALID,
        segments=(
            AnnotationSegment(
                AnnotationPoint(50.0, 100.0),
                AnnotationPoint(250.0, 100.0),
                AnnotationSegmentRole.DIMENSION_LINE,
            ),
        ),
        arcs=(
            AnnotationArc(
                center=AnnotationPoint(150.0, 200.0),
                radius=40.0,
                start_angle_deg=0.0,
                end_angle_deg=90.0,
                clockwise=False,
                role=AnnotationArcRole.ANGLE_ARC,
            ),
        ),
        text_anchor=AnnotationPoint(150.0, 100.0),
    )
    target = AnnotationHitTarget(generated=gen, label_text="200.0 px")

    # Click directly on text anchor (overlapping dimension line) -> TEXT_LABEL wins
    hit_text = AnnotationHitTester.hit_test(Point2D(150.0, 100.0), [target], zoom=1.0)
    assert hit_text is not None
    assert hit_text.annotation_id == "ann-1"
    assert hit_text.hit_kind == AnnotationHitKind.TEXT_LABEL

    # Click on line away from label -> GRAPHICS
    hit_line = AnnotationHitTester.hit_test(Point2D(60.0, 103.0), [target], zoom=1.0)
    assert hit_line is not None
    assert hit_line.hit_kind == AnnotationHitKind.GRAPHICS

    # Click on arc at 45 deg (screen +Y down, so y = cy + r*sin(45)) -> GRAPHICS
    arc_x = 150.0 + 40.0 * np.cos(np.deg2rad(45.0))
    arc_y = 200.0 + 40.0 * np.sin(np.deg2rad(45.0))
    hit_arc = AnnotationHitTester.hit_test(Point2D(float(arc_x), float(arc_y)), [target], zoom=1.0)
    assert hit_arc is not None
    assert hit_arc.hit_kind == AnnotationHitKind.GRAPHICS

    # Hidden annotation is never hit
    hidden_target = AnnotationHitTarget(generated=gen, annotation_visible=False, label_text="200.0 px")
    assert AnnotationHitTester.hit_test(Point2D(150.0, 100.0), [hidden_target], zoom=1.0) is None


def test_hit_tester_zoom_invariant_tolerance() -> None:
    gen = GeneratedAnnotationGeometry(
        definition_id="def-1",
        annotation_id="ann-1",
        dimension_type=GeometryDimensionType.POINT_TO_POINT_DISTANCE,
        status=AnnotationGeometryStatus.VALID,
        segments=(
            AnnotationSegment(
                AnnotationPoint(0.0, 100.0),
                AnnotationPoint(200.0, 100.0),
                AnnotationSegmentRole.DIMENSION_LINE,
            ),
        ),
        text_anchor=AnnotationPoint(100.0, 50.0),
    )
    target = AnnotationHitTarget(generated=gen, label_text="200")

    # 10 image px away from line: at zoom=0.5 that's 5 vp px (<= 8 vp px tolerance -> hit)
    assert (
        AnnotationHitTester.hit_test(Point2D(20.0, 110.0), [target], zoom=0.5, tolerance_px=8.0)
        is not None
    )
    # At zoom=4.0, 10 image px away is 40 vp px (> 8 vp px tolerance -> miss)
    assert (
        AnnotationHitTester.hit_test(Point2D(20.0, 110.0), [target], zoom=4.0, tolerance_px=8.0)
        is None
    )


# ---------------------------------------------------------------------------
# 2. Selection & Viewport Hit Priority
# ---------------------------------------------------------------------------


def test_annotation_selection_lifecycle_and_independence(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        p1_id, p2_id, def_id, ann_id = _setup_two_points_and_dimension(win)

        # Select geometry first; annotation selection stays None
        win.geometry_controller.select_geometry(p1_id)
        assert win.geometry_controller.selected_ids == [p1_id]
        assert win.geometry_controller.selected_annotation_id is None

        # Select annotation; geometry selection remains intact and independent
        assert win.geometry_controller.select_annotation(ann_id) is True
        assert win.geometry_controller.selected_annotation_id == ann_id
        assert win.geometry_controller.selected_ids == [p1_id]

        # Deleting definition clears selected_annotation_id
        win.geometry_controller.delete_dimension_definition(def_id)
        assert win.geometry_controller.selected_annotation_id is None

        # Undo restores definition/annotation; re-select then switch image clears it
        win.geometry_controller.undo()
        anns = win.geometry_controller.list_annotations()
        assert len(anns) == 1
        win.geometry_controller.select_annotation(anns[0].annotation_id)
        assert win.geometry_controller.selected_annotation_id == anns[0].annotation_id

        img2 = np.zeros((300, 400, 3), dtype=np.uint8)
        win.viewport.set_image(img2, fit=True)
        win.geometry_controller.switch_active_image(
            ImageMetadata(width=400, height=300, filename="other.png")
        )
        assert win.geometry_controller.selected_annotation_id is None
    finally:
        win.close()


def test_viewport_priority_handle_over_annotation_over_body_and_ctrl_multiselect(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        p1_id, p2_id, _def_id, ann_id = _setup_two_points_and_dimension(win)
        # Create a line whose body crosses the annotation line at (200, 150)
        line = win.geometry_controller.create_line(Point2D(200.0, 50.0), Point2D(200.0, 250.0), label="L1")

        # Click at (160, 150) where annotation dimension line is, away from text anchor
        gen = win.geometry_controller.generate_annotation_geometries()[0]
        assert gen.text_anchor is not None
        # Click on text anchor -> selects annotation, does NOT clear/overwrite with geometry
        vp_text = _vp_point(win, gen.text_anchor.x, gen.text_anchor.y)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, vp_text)
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, vp_text)
        assert win.geometry_controller.selected_annotation_id == ann_id

        # Select line so its endpoint handle at (200, 50) is active, move annotation over (200, 50)
        win.geometry_controller.select_geometry(line.geometry_id)
        # Verify Ctrl+Click multi-selection on P1 and P2 still works
        vp_p1 = _vp_point(win, 100.0, 150.0)
        vp_p2 = _vp_point(win, 300.0, 150.0)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, vp_p1)
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, vp_p1)
        _mouse_event(
            win,
            QMouseEvent.Type.MouseButtonPress,
            vp_p2,
            modifiers=Qt.KeyboardModifier.ControlModifier,
        )
        _mouse_event(
            win,
            QMouseEvent.Type.MouseButtonRelease,
            vp_p2,
            modifiers=Qt.KeyboardModifier.ControlModifier,
        )
        assert set(win.geometry_controller.selected_ids) == {p1_id, p2_id}

        # Verify vertex handle priority over annotation graphics:
        # L1 is selected and has an endpoint handle at (200, 50).
        # Move annotation line to y=50 (offset_y=-100.0 from y=150) and move text label away (text_offset_x=150.0).
        win.geometry_controller.update_annotation(
            ann_id, offset_x=0.0, offset_y=-100.0, text_offset_x=150.0
        )
        win.geometry_controller.select_geometry(line.geometry_id)
        win.geometry_controller.select_annotation(None)
        vp_handle = _vp_point(win, 200.0, 50.0)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, vp_handle)
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, vp_handle)
        assert win.geometry_controller.selected_annotation_id is None
        assert win.geometry_controller.selected_ids == [line.geometry_id]
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 3. Dragging, Cancellation, Locked Rejection & Undo/Redo
# ---------------------------------------------------------------------------


def test_annotation_drag_graphics_vs_text_cancel_and_lock(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        _p1, _p2, _def_id, ann_id = _setup_two_points_and_dimension(win)
        gen = win.geometry_controller.generate_annotation_geometries()[0]
        assert gen.text_anchor is not None

        # 1) Drag text label independently -> changes text_offset_x/y, keeps offset_x/y = 0
        start_vp = _vp_point(win, gen.text_anchor.x, gen.text_anchor.y)
        end_vp = _vp_point(win, gen.text_anchor.x + 30.0, gen.text_anchor.y - 20.0)
        undo_before = len(win.geometry_controller.manager._undo_stack)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, start_vp)
        _mouse_event(win, QMouseEvent.Type.MouseMove, end_vp)
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, end_vp)

        ann = win.geometry_controller.list_annotations()[0]
        assert ann.offset_x == pytest.approx(0.0)
        assert ann.offset_y == pytest.approx(-20.0)
        assert ann.text_offset_x == pytest.approx(30.0, abs=1.5)
        assert ann.text_offset_y == pytest.approx(-28.0, abs=1.5)
        assert len(win.geometry_controller.manager._undo_stack) == undo_before + 1

        # 2) Drag graphics -> changes offset_x/y
        gen2 = win.geometry_controller.generate_annotation_geometries()[0]
        dim_seg = next(s for s in gen2.segments if s.role == AnnotationSegmentRole.DIMENSION_LINE)
        line_mid = Point2D(130.0, dim_seg.start.y)
        g_start = _vp_point(win, line_mid.x, line_mid.y)
        g_end = _vp_point(win, line_mid.x + 10.0, line_mid.y + 25.0)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, g_start)
        _mouse_event(win, QMouseEvent.Type.MouseMove, g_end)
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, g_end)
        ann = win.geometry_controller.list_annotations()[0]
        assert ann.offset_x == pytest.approx(10.0, abs=1.5)
        assert ann.offset_y == pytest.approx(5.0, abs=1.5)

        # 3) Escape cancels drag without committing
        gen3 = win.geometry_controller.generate_annotation_geometries()[0]
        assert gen3.text_anchor is not None
        c_start = _vp_point(win, gen3.text_anchor.x, gen3.text_anchor.y)
        c_mid = _vp_point(win, gen3.text_anchor.x + 50.0, gen3.text_anchor.y + 50.0)
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, c_start)
        _mouse_event(win, QMouseEvent.Type.MouseMove, c_mid)
        _key_press(win, Qt.Key.Key_Escape)
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, c_mid)
        ann_after_esc = win.geometry_controller.list_annotations()[0]
        assert ann_after_esc.text_offset_x == pytest.approx(ann.text_offset_x)
        assert ann_after_esc.text_offset_y == pytest.approx(ann.text_offset_y)

        # 4) Right-click cancels drag without committing
        _mouse_event(win, QMouseEvent.Type.MouseButtonPress, c_start)
        _mouse_event(win, QMouseEvent.Type.MouseMove, c_mid)
        _mouse_event(
            win,
            QMouseEvent.Type.MouseButtonPress,
            c_mid,
            button=Qt.MouseButton.RightButton,
            buttons=Qt.MouseButton.LeftButton | Qt.MouseButton.RightButton,
        )
        _mouse_event(win, QMouseEvent.Type.MouseButtonRelease, c_mid)
        ann_after_rc = win.geometry_controller.list_annotations()[0]
        assert ann_after_rc.text_offset_x == pytest.approx(ann.text_offset_x)

        # 5) Zero-delta drag creates no undo snapshot
        snap_count = len(win.geometry_controller.manager._undo_stack)
        win.geometry_controller.displace_annotation(ann_id, AnnotationHitKind.GRAPHICS.value, 0.0, 0.0)
        assert len(win.geometry_controller.manager._undo_stack) == snap_count

        # 6) Locked annotation rejects drag displacement
        win.geometry_controller.update_annotation(ann_id, locked=True)
        with pytest.raises(ValueError):
            win.geometry_controller.displace_annotation(
                ann_id, AnnotationHitKind.GRAPHICS.value, 15.0, 15.0
            )
    finally:
        win.close()


def test_annotation_undo_redo_and_reset(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        _p1, _p2, _def_id, ann_id = _setup_two_points_and_dimension(win)
        win.geometry_controller.displace_annotation(
            ann_id, AnnotationHitKind.GRAPHICS.value, 12.0, -18.0
        )
        win.geometry_controller.update_annotation(ann_id, leader_angle_deg=45.0)
        ann = win.geometry_controller.list_annotations()[0]
        assert ann.offset_x == pytest.approx(12.0)
        assert ann.offset_y == pytest.approx(-38.0)
        assert ann.leader_angle_deg == pytest.approx(45.0)

        win.geometry_controller.reset_annotation_placement(ann_id)
        ann_reset = win.geometry_controller.list_annotations()[0]
        assert ann_reset.offset_x == pytest.approx(0.0)
        assert ann_reset.offset_y == pytest.approx(-20.0)
        assert ann_reset.leader_angle_deg is None

        # Undo reset -> restores displaced placement & angle
        win.geometry_controller.undo()
        ann_undo = win.geometry_controller.list_annotations()[0]
        assert ann_undo.offset_x == pytest.approx(12.0)
        assert ann_undo.offset_y == pytest.approx(-38.0)
        assert ann_undo.leader_angle_deg == pytest.approx(45.0)

        # Redo reset
        win.geometry_controller.redo()
        ann_redo = win.geometry_controller.list_annotations()[0]
        assert ann_redo.offset_x == pytest.approx(0.0)
        assert ann_redo.offset_y == pytest.approx(-20.0)
        assert ann_redo.leader_angle_deg is None
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 4. Geometry Inspector Integration
# ---------------------------------------------------------------------------


def test_inspector_annotation_properties_edits_lock_and_noop(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        _p1, _p2, _def_id, ann_id = _setup_two_points_and_dimension(win)
        insp = win.geometry_inspector

        assert insp.grp_annotation.isVisibleTo(insp) is False

        win.geometry_controller.select_annotation(ann_id)
        QApplication.processEvents()
        assert insp.grp_annotation.isVisibleTo(insp) is True
        assert insp.lbl_ann_id.text() == ann_id
        assert insp.txt_ann_dim_label.text() == "Span"

        # Numeric edits update controller
        insp.spn_ann_ox.setValue(22.5)
        insp.spn_ann_tox.setValue(-14.0)
        insp.spn_ann_angle.setValue(30.0)
        QApplication.processEvents()
        ann = win.geometry_controller.list_annotations()[0]
        assert ann.offset_x == pytest.approx(22.5)
        assert ann.text_offset_x == pytest.approx(-14.0)
        assert ann.leader_angle_deg == pytest.approx(30.0)

        # No-op refresh creates no undo snapshot
        snap_count = len(win.geometry_controller.manager._undo_stack)
        insp.refresh_annotation(ann, win.geometry_controller.manager.get_dimension_definition(ann.definition_id))
        assert len(win.geometry_controller.manager._undo_stack) == snap_count

        # Locking disables placement spinboxes & reset, while visibility remains editable
        insp.chk_ann_locked.setChecked(True)
        QApplication.processEvents()
        assert insp.spn_ann_ox.isEnabled() is False
        assert insp.spn_ann_oy.isEnabled() is False
        assert insp.spn_ann_tox.isEnabled() is False
        assert insp.spn_ann_toy.isEnabled() is False
        assert insp.spn_ann_angle.isEnabled() is False
        assert insp.btn_ann_reset.isEnabled() is False
        assert insp.chk_ann_visible.isEnabled() is True

        insp.chk_ann_visible.setChecked(False)
        QApplication.processEvents()
        assert win.geometry_controller.list_annotations()[0].visible is False

        # Unlock and reset via button
        insp.chk_ann_locked.setChecked(False)
        QApplication.processEvents()
        assert insp.btn_ann_reset.isEnabled() is True
        insp.btn_ann_reset.click()
        QApplication.processEvents()
        ann_reset = win.geometry_controller.list_annotations()[0]
        assert ann_reset.offset_x == pytest.approx(0.0)
        assert ann_reset.offset_y == pytest.approx(-20.0)
        assert ann_reset.text_offset_x == pytest.approx(0.0)
        assert ann_reset.text_offset_y == pytest.approx(-8.0)
    finally:
        win.close()


# ---------------------------------------------------------------------------
# 5. Persistence & Project Save/Load
# ---------------------------------------------------------------------------


def test_annotation_persistence_and_project_save_load(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        _p1, _p2, _def_id, ann_id = _setup_two_points_and_dimension(win)
        win.geometry_controller.update_annotation(
            ann_id,
            offset_x=15.0,
            offset_y=-25.0,
            text_offset_x=8.0,
            text_offset_y=12.0,
            leader_angle_deg=35.0,
            locked=True,
            visible=False,
        )

        # Save to DB and reload into controller
        assert win.geometry_controller.save_active_geometry() is True
        active_meta = win.geometry_controller.active_image
        assert active_meta is not None
        win.geometry_controller.switch_active_image(
            ImageMetadata(width=400, height=300, filename="tmp_other.png")
        )
        win.geometry_controller.switch_active_image(active_meta)
        reloaded = win.geometry_controller.list_annotations()[0]
        assert reloaded.offset_x == pytest.approx(15.0)
        assert reloaded.offset_y == pytest.approx(-25.0)
        assert reloaded.text_offset_x == pytest.approx(8.0)
        assert reloaded.text_offset_y == pytest.approx(12.0)
        assert reloaded.leader_angle_deg == pytest.approx(35.0)
        assert reloaded.locked is True
        assert reloaded.visible is False

        # Save failure preserves dirty state
        win.geometry_controller.update_annotation(ann_id, visible=True)
        assert win.geometry_controller.has_unsaved_changes() is True
        with patch.object(
            win.geometry_controller.geometry_repo,
            "replace_image_geometry_state",
            side_effect=RuntimeError("disk full"),
        ):
            assert win.geometry_controller.save_active_geometry() is False
        assert win.geometry_controller.has_unsaved_changes() is True
    finally:
        win.close()
