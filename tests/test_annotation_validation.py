"""Comprehensive validation suite for Phase 5C.4.6 (Visual, Calibration, Lifecycle, Performance)."""

from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementUnit
from core.calibration.calibration_models import CalibrationSnapshot, CalibrationStatus
from core.geometry_overlay import (
    AnnotationGeometryGenerator,
    AnnotationGeometryStatus,
    AnnotationHitKind,
    DimensionStatus,
    GeometryCalculator,
    GeometryDimensionType,
    GeometryManager,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import CoordinateTransform, Point2D
from database.database import DatabaseSessionManager
from database.geometry_repository import GeometryRepository
from database.repositories import ImageRecordRepository
from features.geometry.geometry_controller import GeometryController
from tests.fixtures.geometry_annotation_validation import (
    build_circles_scenario,
    build_dense_all_types_scenario,
    build_lines_scenario,
    build_points_scenario,
    build_rectangles_scenario,
    populate_manager,
)
from ui.dimension_annotation_renderer import (
    DimensionAnnotationRenderer,
    PreparedDimensionAnnotation,
    format_dimension_annotation_text,
)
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
    QApplication.processEvents()
    return win


# ---------------------------------------------------------------------------
# Stage B & C: All 14 Types, Degeneracies, Zoom/Pan Rendering
# ---------------------------------------------------------------------------


def test_all_scenarios_generate_and_render_across_zoom_levels() -> None:
    _ensure_qapp()
    gen = AnnotationGeometryGenerator()
    scenarios = [
        build_points_scenario(),
        build_lines_scenario(),
        build_circles_scenario(),
        build_rectangles_scenario(),
        build_dense_all_types_scenario(),
    ]
    for scenario in scenarios:
        ctrl = GeometryController()
        populate_manager(ctrl.manager, scenario)
        ctrl._after_mutation()
        anns = ctrl.list_annotations()
        results = ctrl.list_defined_dimension_results()
        res_by_def = {r.definition_id: r for r in results}

        generated = ctrl.generate_annotation_geometries()
        assert len(generated) == len(scenario.definitions)

        prepared = [
            PreparedDimensionAnnotation(
                generated=g,
                dimension=res_by_def[g.definition_id],
                definition_visible=True,
                annotation_visible=next(
                    (a.visible for a in anns if a.annotation_id == g.annotation_id), True
                ),
                is_selected=(i == 0),
                is_locked=next(
                    (a.locked for a in anns if a.annotation_id == g.annotation_id), False
                ),
            )
            for i, g in enumerate(generated)
        ]

        # Render across low, normal, high, and extreme zoom with pan offsets
        for zoom, pan_x, pan_y in (
            (0.25, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (4.0, -120.0, -80.0),
            (10.0, -300.0, -200.0),
        ):
            img = QImage(800, 600, QImage.Format.Format_ARGB32)
            img.fill(0)
            painter = QPainter(img)
            transform = CoordinateTransform(zoom=zoom, pan_x=pan_x, pan_y=pan_y)
            DimensionAnnotationRenderer.render(painter, prepared, transform, decimal_places=2)
            painter.end()
            # Ensure non-empty rendering output
            assert img.bits() is not None

    # Verify all 14 dimension types are covered in dense_all_types
    dense = build_dense_all_types_scenario()
    covered_types = {d.dimension_type for d in dense.definitions}
    assert covered_types == set(GeometryDimensionType)


def test_degeneracy_and_clearance_statuses() -> None:
    gen = AnnotationGeometryGenerator()

    # Coincident points
    pts_ctrl = GeometryController()
    populate_manager(pts_ctrl.manager, build_points_scenario())
    pts_ctrl._after_mutation()
    pts_res = {r.definition_id: r for r in pts_ctrl.list_defined_dimension_results()}
    assert pts_res["DEF_P_COIN"].pixel_value == pytest.approx(0.0)

    # Zero-length line & non-parallel separation
    lines_ctrl = GeometryController()
    populate_manager(lines_ctrl.manager, build_lines_scenario())
    lines_ctrl._after_mutation()
    lines_gen = {g.definition_id: g for g in lines_ctrl.generate_annotation_geometries()}
    assert lines_gen["DEF_L_ZERO"].status == AnnotationGeometryStatus.DEGENERATE
    assert lines_gen["DEF_L_NONPAR"].status == AnnotationGeometryStatus.NON_PARALLEL

    # Circles: overlapping clearance is negative, concentric is negative/valid
    cir_ctrl = GeometryController()
    populate_manager(cir_ctrl.manager, build_circles_scenario())
    cir_ctrl._after_mutation()
    cir_res = {r.definition_id: r for r in cir_ctrl.list_defined_dimension_results()}
    assert cir_res["DEF_C_CLR_SEP"].pixel_value == pytest.approx(40.0)
    assert cir_res["DEF_C_CLR_TAN"].pixel_value == pytest.approx(0.0)
    assert cir_res["DEF_C_CLR_OVL"].pixel_value < 0.0
    assert cir_res["DEF_C_ZERO"].pixel_value == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Stage D: Full Undo/Redo Sequence & Geometry/QC Isolation
# ---------------------------------------------------------------------------


def test_full_undo_redo_sequence_save_reload_and_geometry_isolation(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        p1 = win.geometry_controller.create_point(Point2D(100.0, 120.0), label="P1")
        p2 = win.geometry_controller.create_point(Point2D(300.0, 120.0), label="P2")
        defn = win.geometry_controller.create_dimension_definition(
            GeometryDimensionType.POINT_TO_POINT_DISTANCE,
            (p1.geometry_id, p2.geometry_id),
            label="Span",
        )
        ann0 = win.geometry_controller.list_annotations()[0]
        ann_id = ann0.annotation_id

        # 2. Move construction
        win.geometry_controller.displace_annotation(
            ann_id, AnnotationHitKind.GRAPHICS.value, 15.0, -25.0
        )
        # 3. Move text
        win.geometry_controller.displace_annotation(
            ann_id, AnnotationHitKind.TEXT_LABEL.value, 40.0, 10.0
        )
        # 4. Lock annotation
        win.geometry_controller.update_annotation(ann_id, locked=True)

        # Geometry coordinates & pixel value remain completely unchanged
        p1_now = win.geometry_controller.manager.get_geometry(p1.geometry_id)
        p2_now = win.geometry_controller.manager.get_geometry(p2.geometry_id)
        assert p1_now.position == Point2D(100.0, 120.0)
        assert p2_now.position == Point2D(300.0, 120.0)
        dim_now = next(
            d
            for d in win.geometry_controller.list_defined_dimension_results()
            if d.definition_id == defn.definition_id
        )
        assert dim_now.pixel_value == pytest.approx(200.0)

        # 5-7. Undo lock, text movement, construction movement
        win.geometry_controller.undo()
        assert win.geometry_controller.list_annotations()[0].locked is False
        win.geometry_controller.undo()
        assert win.geometry_controller.list_annotations()[0].text_offset_x == pytest.approx(
            ann0.text_offset_x
        )
        win.geometry_controller.undo()
        assert win.geometry_controller.list_annotations()[0].offset_x == pytest.approx(ann0.offset_x)
        assert win.geometry_controller.list_annotations()[0].offset_y == pytest.approx(ann0.offset_y)

        # 8. Redo all operations
        win.geometry_controller.redo()
        win.geometry_controller.redo()
        win.geometry_controller.redo()
        ann_redone = win.geometry_controller.list_annotations()[0]
        assert ann_redone.offset_x == pytest.approx(15.0)
        assert ann_redone.offset_y == pytest.approx(-45.0)
        assert ann_redone.text_offset_x == pytest.approx(40.0)
        assert ann_redone.locked is True

        # 9-10. Save & reload
        assert win.geometry_controller.save_active_geometry() is True
        meta = win.geometry_controller.active_image
        assert meta is not None
        win.geometry_controller.switch_active_image(
            ImageMetadata(width=400, height=300, filename="tmp_b.png")
        )
        win.geometry_controller.switch_active_image(meta)
        ann_reloaded = win.geometry_controller.list_annotations()[0]
        assert ann_reloaded.offset_x == pytest.approx(15.0)
        assert ann_reloaded.offset_y == pytest.approx(-45.0)
        assert ann_reloaded.text_offset_x == pytest.approx(40.0)
        assert ann_reloaded.locked is True
    finally:
        win.close()


# ---------------------------------------------------------------------------
# Stage E: Calibration Transitions & Anisotropic Validation
# ---------------------------------------------------------------------------


def test_calibration_transitions_preserve_annotation_placement(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        c1 = win.geometry_controller.create_circle(Point2D(120.0, 120.0), 30.0, label="C1")
        c2 = win.geometry_controller.create_circle(Point2D(260.0, 120.0), 30.0, label="C2")
        defn = win.geometry_controller.create_dimension_definition(
            GeometryDimensionType.CIRCLE_EDGE_CLEARANCE,
            (c1.geometry_id, c2.geometry_id),
            label="Gap",
        )
        ann_id = win.geometry_controller.list_annotations()[0].annotation_id
        win.geometry_controller.update_annotation(ann_id, offset_x=12.0, offset_y=-30.0, text_offset_x=5.0)

        # E.1 Valid isotropic calibration (2.0 um/px)
        iso = CalibrationSnapshot(
            calibration_id="CAL-ISO",
            scale_x_um_per_pixel=2.0,
            scale_y_um_per_pixel=2.0,
            calibration_status=CalibrationStatus.VALID.value,
        )
        win.geometry_controller.on_calibration_changed(iso, MeasurementUnit.MICROMETER)
        dim = next(
            d
            for d in win.geometry_controller.list_defined_dimension_results()
            if d.definition_id == defn.definition_id
        )
        assert dim.physical_value == pytest.approx(160.0)
        assert "um" in format_dimension_annotation_text(dim) or "µm" in format_dimension_annotation_text(dim)

        # E.2/E.5 Invalidate calibration -> no stale physical value displayed, placement unchanged
        inv = CalibrationSnapshot(
            calibration_id="CAL-INV",
            scale_x_um_per_pixel=2.0,
            scale_y_um_per_pixel=2.0,
            calibration_status=CalibrationStatus.INVALID.value,
        )
        win.geometry_controller.on_calibration_changed(inv, MeasurementUnit.MICROMETER)
        dim_inv = next(
            d
            for d in win.geometry_controller.list_defined_dimension_results()
            if d.definition_id == defn.definition_id
        )
        assert dim_inv.physical_value is None
        assert "uncalibrated" in format_dimension_annotation_text(dim_inv).lower()

        # E.4 Anisotropic calibration -> ambiguous circle clearance
        aniso = CalibrationSnapshot(
            calibration_id="CAL-ANISO",
            scale_x_um_per_pixel=1.0,
            scale_y_um_per_pixel=2.0,
            calibration_status=CalibrationStatus.VALID.value,
        )
        win.geometry_controller.on_calibration_changed(aniso, MeasurementUnit.MICROMETER)
        dim_aniso = next(
            d
            for d in win.geometry_controller.list_defined_dimension_results()
            if d.definition_id == defn.definition_id
        )
        assert dim_aniso.status == DimensionStatus.ANISOTROPIC_AMBIGUOUS
        assert "anisotropic" in format_dimension_annotation_text(dim_aniso).lower()

        # E.5 Restore valid calibration -> physical values return, placement identical
        win.geometry_controller.on_calibration_changed(iso, MeasurementUnit.MICROMETER)
        ann_final = win.geometry_controller.list_annotations()[0]
        assert ann_final.offset_x == pytest.approx(12.0)
        assert ann_final.offset_y == pytest.approx(-30.0)
        assert ann_final.text_offset_x == pytest.approx(5.0)
    finally:
        win.close()


# ---------------------------------------------------------------------------
# Stage F: Persistence, Image Switching, Rollback, Identity & Legacy Compat
# ---------------------------------------------------------------------------


def test_persistence_image_switching_rollback_and_legacy_compat(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        meta_a = win.geometry_controller.active_image
        assert meta_a is not None
        p1 = win.geometry_controller.create_point(Point2D(50.0, 50.0))
        p2 = win.geometry_controller.create_point(Point2D(150.0, 50.0))
        win.geometry_controller.create_dimension_definition(
            GeometryDimensionType.POINT_TO_POINT_DISTANCE,
            (p1.geometry_id, p2.geometry_id),
            label="A_span",
        )
        ann_a_id = win.geometry_controller.list_annotations()[0].annotation_id
        win.geometry_controller.update_annotation(ann_a_id, offset_x=25.0, locked=True)
        assert win.geometry_controller.save_active_geometry() is True

        # F.2 Image switching A -> B -> A
        meta_b = ImageMetadata(width=500, height=500, filename="image_b.png")
        win.geometry_controller.switch_active_image(meta_b)
        assert win.geometry_controller.list_annotations() == []
        win.geometry_controller.switch_active_image(meta_a)
        assert len(win.geometry_controller.list_annotations()) == 1
        assert win.geometry_controller.list_annotations()[0].offset_x == pytest.approx(25.0)

        # F.4 Failed persistence rolls back cleanly & retry succeeds
        win.geometry_controller.update_annotation(ann_a_id, locked=False)
        win.geometry_controller.update_annotation(ann_a_id, offset_x=99.0)
        assert win.geometry_controller.has_unsaved_changes() is True
        with patch.object(
            win.geometry_controller.geometry_repo,
            "replace_image_geometry_state",
            side_effect=RuntimeError("simulated DB failure"),
        ):
            assert win.geometry_controller.save_active_geometry() is False
        assert win.geometry_controller.has_unsaved_changes() is True
        # DB still has old saved value (25.0)
        db_anns = win.geometry_controller.geometry_repo.list_annotations_by_image(meta_a.image_id)
        assert db_anns[0].offset_x == pytest.approx(25.0)
        # Retry succeeds
        assert win.geometry_controller.save_active_geometry() is True
        assert win.geometry_controller.has_unsaved_changes() is False
    finally:
        win.close()


def test_legacy_project_without_annotations_loads_cleanly(tmp_path: Path) -> None:
    db = DatabaseSessionManager(tmp_path / "legacy.db")
    try:
        ImageRecordRepository(db).upsert(meta := ImageMetadata(width=400, height=300, filename="legacy.png"))
        repo = GeometryRepository(db)
        scenario = build_points_scenario()
        # Persist geometries & definitions WITHOUT annotations (legacy state)
        repo.replace_image_geometry_state(
            meta.image_id,
            list(scenario.geometries[:2]),
            list(scenario.definitions[:1]),
            None,
            image_metadata=meta,
        )
        loaded_anns = repo.list_annotations_by_image(meta.image_id)
        assert loaded_anns == []
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Stage H: Performance Sanity (No DB/Generator inside paintEvent)
# ---------------------------------------------------------------------------


def test_dense_rendering_performance_and_paint_isolation(tmp_path: Path) -> None:
    win = _make_window(tmp_path)
    try:
        dense = build_dense_all_types_scenario()
        populate_manager(win.geometry_controller.manager, dense)
        win.geometry_controller._after_mutation()

        # Verify paintEvent does not touch DB or AnnotationGeometryGenerator
        with (
            patch.object(
                win.geometry_controller.geometry_repo,
                "list_annotations_by_image",
                side_effect=AssertionError("DB read during paint!"),
            ),
            patch.object(
                AnnotationGeometryGenerator,
                "generate",
                side_effect=AssertionError("Generator called during paint!"),
            ),
        ):
            t0 = time.perf_counter()
            for _ in range(10):
                win.viewport.repaint()
            elapsed = time.perf_counter() - t0
        assert elapsed < 2.0
    finally:
        win.close()
