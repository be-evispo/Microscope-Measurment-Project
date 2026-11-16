"""Comprehensive unit and UI integration tests for Phase 8 — SQLite Database & Repositories."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_profile import CalibrationProfile
from core.imaging.image_metadata import ImageMetadata
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_engine import MeasurementEngine
from database.database import DatabaseSessionManager
from database.repositories import (
    ApplicationSettingRepository,
    CalibrationProfileRepository,
    ImageRecordRepository,
    MeasurementRepository,
    ProjectRepository,
)
from ui.dialogs.project_dialog import NewProjectDialog, ProjectManagerDialog
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_session_manager_and_transactional_rollback(tmp_path: Path) -> None:
    db = DatabaseSessionManager(tmp_path / "test_rollback.db")
    setting_repo = ApplicationSettingRepository(db)
    setting_repo.set_value("theme", "industrial_light")
    assert setting_repo.get_value("theme") == "industrial_light"

    # Verify rollback on exception inside session_scope
    with pytest.raises(RuntimeError):
        with db.session_scope() as session:
            from database.models import ApplicationSettingModel

            session.add(
                ApplicationSettingModel(
                    setting_key="should_rollback", setting_value_json='"bad"'
                )
            )
            raise RuntimeError("Simulated transaction failure")

    assert setting_repo.get_value("should_rollback") is None
    db.close()


def test_calibration_profile_repository_crud(tmp_path: Path) -> None:
    db = DatabaseSessionManager(tmp_path / "test_cal.db")
    repo = CalibrationProfileRepository(db)

    p1 = CalibrationProfile(
        profile_id="CAL-TEST01",
        profile_name="10x Objective",
        reference_distance=2.5,
        pixel_distance=500.0,
        unit=MeasurementUnit.MILLIMETER,
        camera_identifier="USB Cam #0",
        resolution=(1920, 1080),
        magnification="10x",
        notes="Stage micrometer verified",
    )
    repo.upsert(p1)

    loaded = repo.get_by_id("CAL-TEST01")
    assert loaded is not None
    assert loaded.profile_name == "10x Objective"
    assert abs(loaded.calibration_factor - 0.005) < 1e-12
    assert loaded.resolution == (1920, 1080)
    assert loaded.unit == MeasurementUnit.MILLIMETER

    all_profiles = repo.list_all()
    assert len(all_profiles) == 1
    assert repo.delete("CAL-TEST01") is True
    assert repo.get_by_id("CAL-TEST01") is None
    db.close()


def test_image_and_measurement_repositories_and_cascade_delete(tmp_path: Path) -> None:
    db = DatabaseSessionManager(tmp_path / "test_cascade.db")
    proj_repo = ProjectRepository(db)
    img_repo = ImageRecordRepository(db)
    meas_repo = MeasurementRepository(db)

    proj = proj_repo.create_project(
        "PCB Inspection Lot 42",
        part_number="PCB-42A",
        operator_name="Alice",
        notes="Batch inspection",
    )

    img_meta = ImageMetadata(
        image_id="IMG-PCB001",
        filename="pcb_top.png",
        width=1280,
        height=800,
        channels=3,
        file_path=tmp_path / "pcb_top.png",
        camera_identifier="Microscope Cam",
        extra_attributes={"exposure_ms": 15.0},
    )
    img_repo.upsert(img_meta, project_id=proj.project_id)

    cal = CalibrationProfile(
        profile_id="CAL-PCB",
        profile_name="4x PCB",
        reference_distance=1.0,
        pixel_distance=100.0,
        unit=MeasurementUnit.MILLIMETER,
    )
    r1 = MeasurementEngine.compute_measurement(
        MeasurementToolType.DISTANCE,
        [Point2D(10.25, 20.5), Point2D(110.25, 20.5)],
        calibration_profile=cal,
        label="Trace Pitch",
        associated_image_id=img_meta.image_id,
    )
    r2 = MeasurementEngine.compute_measurement(
        MeasurementToolType.RECTANGLE,
        [Point2D(50.0, 50.0), Point2D(150.0, 100.0)],
        calibration_profile=cal,
        label="Pad Area",
        associated_image_id=img_meta.image_id,
    )
    r2.is_automated = True
    r2.notes = "Auto-detected pad"

    meas_repo.save_for_project(proj.project_id, [r1, r2])

    loaded_meas = meas_repo.list_by_project(proj.project_id)
    assert len(loaded_meas) == 2
    assert loaded_meas[0].label == "Trace Pitch"
    assert abs(loaded_meas[0].pixel_value - 100.0) < 1e-9
    assert loaded_meas[0].physical_value is not None
    assert abs(loaded_meas[0].physical_value - 1.0) < 1e-9
    assert loaded_meas[0].points[0].x == 10.25
    assert loaded_meas[1].is_automated is True
    assert loaded_meas[1].notes == "Auto-detected pad"

    # Deleting the project must cascade-delete associated images and measurements
    assert proj_repo.delete_project(proj.project_id) is True
    assert img_repo.get_by_id("IMG-PCB001") is None
    assert meas_repo.list_by_project(proj.project_id) == []
    db.close()


def test_application_setting_repository(tmp_path: Path) -> None:
    db = DatabaseSessionManager(tmp_path / "test_settings.db")
    repo = ApplicationSettingRepository(db)

    repo.set_value("decimal_places", 4)
    repo.set_value("recent_units", ["mm", "um"])
    assert repo.get_value("decimal_places") == 4
    assert repo.get_value("recent_units") == ["mm", "um"]
    assert repo.get_value("missing_key", default="fallback") == "fallback"

    all_settings = repo.list_all()
    assert all_settings["decimal_places"] == 4
    assert repo.delete_key("decimal_places") is True
    assert repo.get_value("decimal_places") is None
    db.close()


def test_main_window_project_controller_save_and_load_roundtrip(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "config.json")
    win = MainWindow(config_manager=cfg)
    pctrl = win.project_controller

    # 1. Create a sample image on disk and open it
    sample_img = np.full((400, 600, 3), 45, dtype=np.uint8)
    cv2.circle(sample_img, (300, 200), 80, (200, 180, 60), 2)
    img_path = tmp_path / "specimen_01.png"
    cv2.imwrite(str(img_path), sample_img)
    win.image_manager.open_image(img_path)
    win.viewport.set_image(win.image_manager.active_image, fit=True)  # type: ignore[arg-type]

    # 2. Create a calibration profile and add two measurements
    prof = win.calibration_engine.create_profile(
        profile_name="20x Metallography",
        reference_distance=0.5,
        pixel_distance=250.0,
        unit=MeasurementUnit.MILLIMETER,
        camera_identifier="Static File",
        resolution=(600, 400),
    )
    win.calibration_controller.refresh_calibration_ui()

    m1 = win.measurement_engine.create_and_add(
        MeasurementToolType.DISTANCE,
        [Point2D(100.0, 200.0), Point2D(350.0, 200.0)],
        calibration_profile=prof,
        label="Grain Width",
    )
    m2 = win.measurement_engine.create_and_add(
        MeasurementToolType.CIRCLE_CENTER,
        [Point2D(300.0, 200.0), Point2D(380.0, 200.0)],
        calibration_profile=prof,
        label="Inclusion Bore",
    )
    win.measurement_controller.refresh_views()
    assert len(win.measurement_engine.records) == 2

    # 3. Create & save project via ProjectController
    summary = pctrl.create_project(
        name="Metallography Lot #7",
        part_number="MET-07",
        operator_name="Dr. Chen",
        notes="Grain boundary audit",
        save_current_workspace=True,
    )
    assert summary.measurement_count == 2
    assert summary.primary_image_filename == "specimen_01.png"

    # 4. Clear workspace measurements & deactivate calibration
    win.measurement_engine.clear_all()
    win.calibration_engine.set_active_profile(None)
    win.measurement_controller.refresh_views()
    assert len(win.measurement_engine.records) == 0

    # 5. Load project back from SQLite and verify complete state restoration
    assert pctrl.load_project(summary.project_id) is True
    assert len(win.measurement_engine.records) == 2
    assert win.calibration_engine.active_profile_id == prof.profile_id
    restored_labels = [r.label for r in win.measurement_engine.records]
    assert restored_labels == [m1.label, m2.label]
    assert win.results_panel.table.rowCount() == 2

    # 6. Verify NewProjectDialog and ProjectManagerDialog UI widgets
    new_dlg = NewProjectDialog(win, default_name="Dialog Test Project")
    new_dlg.txt_part.setText("PN-99")
    new_dlg.txt_operator.setText("Inspector B")
    vals = new_dlg.values()
    assert vals[0] == "Dialog Test Project"
    assert vals[1] == "PN-99"

    mgr_dlg = ProjectManagerDialog(
        win,
        list_projects_fn=pctrl.project_repo.list_summaries,
        create_project_fn=pctrl.create_project,
        load_project_fn=pctrl.load_project,
        save_to_project_fn=pctrl.save_workspace_to_project,
        delete_project_fn=pctrl.delete_project,
        active_project_id=pctrl.active_project_id,
    )
    assert mgr_dlg.table.rowCount() == 1
    assert mgr_dlg.selected_project_id() == summary.project_id

    win.close()
