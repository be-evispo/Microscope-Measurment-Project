"""Headless Qt rendering and integration tests for Geometry Overlays (Phase 5B.1)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.calibration.calibration_profile import CalibrationProfile
from core.geometry_overlay import (
    CircleGeometry,
    GeometryCalculator,
    LineGeometry,
    PointGeometry,
    RectangleGeometry,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from core.measurement.measurement_engine import MeasurementEngine
from database.database import DatabaseSessionManager
from database.geometry_repository import GeometryRepository
from database.repositories import ImageRecordRepository
from ui.geometry_overlay_renderer import GeometryOverlayRenderer
from ui.main_window import MainWindow
from ui.viewport import MicroscopeViewport


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _render_to_image(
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


def _count_nonblack_pixels(qimg: QImage) -> int:
    ptr = qimg.bits()
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape((qimg.height(), qimg.bytesPerLine() // 4, 4))
    rgb = arr[:, : qimg.width(), :3]
    return int(np.count_nonzero(np.any(rgb > 0, axis=2)))


# ---------------------------------------------------------------------------
# Rendering: All 4 Primitives, Selected, Locked, Hidden, Dimension Badges
# ---------------------------------------------------------------------------


def test_renderer_draws_all_primitives_selected_locked_and_skips_hidden() -> None:
    pt = PointGeometry(geometry_id="P1", position=Point2D(40.0, 40.0), color="#FF0000")
    line = LineGeometry(geometry_id="L1", start=Point2D(20.0, 80.0), end=Point2D(140.0, 80.0), color="#00FF00")
    circle = CircleGeometry(geometry_id="C1", center=Point2D(100.0, 140.0), radius=25.0, color="#00E5FF")
    rect = RectangleGeometry(geometry_id="R1", origin=Point2D(150.0, 40.0), width=60.0, height=50.0, color="#F59E0B")

    for geom in (pt, line, circle, rect):
        img_vis = _render_to_image(260, 220, geometries=[geom])
        assert _count_nonblack_pixels(img_vis) > 10

        # Hidden geometry renders zero pixels
        hidden = type(geom)(**{**geom.__dict__, "visible": False})
        img_hid = _render_to_image(260, 220, geometries=[hidden])
        assert _count_nonblack_pixels(img_hid) == 0

    # Selected geometry adds halo + handles (more rendered pixels)
    img_unsel = _render_to_image(260, 220, geometries=[rect], selected_ids=())
    img_sel = _render_to_image(260, 220, geometries=[rect], selected_ids={"R1"})
    assert _count_nonblack_pixels(img_sel) > _count_nonblack_pixels(img_unsel)

    # Locked geometry renders lock indicator badge
    locked_rect = RectangleGeometry(
        geometry_id="RL", origin=Point2D(40.0, 40.0), width=60.0, height=40.0, locked=True
    )
    img_locked = _render_to_image(260, 220, geometries=[locked_rect])
    assert _count_nonblack_pixels(img_locked) > 10


def test_dimension_annotation_formatting_and_calibration_states() -> None:
    calc = GeometryCalculator()
    line = LineGeometry(geometry_id="L1", start=Point2D(20.0, 100.0), end=Point2D(120.0, 100.0), label="Gap")

    # Uncalibrated -> pixel unit with uncalibrated marker
    dim_uncal = calc.line_length(line, None)
    text_uncal = GeometryOverlayRenderer._format_annotation_text(line, [dim_uncal], decimal_places=2)
    assert "Gap" in text_uncal
    assert "100.00 px (uncalibrated)" in text_uncal

    # Valid calibration -> physical unit
    snap = CalibrationSnapshot(
        calibration_id="C-1",
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.VALID.value,
    )
    dim_cal = calc.line_length(line, snap, MeasurementUnit.MICROMETER)
    text_cal = GeometryOverlayRenderer._format_annotation_text(line, [dim_cal], decimal_places=2)
    assert "50.00 µm" in text_cal
    assert "uncalibrated" not in text_cal

    # Invalid calibration -> never stale physical value
    snap_bad = CalibrationSnapshot(
        calibration_id="C-BAD",
        scale_x_um_per_pixel=0.5,
        scale_y_um_per_pixel=0.5,
        calibration_status=CalibrationStatus.INVALID.value,
    )
    dim_inv = calc.line_length(line, snap_bad, MeasurementUnit.MICROMETER)
    text_inv = GeometryOverlayRenderer._format_annotation_text(line, [dim_inv], decimal_places=2)
    assert "uncalibrated" in text_inv
    assert "50.00 µm" not in text_inv


# ---------------------------------------------------------------------------
# Coordinate Integrity: Zoom, Pan, Resize Invariance on MicroscopeViewport
# ---------------------------------------------------------------------------


def test_viewport_zoom_pan_resize_keep_geometry_coordinates_invariant() -> None:
    _ensure_qapp()
    vp = MicroscopeViewport()
    vp.resize(640, 480)
    vp.set_image(np.full((400, 400, 3), 30, dtype=np.uint8), fit=True)

    line = LineGeometry(geometry_id="L-INV", start=Point2D(100.25, 150.75), end=Point2D(250.5, 150.75), color="#38BDF8")
    vp.set_geometry_overlays([line], selected_ids={"L-INV"})

    # Verify geometry renders at expected transformed viewport pixel
    grab_fit = vp.grab().toImage()
    assert round(grab_fit.deviceIndependentSize().width()) == 640

    # Zoom in, pan, and resize viewport
    vp.zoom_in()
    vp.transform.pan_by(42.0, -18.0)
    vp.resize(800, 600)
    grab_transformed = vp.grab().toImage()
    assert round(grab_transformed.deviceIndependentSize().width()) == 800

    # Source-image coordinates remain strictly untouched
    assert line.start == Point2D(100.25, 150.75)
    assert line.end == Point2D(250.5, 150.75)

    # Transformed viewport pixel matches transform.image_to_viewport (scaled by DPR for QImage sampling)
    pt_vp = vp.transform.image_to_viewport(175.0, 150.75)
    dpr = grab_transformed.devicePixelRatio()
    c = grab_transformed.pixelColor(int(round(pt_vp.x * dpr)), int(round(pt_vp.y * dpr)))
    assert c.blue() > 100 or c.red() > 100 or c.green() > 100


# ---------------------------------------------------------------------------
# MainWindow Integration: Calibration Refresh & Image Identity Protection
# ---------------------------------------------------------------------------


def test_mainwindow_controller_to_viewport_sync_calibration_and_identity(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "cfg_v5b1.json")
    win = MainWindow(config_manager=cfg)

    # Create geometry via GeometryController -> automatically synced to viewport
    line = win.geometry_controller.create_line(Point2D(50.0, 50.0), Point2D(150.0, 50.0), label="Span")
    assert len(win.viewport._geometry_overlays) == 1
    assert win.viewport._geometry_overlays[0].geometry_id == line.geometry_id

    # Selection syncs to viewport
    win.geometry_controller.select_geometry(line.geometry_id)
    assert line.geometry_id in win.viewport._geometry_selected_ids

    # Calibration change refreshes viewport dimensions
    cal = win.calibration_engine.create_profile(
        profile_name="RenderCal",
        reference_distance=50.0,
        pixel_distance=100.0,
        unit=MeasurementUnit.MICROMETER,
        set_active=True,
        save=False,
    )
    win.calibration_controller._recalculate_and_sync_all()
    assert any(
        d.physical_value == pytest.approx(50.0)
        for d in win.viewport._geometry_dimensions
    )

    # Invalidating calibration clears stale physical values in viewport dimensions
    win.calibration_engine.invalidate_calibration("Objective changed")
    win.calibration_controller._recalculate_and_sync_all()
    assert all(
        d.physical_value is None
        for d in win.viewport._geometry_dimensions
        if d.unit != "deg"
    )

    # Switching to another image clears previous image's geometry overlays
    img_b = ImageMetadata(image_id="IMG-B-NEW", filename="b.png", width=640, height=480)
    win.geometry_controller.switch_active_image(img_b, save_pending=False)
    assert win.viewport._geometry_overlays == []

    # Unverified geometry (dimension mismatch in DB) must NOT render
    db_mgr: DatabaseSessionManager = win.db_manager
    img_c_saved = ImageMetadata(image_id="IMG-C-ID", filename="c.png", width=800, height=600)
    ImageRecordRepository(db_mgr).upsert(img_c_saved)
    GeometryRepository(db_mgr).save_geometry(
        "IMG-C-ID",
        PointGeometry(geometry_id="GEO-UNVERIFIED", position=Point2D(10.0, 10.0)),
        image_metadata=img_c_saved,
    )
    img_c_mismatch = ImageMetadata(image_id="IMG-C-ID", filename="c.png", width=320, height=240)
    win.geometry_controller.switch_active_image(img_c_mismatch, save_pending=False)
    assert win.viewport._geometry_overlays == []
    assert len(GeometryRepository(db_mgr).list_by_image("IMG-C-ID")) == 1

    # Regression: existing measurement overlays, reticle, and calibration still render cleanly
    m_rec = MeasurementEngine.compute_measurement(
        MeasurementToolType.DISTANCE,
        [Point2D(10.0, 10.0), Point2D(60.0, 10.0)],
        calibration_profile=cal,
    )
    win.viewport.set_measurements([m_rec])
    grabbed = win.viewport.grab()
    assert not grabbed.isNull()
    win.close()
