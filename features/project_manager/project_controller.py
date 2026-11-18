"""Feature coordinator for Phase 8 — SQLite Project & Measurement Database Persistence."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtWidgets import QMessageBox, QWidget

from core.calibration.calibration_engine import CalibrationEngine
from core.imaging.image_manager import ImageManager
from core.imaging.image_metadata import ImageMetadata
from core.measurement.measurement_engine import MeasurementEngine
from database.database import DatabaseSessionManager
from database.repositories import (
    ApplicationSettingRepository,
    CalibrationProfileRepository,
    ImageRecordRepository,
    MeasurementRepository,
    ProjectRepository,
    ProjectSummary,
)
from features.calibration.calibration_controller import CalibrationController
from features.measurement.measurement_controller import MeasurementController
from ui.dialogs.project_dialog import NewProjectDialog, ProjectManagerDialog
from ui.menu_bar import MicroscopeMenuBar
from ui.results_panel import MeasurementResultsPanel
from ui.status_bar import MicroscopeStatusBar
from ui.viewport import MicroscopeViewport

logger = logging.getLogger(__name__)


class ProjectController:
    """Coordinates SQLite persistence for Projects, Images, Calibration Profiles, Measurements, and Settings."""

    def __init__(
        self,
        *,
        db_manager: DatabaseSessionManager,
        image_manager: ImageManager,
        measurement_engine: MeasurementEngine,
        calibration_engine: CalibrationEngine,
        measurement_controller: MeasurementController,
        calibration_controller: CalibrationController,
        viewport: MicroscopeViewport,
        menu_bar: MicroscopeMenuBar,
        results_panel: MeasurementResultsPanel,
        status_bar: MicroscopeStatusBar,
        parent_window: QWidget,
        geometry_controller: object | None = None,
    ) -> None:
        self.db_manager = db_manager
        self.image_manager = image_manager
        self.measurement_engine = measurement_engine
        self.calibration_engine = calibration_engine
        self.measurement_controller = measurement_controller
        self.calibration_controller = calibration_controller
        self.viewport = viewport
        self.menu_bar = menu_bar
        self.results_panel = results_panel
        self.status_bar = status_bar
        self.parent_window = parent_window
        self.geometry_controller: Any | None = geometry_controller

        self.project_repo = ProjectRepository(db_manager)
        self.image_repo = ImageRecordRepository(db_manager)
        self.measurement_repo = MeasurementRepository(db_manager)
        self.calibration_repo = CalibrationProfileRepository(db_manager)
        self.setting_repo = ApplicationSettingRepository(db_manager)

        self._active_project_id: str | None = None

        # Sync existing calibration profiles into SQLite on startup
        self.sync_calibration_profiles_to_db()
        self._connect_signals()

    def _connect_signals(self) -> None:
        self.menu_bar.new_project_requested.connect(self.open_new_project_dialog)
        self.menu_bar.manage_projects_requested.connect(self.open_project_manager_dialog)
        self.menu_bar.save_project_requested.connect(self.save_active_or_new_project)
        self.results_panel.manage_projects_requested.connect(self.open_project_manager_dialog)
        self.results_panel.save_project_requested.connect(self.save_active_or_new_project)

    @property
    def active_project_id(self) -> str | None:
        return self._active_project_id

    @property
    def active_project_summary(self) -> ProjectSummary | None:
        if self._active_project_id is None:
            return None
        return self.project_repo.get_summary(self._active_project_id)

    def sync_calibration_profiles_to_db(self) -> None:
        """Ensure all profiles in `CalibrationEngine` are stored in the SQLite `calibration_profiles` table."""
        profiles = list(self.calibration_engine.profiles)
        if profiles:
            self.calibration_repo.sync_profiles(profiles)

    def _current_image_metadata(self) -> ImageMetadata | None:
        if self.image_manager.metadata is not None:
            return self.image_manager.metadata
        w, h = self.viewport.image_dimensions
        if w > 0 and h > 0:
            return ImageMetadata(
                filename="Synthetic Stage Reticle",
                width=w,
                height=h,
                channels=3,
                file_path=None,
                camera_identifier="Synthetic Reticle",
            )
        return None

    # ------------------------------------------------------------------
    # Project Creation, Saving, Loading, & Deletion
    # ------------------------------------------------------------------

    def create_project(
        self,
        name: str,
        part_number: str = "",
        operator_name: str = "",
        notes: str = "",
        save_current_workspace: bool = True,
    ) -> ProjectSummary:
        """Create a new inspection project and optionally persist the active workspace into it."""
        self.sync_calibration_profiles_to_db()
        summary = self.project_repo.create_project(
            name=name,
            part_number=part_number,
            operator_name=operator_name,
            notes=notes,
            active_calibration_profile_id=self.calibration_engine.active_profile_id,
        )
        self._active_project_id = summary.project_id
        self.setting_repo.set_value("last_active_project_id", summary.project_id)

        if save_current_workspace:
            summary = self.save_workspace_to_project(summary.project_id)

        self.status_bar.showMessage(
            f"Created Inspection Project '{summary.name}' ({summary.project_id}) in SQLite."
        )
        return summary

    def save_workspace_to_project(self, project_id: str) -> ProjectSummary:
        """Save current image metadata, calibration profiles, and measurements to `project_id`."""
        self.sync_calibration_profiles_to_db()
        img_meta = self._current_image_metadata()
        records = list(self.measurement_engine.records)
        summary = self.project_repo.save_workspace_to_project(
            project_id,
            image_metadata=img_meta,
            measurements=records,
            active_calibration_profile_id=self.calibration_engine.active_profile_id,
        )
        self._active_project_id = summary.project_id
        self.setting_repo.set_value("last_active_project_id", summary.project_id)

        geom_save_ok = True
        if self.geometry_controller is not None:
            self.geometry_controller.active_project_id = summary.project_id
            if self.geometry_controller.active_image is None and img_meta is not None:
                self.geometry_controller.switch_active_image(img_meta, save_pending=False)
            if self.geometry_controller.has_unsaved_changes():
                geom_save_ok = bool(
                    self.geometry_controller.save_active_geometry(project_id=summary.project_id)
                )

        if geom_save_ok:
            self.status_bar.showMessage(
                f"Saved {summary.measurement_count} measurement(s) to Project '{summary.name}' ({summary.project_id})."
            )
        else:
            self.status_bar.showMessage(
                f"Saved measurements to Project '{summary.name}', but geometry save failed (unsaved changes preserved)."
            )
        return summary

    def save_active_or_new_project(self) -> ProjectSummary | None:
        """Save workspace to the active project if one is open, or prompt to create a new project."""
        if self._active_project_id is not None:
            existing = self.project_repo.get_summary(self._active_project_id)
            if existing is not None:
                return self.save_workspace_to_project(self._active_project_id)
        return self.open_new_project_dialog()

    def load_project(self, project_id: str) -> bool:
        """Load a persisted project from SQLite into the workspace."""
        if (
            self.geometry_controller is not None
            and self.geometry_controller.has_unsaved_changes()
        ):
            if not self.geometry_controller.save_active_geometry():
                QMessageBox.warning(
                    self.parent_window,
                    "Save Geometry Failed",
                    "Could not save pending geometry changes before switching projects.",
                )
                return False

        try:
            snapshot = self.project_repo.load_project_snapshot(project_id)
        except KeyError:
            QMessageBox.warning(
                self.parent_window,
                "Project Not Found",
                f"Inspection project '{project_id}' was not found in the database.",
            )
            return False

        # 1. Restore calibration profiles stored in SQLite into CalibrationEngine if missing
        for db_prof in self.calibration_repo.list_all():
            if self.calibration_engine.get_profile(db_prof.profile_id) is None:
                self.calibration_engine.register_profile(db_prof, set_active=False, save=True)

        cal_id = snapshot.project.active_calibration_profile_id
        if cal_id and self.calibration_engine.get_profile(cal_id) is not None:
            self.calibration_engine.set_active_profile(cal_id)
        else:
            self.calibration_engine.set_active_profile(None)
        self.calibration_controller.refresh_calibration_ui()

        # 2. Restore image if a valid file path exists on disk
        restored_meta: ImageMetadata | None = None
        if snapshot.images:
            primary_img = snapshot.images[0]
            restored_meta = primary_img
            if primary_img.file_path is not None and Path(primary_img.file_path).exists():
                try:
                    _, opened_meta = self.image_manager.open_image(primary_img.file_path)
                    # Preserve persisted image_id & content_hash so geometry identity matches
                    opened_meta.image_id = primary_img.image_id
                    if "content_hash" in primary_img.extra_attributes:
                        opened_meta.extra_attributes["content_hash"] = primary_img.extra_attributes[
                            "content_hash"
                        ]
                    restored_meta = opened_meta
                    active_arr = self.image_manager.active_image
                    if active_arr is not None:
                        self.viewport.set_image(active_arr, fit=True)
                except Exception as exc:
                    logger.warning("Could not reload project image file %s: %s", primary_img.file_path, exc)

        # 3. Restore all measurements into MeasurementEngine and refresh UI overlays & table
        self.measurement_engine.replace_all(snapshot.measurements)
        self.measurement_controller.refresh_views()

        # 4. Restore geometry objects and dimension definitions for the project's image
        if self.geometry_controller is not None:
            self.geometry_controller.active_project_id = snapshot.project.project_id
            self.geometry_controller.switch_active_image(restored_meta, save_pending=False)

        self._active_project_id = snapshot.project.project_id
        self.setting_repo.set_value("last_active_project_id", snapshot.project.project_id)
        self.status_bar.showMessage(
            f"Loaded Project '{snapshot.project.name}' ({snapshot.project.project_id}) — "
            f"{len(snapshot.measurements)} measurement(s) restored."
        )
        return True

    def delete_project(self, project_id: str) -> bool:
        """Delete a project from SQLite."""
        deleted = self.project_repo.delete_project(project_id)
        if deleted and self._active_project_id == project_id:
            self._active_project_id = None
        if deleted:
            self.status_bar.showMessage(f"Deleted Project {project_id} from SQLite database.")
        return deleted

    # ------------------------------------------------------------------
    # Interactive Dialogs
    # ------------------------------------------------------------------

    def open_new_project_dialog(self) -> ProjectSummary | None:
        """Open NewProjectDialog to create a project interactively."""
        existing_count = len(self.project_repo.list_summaries())
        dlg = NewProjectDialog(
            self.parent_window,
            default_name=f"Inspection Project #{existing_count + 1}",
        )
        if dlg.exec():
            name, part, operator, notes, save_now = dlg.values()
            return self.create_project(
                name=name,
                part_number=part,
                operator_name=operator,
                notes=notes,
                save_current_workspace=save_now,
            )
        return None

    def open_project_manager_dialog(self) -> None:
        """Open ProjectManagerDialog for browsing, creating, saving, loading, and deleting projects."""
        dlg = ProjectManagerDialog(
            self.parent_window,
            list_projects_fn=self.project_repo.list_summaries,
            create_project_fn=self.create_project,
            load_project_fn=self.load_project,
            save_to_project_fn=self.save_workspace_to_project,
            delete_project_fn=self.delete_project,
            active_project_id=self._active_project_id,
        )
        dlg.exec()
