"""Phase 6.10.6C.2 — Interactive Construction Live Dimensional HUD Tests.

Covers state calculation, calibration/anisotropic behavior, degenerate previews,
constraint labels, QPainter rendering & edge clamping, lifecycle cleanup,
strict domain/database isolation, and paint-time performance invariants.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QImage, QKeyEvent, QMouseEvent, QPainter
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.drafting_assistance.constraint_pipeline import ConstraintPipeline
from core.drafting_assistance.ortho_models import (
    DraftingPointResolution,
    OrthoAxis,
    OrthoResult,
)
from core.drafting_assistance.snap_models import SnapMode, SnapResult
from core.drafting_assistance.snap_settings import SnapSettings
from core.drafting_assistance.tracking_models import TrackingAxis, TrackingResult
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from ui.construction_hud_renderer import (
    ConstructionHudRenderer,
    build_construction_hud_state,
    format_constraint_label,
)
from ui.geometry_overlay_renderer import GeometryToolMode
from ui.main_window import MainWindow


def _app() -> QApplication:
    inst = QApplication.instance()
    return inst if isinstance(inst, QApplication) else QApplication([])


def _raw_res(pt: Point2D) -> DraftingPointResolution:
    return DraftingPointResolution(
        original_position=pt,
        resolved_position=pt,
        snap_result=SnapResult.none(pt),
        ortho_result=OrthoResult.inactive(pt),
        tracking_result=None,
    )


def _iso_cal() -> CalibrationSnapshot:
    return CalibrationSnapshot(
        calibration_id="CAL-ISO-HUD",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.VALID.value,
    )


def _aniso_cal() -> CalibrationSnapshot:
    return CalibrationSnapshot(
        calibration_id="CAL-ANISO-HUD",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=1.0,
        calibration_status=CalibrationStatus.VALID.value,
    )


def _invalid_cal() -> CalibrationSnapshot:
    return CalibrationSnapshot(
        calibration_id="CAL-INV-HUD",
        version=1,
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.INVALID.value,
    )


def test_hud_state_all_geometries_calibration_modes_and_degenerate_previews() -> None:
    """State calculation for Point, Line, Circle, Rectangle across all calibration states & degenerate sizes."""
    iso = _iso_cal()
    aniso = _aniso_cal()
    inv = _invalid_cal()

    # 1. Point: always image pixel coordinates (never mislabeled as physical stage coordinates)
    st_pt = build_construction_hud_state(
        tool_mode=GeometryToolMode.POINT,
        draft_points=(),
        resolution=_raw_res(Point2D(120.5, 80.25)),
        calibration=iso,
    )
    assert st_pt is not None
    assert st_pt.lines == ("Image X: 120.50 px", "Image Y: 80.25 px")
    assert st_pt.constraint_label == "Raw"

    # 2. Line: isotropic, anisotropic, uncalibrated, invalid, degenerate
    p0 = Point2D(10.0, 20.0)
    p1 = Point2D(110.0, 20.0)  # 100 px horizontal -> 50 um @ 0.5 um/px
    st_line_iso = build_construction_hud_state(
        tool_mode=GeometryToolMode.LINE,
        draft_points=(p0,),
        resolution=_raw_res(p1),
        calibration=iso,
        target_unit=MeasurementUnit.MICROMETER,
    )
    assert st_line_iso is not None
    assert "50.00 µm" in st_line_iso.lines[0] and "100.00 px" in st_line_iso.lines[0]
    assert "0.00°" in st_line_iso.lines[1]

    st_line_uncal = build_construction_hud_state(
        tool_mode=GeometryToolMode.LINE,
        draft_points=(p0,),
        resolution=_raw_res(p1),
        calibration=None,
    )
    assert st_line_uncal is not None
    assert st_line_uncal.lines == ("L: 100.00 px", "∠: 0.00°")

    st_line_inv = build_construction_hud_state(
        tool_mode=GeometryToolMode.LINE,
        draft_points=(p0,),
        resolution=_raw_res(p1),
        calibration=inv,
    )
    assert st_line_inv is not None
    assert st_line_inv.lines == ("L: 100.00 px", "∠: 0.00°")

    # Degenerate zero-length line
    st_line_zero = build_construction_hud_state(
        tool_mode=GeometryToolMode.LINE,
        draft_points=(p0,),
        resolution=_raw_res(p0),
        calibration=iso,
    )
    assert st_line_zero is not None
    assert "0.00 µm" in st_line_zero.lines[0]

    # 3. Circle: isotropic vs anisotropic (explicit pixel-only warning!) vs degenerate zero-radius
    st_circ_iso = build_construction_hud_state(
        tool_mode=GeometryToolMode.CIRCLE,
        draft_points=(p0,),
        resolution=_raw_res(Point2D(110.0, 20.0)),  # r = 100 px -> 50 um, d = 100 um
        calibration=iso,
    )
    assert st_circ_iso is not None
    assert "50.00 µm" in st_circ_iso.lines[0] and "100.00 µm" in st_circ_iso.lines[1]

    st_circ_aniso = build_construction_hud_state(
        tool_mode=GeometryToolMode.CIRCLE,
        draft_points=(p0,),
        resolution=_raw_res(Point2D(110.0, 20.0)),
        calibration=aniso,
    )
    assert st_circ_aniso is not None
    assert "µm" not in st_circ_aniso.lines[0] and "anisotropic" in st_circ_aniso.lines[0]
    assert "µm" not in st_circ_aniso.lines[1] and "anisotropic" in st_circ_aniso.lines[1]
    assert st_circ_aniso.calibration_note is not None

    # Degenerate zero-radius circle (must NOT raise ValueError from CircleGeometry)
    st_circ_zero = build_construction_hud_state(
        tool_mode=GeometryToolMode.CIRCLE,
        draft_points=(p0,),
        resolution=_raw_res(p0),
        calibration=aniso,
    )
    assert st_circ_zero is not None
    assert "0.00 px (anisotropic)" in st_circ_zero.lines[0]

    # 4. Rectangle: isotropic, anisotropic (per-axis valid!), and degenerate zero-height
    st_rect_aniso = build_construction_hud_state(
        tool_mode=GeometryToolMode.RECTANGLE,
        draft_points=(Point2D(10.0, 20.0),),
        resolution=_raw_res(Point2D(110.0, 100.0)),  # w=100px -> 50um, h=80px -> 80um
        calibration=aniso,
    )
    assert st_rect_aniso is not None
    assert "50.00 µm" in st_rect_aniso.lines[0]
    assert "80.00 µm" in st_rect_aniso.lines[1]

    st_rect_zero = build_construction_hud_state(
        tool_mode=GeometryToolMode.RECTANGLE,
        draft_points=(Point2D(10.0, 20.0),),
        resolution=_raw_res(Point2D(110.0, 20.0)),  # height == 0
        calibration=iso,
    )
    assert st_rect_zero is not None
    assert "50.00 µm" in st_rect_zero.lines[0]
    assert "0.00 µm" in st_rect_zero.lines[1]


def test_hud_constraint_labels_and_rendering_edge_clamping() -> None:
    """Constraint tags, QPainter rendering, logical-pixel offset, and right/bottom edge clamping."""
    _app()
    pt = Point2D(100.0, 100.0)

    osnap_res = DraftingPointResolution(
        original_position=Point2D(102.0, 101.0),
        resolved_position=pt,
        snap_result=SnapResult(
            snapped=True,
            original_position=Point2D(102.0, 101.0),
            resolved_position=pt,
            snap_mode=SnapMode.ENDPOINT,
            geometry_id="G1",
            distance_viewport_px=2.2,
        ),
        ortho_result=OrthoResult.inactive(Point2D(102.0, 101.0)),
        tracking_result=None,
    )
    assert format_constraint_label(osnap_res) == "OSNAP: Endpoint"

    ortho_res = DraftingPointResolution(
        original_position=Point2D(150.0, 103.0),
        resolved_position=Point2D(150.0, 100.0),
        snap_result=SnapResult.none(Point2D(150.0, 103.0)),
        ortho_result=OrthoResult(
            original_position=Point2D(150.0, 103.0),
            constrained_position=Point2D(150.0, 100.0),
            reference_point=pt,
            axis=OrthoAxis.HORIZONTAL,
            active=True,
        ),
        tracking_result=None,
    )
    assert format_constraint_label(ortho_res) == "ORTHO"

    ost_res = DraftingPointResolution(
        original_position=Point2D(150.0, 101.0),
        resolved_position=Point2D(150.0, 100.0),
        snap_result=SnapResult.none(Point2D(150.0, 101.0)),
        ortho_result=OrthoResult.inactive(Point2D(150.0, 101.0)),
        tracking_result=TrackingResult(
            active=True,
            original_position=Point2D(150.0, 101.0),
            resolved_position=Point2D(150.0, 100.0),
            axis=TrackingAxis.HORIZONTAL,
            reference_ids=("G1",),
        ),
    )
    assert format_constraint_label(ost_res) == "OST"

    # Clamping & flipping checks in logical pixels (400 x 300 viewport)
    r_normal = ConstructionHudRenderer.compute_hud_rect(Point2D(100.0, 100.0), 120.0, 44.0, (400.0, 300.0))
    assert r_normal.left() == 116.0 and r_normal.top() == 116.0

    r_right = ConstructionHudRenderer.compute_hud_rect(Point2D(380.0, 100.0), 120.0, 44.0, (400.0, 300.0))
    assert r_right.right() <= 396.0 and r_right.left() < 380.0

    r_bottom = ConstructionHudRenderer.compute_hud_rect(Point2D(100.0, 285.0), 120.0, 44.0, (400.0, 300.0))
    assert r_bottom.bottom() <= 296.0 and r_bottom.top() < 285.0

    # Actual QPainter render onto QImage at 1x and 3x zoom (zoom-independent box size)
    st = build_construction_hud_state(
        tool_mode=GeometryToolMode.LINE,
        draft_points=(Point2D(20.0, 20.0),),
        resolution=osnap_res,
        calibration=_iso_cal(),
    )
    img = QImage(400, 300, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.black)
    painter = QPainter(img)
    try:
        t1 = CoordinateTransform(zoom=1.0, pan_x=0.0, pan_y=0.0)
        t3 = CoordinateTransform(zoom=3.0, pan_x=0.0, pan_y=0.0)
        rect1 = ConstructionHudRenderer.render(painter, st, t1, (400.0, 300.0))
        rect3 = ConstructionHudRenderer.render(painter, st, t3, (400.0, 300.0))
        assert rect1 is not None and rect3 is not None
        assert rect1.width() == rect3.width()
        assert rect1.height() == rect3.height()
    finally:
        painter.end()


def test_hud_viewport_lifecycle_isolation_and_paint_performance(tmp_path: Path) -> None:
    """Verify HUD lifecycle (hover, Escape, tool switch, leave, image switch, commit, cal change) & zero DB/state mutation."""
    app = _app()
    win = MainWindow(config_manager=ConfigurationManager(config_path=tmp_path / "hud_vp.json"))
    try:
        img_path = tmp_path / "hud.png"
        img_path.write_bytes(b"png")
        meta = ImageMetadata(image_id="IMG-HUD", filename="hud.png", file_path=img_path, width=500, height=400)
        win.viewport.resize(500, 400)
        win.viewport.set_image(np.zeros((400, 500, 3), dtype=np.uint8), fit=True)
        win.geometry_controller.switch_active_image(meta, save_pending=False)
        win.show()
        app.processEvents()

        ctrl = win.geometry_controller
        vp = win.viewport
        ref_pt = ctrl.create_point(Point2D(100.0, 100.0), label="Anchor")
        undo_before = len(ctrl.manager._undo_stack)
        meas_before = len(win.measurement_engine.records)

        vp.set_osnap_settings(SnapSettings(enabled=True, tolerance_px=12.0))
        vp.set_geometry_tool(GeometryToolMode.LINE)

        def _move(ix: float, iy: float) -> None:
            vpt = vp.transform.image_to_viewport(ix, iy)
            ev = QMouseEvent(
                QMouseEvent.Type.MouseMove,
                QPointF(vpt.x, vpt.y),
                QPointF(vpt.x, vpt.y),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
            vp.mouseMoveEvent(ev)
            vp.repaint()
            app.processEvents()

        def _press(ix: float, iy: float) -> None:
            vpt = vp.transform.image_to_viewport(ix, iy)
            ev = QMouseEvent(
                QMouseEvent.Type.MouseButtonPress,
                QPointF(vpt.x, vpt.y),
                QPointF(vpt.x, vpt.y),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            vp.mousePressEvent(ev)
            vp.repaint()
            app.processEvents()

        # Hover near ref_pt -> HUD shows OSNAP resolved coordinate (100, 100)
        _move(102.0, 101.0)
        assert vp._last_construction_hud_state is not None
        assert vp._last_construction_hud_state.anchor_img == ref_pt.position
        assert vp._last_construction_hud_state.constraint_label == "OSNAP: Endpoint"

        # Click 1 + hover -> HUD shows Line length/angle; repaint must NOT call DB or ConstraintPipeline!
        _press(102.0, 101.0)
        _move(200.0, 100.0)
        assert vp._last_construction_hud_state is not None
        assert "100.00 px" in vp._last_construction_hud_state.lines[0]

        with (
            patch.object(
                ConstraintPipeline,
                "resolve_point",
                side_effect=AssertionError("HUD paint must not re-run ConstraintPipeline!"),
            ),
            patch.object(
                ctrl.geometry_repo,
                "replace_image_geometry_state",
                side_effect=AssertionError("HUD paint must not write DB!"),
            ),
        ):
            vp.repaint()
            app.processEvents()

        # Zero mutations to GeometryManager, Undo stack, or MeasurementEngine during hover/paint
        assert len(ctrl.list_geometries()) == 1
        assert len(ctrl.manager._undo_stack) == undo_before
        assert len(win.measurement_engine.records) == meas_before

        # Calibration change refreshes HUD immediately without mutating geometry
        cal = _iso_cal()
        win.calibration_engine._active_snapshot = cal
        win.calibration_engine._status = CalibrationStatus.VALID
        win.calibration_controller.calibration_changed.emit(cal, MeasurementUnit.MICROMETER)
        vp.repaint()
        app.processEvents()
        assert vp._last_construction_hud_state is not None
        assert "50.00 µm" in vp._last_construction_hud_state.lines[0]

        # Escape clears HUD immediately
        vp.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        vp.repaint()
        app.processEvents()
        assert vp._last_construction_hud_state is None

        # Leave viewport clears HUD immediately
        _move(150.0, 150.0)
        assert vp._last_construction_hud_state is not None
        vp.leaveEvent(QEvent(QEvent.Type.Leave))
        vp.repaint()
        app.processEvents()
        assert vp._last_construction_hud_state is None

        # Commit clears transient HUD immediately
        _press(100.0, 100.0)
        _move(200.0, 100.0)
        assert vp._last_construction_hud_state is not None
        _press(200.0, 100.0)
        assert vp._last_construction_hud_state is None
        assert len(ctrl.list_geometries()) == 2

        # Tool switch to NONE clears HUD
        _move(120.0, 120.0)
        assert vp._last_construction_hud_state is not None
        vp.set_geometry_tool(GeometryToolMode.NONE)
        vp.repaint()
        app.processEvents()
        assert vp._last_construction_hud_state is None

        # Image change clears HUD
        vp.set_geometry_tool(GeometryToolMode.POINT)
        _move(120.0, 120.0)
        assert vp._last_construction_hud_state is not None
        vp.set_image(np.zeros((400, 500, 3), dtype=np.uint8), fit=True)
        vp.repaint()
        app.processEvents()
        assert vp._last_construction_hud_state is None
    finally:
        win.close()
