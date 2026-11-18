"""Comprehensive tests for GeometryDimensionAnnotation, Manager, Persistence, and Controller (Phase 5C.4.2)."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementUnit
from core.calibration.calibration_engine import CalibrationEngine
from core.calibration.calibration_profile import CalibrationProfile
from core.geometry_overlay import (
    CircleGeometry,
    GeometryDimensionAnnotation,
    GeometryDimensionDefinition,
    GeometryDimensionType,
    GeometryLockedError,
    GeometryManager,
    create_default_annotation,
    default_annotation_placement,
)
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from database.database import DatabaseSessionManager
from database.geometry_repository import GeometryRepository
from database.repositories import ImageRecordRepository
from features.geometry import GeometryController
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_image(image_id: str, width: int = 800, height: int = 600, h: str = "h1") -> ImageMetadata:
    return ImageMetadata(
        image_id=image_id,
        filename=f"{image_id}.png",
        width=width,
        height=height,
        extra_attributes={"content_hash": h},
    )


# ---------------------------------------------------------------------------
# 1–11: Model, Manager CRUD, Locking, Reset, No-op, Undo/Redo, Cascade Delete
# ---------------------------------------------------------------------------


def test_annotation_model_validation_and_type_defaults() -> None:
    with pytest.raises(ValueError):
        GeometryDimensionAnnotation(definition_id="")
    with pytest.raises(ValueError):
        GeometryDimensionAnnotation(definition_id="GDEF-1", offset_x=float("nan"))
    with pytest.raises(ValueError):
        GeometryDimensionAnnotation(definition_id="GDEF-1", leader_angle_deg=float("inf"))

    # Type-aware defaults differ by dimension type
    r_def = default_annotation_placement(GeometryDimensionType.CIRCLE_RADIUS)
    w_def = default_annotation_placement(GeometryDimensionType.RECTANGLE_WIDTH)
    h_def = default_annotation_placement(GeometryDimensionType.RECTANGLE_HEIGHT)
    assert r_def != w_def
    assert w_def != h_def


def test_manager_annotation_crud_locking_noop_reset_and_undo_redo() -> None:
    mgr = GeometryManager()
    c1 = mgr.add_geometry(CircleGeometry(geometry_id="C1", center=Point2D(0.0, 0.0), radius=10.0))
    c2 = mgr.add_geometry(CircleGeometry(geometry_id="C2", center=Point2D(40.0, 0.0), radius=5.0))
    defn = mgr.add_dimension_definition(
        GeometryDimensionDefinition(
            definition_id="GDEF-EC1",
            dimension_type=GeometryDimensionType.CIRCLE_EDGE_CLEARANCE,
            source_geometry_ids=(c1.geometry_id, c2.geometry_id),
        )
    )

    # Missing definition rejected
    with pytest.raises(KeyError):
        mgr.add_annotation(GeometryDimensionAnnotation(definition_id="GDEF-MISSING"))

    ann = mgr.add_annotation(create_default_annotation(defn))
    ann_id = ann.annotation_id

    # One annotation per definition
    with pytest.raises(ValueError, match="already exists"):
        mgr.add_annotation(GeometryDimensionAnnotation(definition_id="GDEF-EC1"))

    # Update placement -> no-op does NOT push undo
    moved = mgr.update_annotation(ann_id, offset_x=15.0, offset_y=-35.0, text_offset_x=4.0)
    assert moved.offset_x == 15.0
    undo_depth = len(mgr._undo_stack)
    mgr.update_annotation(ann_id, offset_x=15.0, offset_y=-35.0, text_offset_x=4.0)
    assert len(mgr._undo_stack) == undo_depth

    # Lock placement -> placement edit rejected, visibility change still allowed!
    mgr.set_annotation_locked(ann_id, True)
    with pytest.raises(GeometryLockedError):
        mgr.update_annotation(ann_id, offset_x=99.0)
    with pytest.raises(GeometryLockedError):
        mgr.reset_annotation_placement(ann_id)
    vis_locked = mgr.set_annotation_visibility(ann_id, False)
    assert vis_locked.visible is False
    assert vis_locked.locked is True

    # Unlock & reset placement
    mgr.set_annotation_locked(ann_id, False)
    reset_ann = mgr.reset_annotation_placement(ann_id)
    ox, oy, tox, toy, _ = default_annotation_placement(GeometryDimensionType.CIRCLE_EDGE_CLEARANCE)
    assert (reset_ann.offset_x, reset_ann.offset_y, reset_ann.text_offset_x, reset_ann.text_offset_y) == (
        ox,
        oy,
        tox,
        toy,
    )

    # Delete definition removes annotation; Undo restores both with stable IDs
    mgr.delete_dimension_definition("GDEF-EC1")
    assert mgr.get_all_annotations() == []
    assert mgr.undo() is True
    restored = mgr.get_annotation_for_definition("GDEF-EC1")
    assert restored is not None
    assert restored.annotation_id == ann_id

    # Delete annotation directly
    assert mgr.delete_annotation(ann_id) is True
    assert mgr.get_all_annotations() == []
    assert mgr.undo() is True
    assert mgr.get_annotation(ann_id).annotation_id == ann_id


# ---------------------------------------------------------------------------
# 12–15: Persistence Round-Trip, Atomic Rollback, Identity Guard, Legacy DB
# ---------------------------------------------------------------------------


def test_annotation_persistence_atomic_rollback_identity_and_legacy(tmp_path: Path) -> None:
    db_file = tmp_path / "ann_persist.db"
    db = DatabaseSessionManager(db_file)
    img = _make_image("IMG-ANN", h="h-ann")
    ImageRecordRepository(db).upsert(img)
    repo = GeometryRepository(db)

    c1 = CircleGeometry(geometry_id="C1", center=Point2D(0.0, 0.0), radius=10.0)
    c2 = CircleGeometry(geometry_id="C2", center=Point2D(30.0, 0.0), radius=5.0)
    defn = GeometryDimensionDefinition(
        definition_id="GDEF-A1",
        dimension_type=GeometryDimensionType.CIRCLE_CENTER_DISTANCE,
        source_geometry_ids=("C1", "C2"),
    )
    ann = GeometryDimensionAnnotation(
        annotation_id="GANN-FIXED",
        definition_id="GDEF-A1",
        offset_x=12.5,
        offset_y=-42.25,
        text_offset_x=3.5,
        text_offset_y=-2.5,
        leader_angle_deg=None,
        locked=True,
        visible=False,
    )

    repo.replace_image_geometry_state("IMG-ANN", [c1, c2], [defn], [ann], image_metadata=img)
    db.close()

    # Reopen -> round-trip verified
    db2 = DatabaseSessionManager(db_file)
    repo2 = GeometryRepository(db2)
    loaded = repo2.load_for_image_verified(img)
    assert loaded.validation.is_valid is True
    assert len(loaded.annotations) == 1
    la = loaded.annotations[0]
    assert la.annotation_id == "GANN-FIXED"
    assert la.offset_x == pytest.approx(12.5)
    assert la.offset_y == pytest.approx(-42.25)
    assert la.locked is True
    assert la.visible is False

    # Atomic rollback when annotation references unknown definition -> geometries & definitions preserved
    bad_ann = GeometryDimensionAnnotation(annotation_id="GANN-BAD", definition_id="GDEF-NOPE")
    with pytest.raises(KeyError):
        repo2.replace_image_geometry_state("IMG-ANN", [], [], [bad_ann], image_metadata=img)
    after_fail = repo2.load_for_image_verified(img)
    assert len(after_fail.geometries) == 2
    assert len(after_fail.dimension_definitions) == 1
    assert len(after_fail.annotations) == 1

    # Identity mismatch refuses load & preserves DB
    bad_img = _make_image("IMG-ANN", width=320, height=240, h="h-ann")
    mismatch = repo2.load_for_image_verified(bad_img)
    assert mismatch.validation.is_valid is False
    assert mismatch.annotations == []
    assert len(repo2.list_annotations_by_image("IMG-ANN")) == 1

    # Legacy compatibility: image with definitions and NO annotations loads cleanly
    img_leg = _make_image("IMG-LEGACY", h="h-leg")
    ImageRecordRepository(db2).upsert(img_leg)
    repo2.replace_image_geometry_state("IMG-LEGACY", [c1, c2], [defn], image_metadata=img_leg)
    leg_load = repo2.load_for_image_verified(img_leg)
    assert leg_load.validation.is_valid is True
    assert len(leg_load.dimension_definitions) == 1
    assert leg_load.annotations == []
    db2.close()


# ---------------------------------------------------------------------------
# 16–17: Controller, Calibration Invariance & Project Save/Load Integration
# ---------------------------------------------------------------------------


def test_controller_calibration_and_project_save_load_preserve_annotations(tmp_path: Path) -> None:
    _ensure_qapp()
    img_path = tmp_path / "spec_ann.png"
    cv2.imwrite(str(img_path), np.full((240, 320, 3), 90, dtype=np.uint8))

    cfg = ConfigurationManager(config_path=tmp_path / "cfg_ann.json")
    win = MainWindow(config_manager=cfg)
    assert win.image_controller.open_image_from_path(img_path) is True

    c1 = win.geometry_controller.create_circle(Point2D(60.0, 80.0), 15.0, label="A")
    c2 = win.geometry_controller.create_circle(Point2D(160.0, 80.0), 15.0, label="B")
    defn = win.geometry_controller.create_dimension_definition(
        GeometryDimensionType.CIRCLE_CENTER_DISTANCE,
        (c1.geometry_id, c2.geometry_id),
        label="Dist",
    )
    ann = win.geometry_controller.get_annotation_for_definition(defn.definition_id)
    assert ann is not None
    win.geometry_controller.update_annotation(ann.annotation_id, offset_x=22.0, offset_y=-55.0)
    assert win.geometry_controller.has_unsaved_changes() is True

    # Calibration change recalculates physical values without modifying annotation placement
    prof = CalibrationProfile(
        profile_id="CAL-ANN",
        profile_name="2um",
        reference_distance=20.0,
        pixel_distance=10.0,
        unit=MeasurementUnit.MICROMETER,
    )
    win.calibration_engine.register_profile(prof, set_active=True, save=False)
    win.calibration_controller._recalculate_and_sync_all()
    ann_after_cal = win.geometry_controller.get_annotation(ann.annotation_id)
    assert ann_after_cal.offset_x == pytest.approx(22.0)
    assert ann_after_cal.offset_y == pytest.approx(-55.0)

    # Save project -> clear by loading empty project -> reload -> annotation placement preserved!
    summary = win.project_controller.create_project("Ann Project", save_current_workspace=True)
    assert win.geometry_controller.has_unsaved_changes() is False

    empty_proj = win.project_controller.project_repo.create_project("Empty")
    assert win.project_controller.load_project(empty_proj.project_id) is True
    assert win.geometry_controller.list_annotations() == []

    assert win.project_controller.load_project(summary.project_id) is True
    restored_ann = win.geometry_controller.get_annotation_for_definition(defn.definition_id)
    assert restored_ann is not None
    assert restored_ann.annotation_id == ann.annotation_id
    assert restored_ann.offset_x == pytest.approx(22.0)
    assert restored_ann.offset_y == pytest.approx(-55.0)
    win.close()
