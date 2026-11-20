"""Calibration Feature Controller coordinating CalibrationEngine, Viewport, and UI panels."""

from __future__ import annotations

import copy
import logging

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QDialog, QMessageBox, QWidget

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType, MeasurementUnit
from core.calibration.calibration_engine import CalibrationEngine
from core.calibration.calibration_models import CalibrationMode, CalibrationStatus
from core.calibration.calibration_profile import CalibrationProfile
from core.calibration.calibration_validator import CalibrationValidator
from core.calibration.detection_worker import LiveReferenceDetectionWorker
from core.calibration.digital_reticle import DigitalReticleConfig
from core.calibration.multi_reference_detector import MultiReferenceDetectionResult
from core.camera.camera_manager import CameraManager
from core.drafting_assistance import (
    MeasurementPointAcquisitionMethod,
    MeasurementPointProvenance,
    serialize_measurement_geometry_references,
)
from core.imaging.image_manager import ImageManager
from core.measurement.coordinate_transform import Point2D
from core.measurement.geometry import euclidean_distance
from core.measurement.measurement_engine import MeasurementEngine
from core.measurement.measurement_models import QuantityKind
from database.database import DatabaseSessionManager
from database.repositories import (
    ApplicationSettingRepository,
    CalibrationHistoryRepository,
    CalibrationProfileRepository,
    CalibrationValidationRepository,
    ReferenceDetectionRepository,
)
from features.calibration.calibration_magnifier import CalibrationMagnifierCoordinator
from features.measurement.measurement_controller import MeasurementController
from ui.dialogs.calibration_dialogs import (
    CalibrationProfileManagerDialog,
    CalibrationVerificationDialog,
    ManualCalibrationDialog,
)
from ui.menu_bar import MicroscopeMenuBar
from ui.right_toolbar import RightToolbarPanel
from ui.status_bar import MicroscopeStatusBar
from ui.viewport import MicroscopeViewport

logger = logging.getLogger(__name__)


class CalibrationController(QObject):
    """Coordinates reference calibration drawing, profile management, unit conversion, and validation."""

    calibration_changed = Signal(object, object)

    def __init__(
        self,
        calibration_engine: CalibrationEngine,
        measurement_engine: MeasurementEngine,
        measurement_controller: MeasurementController,
        image_manager: ImageManager,
        camera_manager: CameraManager,
        config_manager: ConfigurationManager,
        viewport: MicroscopeViewport,
        right_toolbar: RightToolbarPanel,
        menu_bar: MicroscopeMenuBar,
        status_bar: MicroscopeStatusBar,
        parent_window: QWidget | None = None,
        db_manager: DatabaseSessionManager | None = None,
    ) -> None:
        super().__init__(parent_window)
        self.calibration_engine = calibration_engine
        self.measurement_engine = measurement_engine
        self.measurement_controller = measurement_controller
        self.image_manager = image_manager
        self.camera_manager = camera_manager
        self.config_manager = config_manager
        self.viewport = viewport
        self.right_toolbar = right_toolbar
        self.menu_bar = menu_bar
        self.status_bar = status_bar
        self.parent_window = parent_window
        self.db_manager = db_manager

        self._last_ref_points: tuple[Point2D, Point2D] | None = None
        self._last_ref_snap_metadata: list[dict[str, object]] = []
        self._last_ref_geometry_provenance: dict[str, object] | None = None
        self._last_logged_version: int = 0
        self.magnifier_coordinator = CalibrationMagnifierCoordinator(
            viewport=self.viewport,
            panel=self.right_toolbar.calibration_magnifier_panel,
            parent=self,
        )
        self.detection_worker = LiveReferenceDetectionWorker(
            detector=self.calibration_engine.reference_detector,
            detection_hz=5.0,
            parent=self,
        )

        self.calibration_engine.load_profiles()
        self._restore_reticle_preferences()
        self._connect_signals()
        self._restore_last_active_profile()
        self.refresh_calibration_ui()

    def _connect_signals(self) -> None:
        # Right toolbar signals
        self.right_toolbar.calibration_profile_selected.connect(self.activate_profile_by_id)
        self.right_toolbar.calibration_mode_changed.connect(self.set_calibration_mode)
        self.right_toolbar.start_reference_line_requested.connect(self.start_reference_line_drawing)
        self.right_toolbar.target_selection_toggled.connect(self.toggle_target_selection_mode)
        self.right_toolbar.save_calibration_requested.connect(self.save_manual_calibration_from_ui)
        self.right_toolbar.manage_profiles_requested.connect(self.open_profile_manager_dialog)
        self.right_toolbar.verify_calibration_requested.connect(self.open_verification_dialog)
        self.right_toolbar.auto_detect_reference_requested.connect(self.run_multi_reference_detection)
        self.right_toolbar.revalidate_calibration_requested.connect(self.revalidate_active_calibration)
        self.right_toolbar.reset_calibration_requested.connect(self.reset_active_calibration)
        self.right_toolbar.apply_working_distance_estimate_requested.connect(self.apply_working_distance_estimate)
        self.right_toolbar.load_multi_ref_target_requested.connect(self.load_multi_reference_target)
        self.right_toolbar.reticle_config_changed.connect(self.on_reticle_config_changed)
        self.right_toolbar.spn_working_distance_mm.valueChanged.connect(self._on_working_distance_changed)
        self.right_toolbar.unit_changed.connect(self.set_display_unit)

        # MeasurementController tool synchronization -> Magnifier & Target button
        self.measurement_controller.active_tool_changed.connect(
            self.magnifier_coordinator.sync_active_tool
        )

        # Menu bar signals
        self.menu_bar.start_reference_line_requested.connect(self.start_reference_line_drawing)
        self.menu_bar.manage_profiles_requested.connect(self.open_profile_manager_dialog)
        self.menu_bar.verify_calibration_requested.connect(self.open_verification_dialog)

        # Viewport interactive calibration line completion & resolution changes
        self.viewport.measurement_points_completed.connect(self._on_viewport_points_completed)
        self.viewport.measurement_selected_in_viewport.connect(self._on_measurement_selected)
        self.viewport.image_loaded.connect(self._on_viewport_image_loaded)

        # Camera stream & optical context hooks
        self.camera_manager.frame_ready.connect(self._on_camera_frame_ready)
        self.camera_manager.resolution_updated.connect(self._on_camera_resolution_changed)
        self.detection_worker.detection_completed.connect(self._on_worker_detection_completed)

    def shutdown(self) -> None:
        """Stop background reference detection worker cleanly."""
        self.detection_worker.stop_worker()

    def _restore_last_active_profile(self) -> None:
        last_id = self.config_manager.config.active_calibration_profile_id
        if last_id and self.calibration_engine.get_profile(last_id) is not None:
            self.calibration_engine.set_active_profile(last_id)

    # ------------------------------------------------------------------
    # Interactive Reference Line Drawing
    # ------------------------------------------------------------------

    def start_reference_line_drawing(self) -> None:
        """Switch to the Calibration tab and activate the 2-point reference line tool."""
        self.right_toolbar.tabs.setCurrentIndex(3)
        self.measurement_controller.select_tool(MeasurementToolType.CALIBRATE)
        self.status_bar.showMessage(
            "Calibration Reference Mode: Click 2 points (or click & drag) along a known standard on the image."
        )

    def toggle_target_selection_mode(self, enabled: bool) -> None:
        """Toggle precision calibration point-selection mode from the Target ⊕ button."""
        if enabled:
            self.start_reference_line_drawing()
        elif self.viewport.active_tool == MeasurementToolType.CALIBRATE:
            self.measurement_controller.select_tool(MeasurementToolType.SELECT)
            self.status_bar.showMessage("Exited Calibration Target selection mode.")

    def _on_measurement_selected(self, measurement_id: str | None) -> None:
        """If the user selects a linear measurement while Measured Pixels is 0, pre-fill it."""
        if not measurement_id:
            return
        rec = self.measurement_engine.get_record(measurement_id)
        if (
            rec is not None
            and rec.quantity_kind == QuantityKind.LENGTH
            and rec.pixel_value > 0
            and self.right_toolbar.spn_pixel_dist.value() <= 0
        ):
            self.right_toolbar.spn_pixel_dist.setValue(rec.pixel_value)
            if len(rec.points) >= 2:
                self._last_ref_points = (rec.points[0], rec.points[1])

    def _on_viewport_points_completed(
        self,
        tool: MeasurementToolType,
        points: list[Point2D],
    ) -> None:
        """Handle completion of a 2-point reference line on the viewport."""
        if tool != MeasurementToolType.CALIBRATE:
            # If user just completed a regular DISTANCE measurement and spn_pixel_dist is 0, pre-populate it
            if (
                tool in (
                    MeasurementToolType.DISTANCE,
                    MeasurementToolType.HORIZONTAL_DISTANCE,
                    MeasurementToolType.VERTICAL_DISTANCE,
                )
                and len(points) >= 2
                and self.right_toolbar.spn_pixel_dist.value() <= 0
            ):
                d = euclidean_distance(points[0], points[1])
                if d > 0:
                    self.right_toolbar.spn_pixel_dist.setValue(d)
                    self._last_ref_points = (points[0], points[1])
            return

        if len(points) < 2:
            return

        p1, p2 = points[0], points[1]
        px_dist = euclidean_distance(p1, p2)
        if px_dist <= 1e-6:
            self.status_bar.showMessage("Calibration line must have a non-zero pixel length.")
            return

        self._last_ref_points = (p1, p2)
        prov_tuple = getattr(self.viewport, "last_measurement_commit_provenance", ())
        if (
            isinstance(prov_tuple, (tuple, list))
            and len(prov_tuple) == 2
            and all(isinstance(p, MeasurementPointProvenance) for p in prov_tuple)
            and any(
                p.acquisition_method
                in (
                    MeasurementPointAcquisitionMethod.GEOMETRY_REFERENCE,
                    MeasurementPointAcquisitionMethod.TRACKING_CONSTRAINT,
                    MeasurementPointAcquisitionMethod.ORTHO_CONSTRAINT,
                    MeasurementPointAcquisitionMethod.EDGE_SNAP,
                )
                for p in prov_tuple
            )
        ):
            self._last_ref_geometry_provenance = serialize_measurement_geometry_references(prov_tuple)
        else:
            self._last_ref_geometry_provenance = None
        self.right_toolbar.tabs.setCurrentIndex(3)
        self.right_toolbar.spn_pixel_dist.setValue(px_dist)

        # Suggest a helpful profile name if empty
        if not self.right_toolbar.txt_cal_name.text().strip():
            w, h = self.viewport.image_dimensions
            self.right_toolbar.txt_cal_name.setText(f"Calibrated {w}x{h}")

        ref_len = self.right_toolbar.spn_ref_len.value()
        unit_str = str(self.right_toolbar.cmb_cal_unit.currentData() or "mm")
        preview_label = f"Ref: {px_dist:.2f} px = {ref_len:.4g} {unit_str}"
        self.viewport.set_calibration_display(
            self._active_scale_text() or "Uncalibrated (px)",
            reference_line=(p1, p2, preview_label),
        )
        self.measurement_controller.select_tool(MeasurementToolType.SELECT)

        # When interactive GUI window is visible, immediately open ManualCalibrationDialog on the next
        # event-loop tick so the viewport finishes mouse event processing and repaints the green reference line first.
        if self.parent_window is not None and self.parent_window.isVisible():
            QTimer.singleShot(
                0,
                lambda d=px_dist: self.open_manual_calibration_dialog(initial_pixel_distance=d),
            )
        else:
            self.status_bar.showMessage(
                f"Reference line measured: {px_dist:.2f} px. Enter known physical length and click 'Create & Save'."
            )

    # ------------------------------------------------------------------
    # Creating & Saving Calibration Profiles
    # ------------------------------------------------------------------

    def open_manual_calibration_dialog(
        self,
        initial_pixel_distance: float | None = None,
    ) -> CalibrationProfile | None:
        """Open the modal ManualCalibrationDialog to create and activate a profile."""
        px_dist = (
            initial_pixel_distance
            if initial_pixel_distance is not None
            else self._resolve_candidate_pixel_distance()
        )
        ref_len = self.right_toolbar.spn_ref_len.value()
        unit_str = str(self.right_toolbar.cmb_cal_unit.currentData() or "mm")
        try:
            init_unit = MeasurementUnit(unit_str)
        except ValueError:
            init_unit = MeasurementUnit.MILLIMETER

        cam_id, resolution = self._current_context()
        dlg = ManualCalibrationDialog(
            self.calibration_engine,
            initial_pixel_distance=px_dist if px_dist > 0 else 100.0,
            initial_reference_length=ref_len,
            initial_unit=init_unit,
            initial_profile_name=self.right_toolbar.txt_cal_name.text().strip(),
            initial_magnification=self.right_toolbar.txt_cal_mag.text().strip(),
            camera_identifier=cam_id,
            resolution=resolution,
            parent=self.parent_window,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.created_profile is not None:
            profile = dlg.created_profile
            if (
                self._last_ref_geometry_provenance is not None
                and "geometry_references" not in profile.reference_dimensions
            ):
                profile.reference_dimensions["geometry_references"] = copy.deepcopy(
                    self._last_ref_geometry_provenance
                )
                self._persist_profile_and_history_to_db(profile)
            self._last_ref_geometry_provenance = None
            self.right_toolbar.txt_cal_name.setText(profile.profile_name)
            self.right_toolbar.txt_cal_mag.setText(profile.magnification)
            self.right_toolbar.spn_pixel_dist.setValue(profile.pixel_distance)
            self.right_toolbar.spn_ref_len.setValue(profile.reference_distance)
            self._finalize_activated_profile(profile)
            return profile
        return None

    def _resolve_candidate_pixel_distance(self) -> float:
        """Return Measured Pixels spinbox value, or fallback to selected/latest linear measurement."""
        px_dist = self.right_toolbar.spn_pixel_dist.value()
        if px_dist > 0:
            return px_dist

        sel = self.measurement_engine.selected_measurement()
        if sel is not None and sel.quantity_kind == QuantityKind.LENGTH and sel.pixel_value > 0:
            if len(sel.points) >= 2:
                self._last_ref_points = (sel.points[0], sel.points[1])
            return sel.pixel_value

        for rec in reversed(self.measurement_engine.records):
            if rec.quantity_kind == QuantityKind.LENGTH and rec.pixel_value > 0:
                if len(rec.points) >= 2:
                    self._last_ref_points = (rec.points[0], rec.points[1])
                return rec.pixel_value
        return 0.0

    def save_manual_calibration_from_ui(self) -> CalibrationProfile | None:
        """Calculate and save a CalibrationProfile from the Right Toolbar inputs."""
        name = self.right_toolbar.txt_cal_name.text().strip()
        px_dist = self._resolve_candidate_pixel_distance()
        if px_dist > 0 and self.right_toolbar.spn_pixel_dist.value() <= 0:
            self.right_toolbar.spn_pixel_dist.setValue(px_dist)

        # If pixel distance is still 0 and the user clicked Save in the live GUI, open the dialog
        if px_dist <= 0 and self.parent_window is not None and self.parent_window.isVisible():
            return self.open_manual_calibration_dialog(initial_pixel_distance=100.0)

        ref_len = self.right_toolbar.spn_ref_len.value()
        unit_str = str(self.right_toolbar.cmb_cal_unit.currentData() or "mm")
        mag_str = self.right_toolbar.txt_cal_mag.text().strip() or None

        try:
            unit = MeasurementUnit(unit_str)
        except ValueError:
            unit = MeasurementUnit.MILLIMETER

        cam_id, resolution = self._current_context()
        if not name:
            name = f"Calibration {resolution[0]}x{resolution[1]} ({unit.value})"
            self.right_toolbar.txt_cal_name.setText(name)

        wd_val = float(self.right_toolbar.spn_working_distance_mm.value())
        working_distance_mm = wd_val if wd_val > 0.0 else None
        ref_dims: dict[str, object] = {
            "known_distance": ref_len,
            "unit": unit.value,
        }
        if self._last_ref_snap_metadata:
            ref_dims["edge_snapping"] = list(self._last_ref_snap_metadata)
        if self._last_ref_geometry_provenance is not None:
            ref_dims["geometry_references"] = copy.deepcopy(self._last_ref_geometry_provenance)

        try:
            profile = self.calibration_engine.create_profile(
                profile_name=name,
                reference_distance=ref_len,
                pixel_distance=px_dist,
                unit=unit,
                resolution=resolution,
                camera_identifier=cam_id,
                magnification=mag_str or "",
                working_distance_mm=working_distance_mm,
                reference_dimensions=ref_dims,
                set_active=True,
            )
        except ValueError as exc:
            self.status_bar.showMessage(f"Calibration failed: {exc}")
            if self.parent_window is not None and self.parent_window.isVisible():
                QMessageBox.warning(self.parent_window, "Invalid Calibration Input", str(exc))
            return None

        self._last_ref_geometry_provenance = None
        self._persist_profile_and_history_to_db(profile)
        self._finalize_activated_profile(profile)
        return profile

    def _finalize_activated_profile(self, profile: CalibrationProfile) -> None:
        """Persist active profile ID, sync display unit, update viewport overlay, and recalibrate."""
        self.config_manager.config.active_calibration_profile_id = profile.profile_id
        self.config_manager.save()

        self.calibration_engine.display_unit_override = profile.unit
        self.right_toolbar.set_display_unit_selection(profile.unit)

        if self._last_ref_points is not None:
            p1, p2 = self._last_ref_points
            ref_lbl = (
                f"Calibrated: {profile.pixel_distance:.2f} px = "
                f"{profile.reference_distance:.4g} {profile.unit.value}"
            )
            self.viewport.set_calibration_display(
                f"{profile.profile_name} ({profile.formatted_scale(profile.unit)})",
                reference_line=(p1, p2, ref_lbl),
            )

        self._recalculate_and_sync_all()
        self.status_bar.showMessage(
            f"Saved & activated calibration profile '{profile.profile_name}' ({profile.formatted_scale()})."
        )

    # ------------------------------------------------------------------
    # Profile Activation, Unit Conversion, & Validation
    # ------------------------------------------------------------------

    def activate_profile_by_id(self, profile_id: str | None) -> CalibrationProfile | None:
        """Activate a saved calibration profile or revert to uncalibrated pixel mode."""
        active = self.calibration_engine.set_active_profile(profile_id)
        self.config_manager.config.active_calibration_profile_id = (
            active.profile_id if active is not None else None
        )
        self.config_manager.save()

        if active is not None:
            if (
                self.calibration_engine.display_unit_override is None
                or self.calibration_engine.display_unit_override == MeasurementUnit.PIXEL
            ):
                self.calibration_engine.display_unit_override = active.unit
            self.right_toolbar.set_display_unit_selection(self.calibration_engine.effective_unit)
        else:
            self.calibration_engine.display_unit_override = MeasurementUnit.PIXEL
            self.right_toolbar.set_display_unit_selection(MeasurementUnit.PIXEL)
            self.viewport.clear_calibration_reference_line()

        self._recalculate_and_sync_all()
        if active is None:
            self.status_bar.showMessage("Switched to Uncalibrated (Pixel Mode Only).")
        else:
            self.status_bar.showMessage(
                f"Activated calibration profile '{active.profile_name}' ({active.formatted_scale()})."
            )
        return active

    def set_display_unit(self, unit_str: str) -> None:
        """Convert all active measurements and overlays to the requested unit."""
        try:
            target_unit = MeasurementUnit(unit_str)
        except ValueError:
            return

        active = self.calibration_engine.active_profile
        if target_unit != MeasurementUnit.PIXEL and active is None:
            # Rule 18: Never present uncalibrated pixel measurements as physical measurements
            self.right_toolbar.set_display_unit_selection(MeasurementUnit.PIXEL)
            self.status_bar.update_unit(MeasurementUnit.PIXEL)
            self.status_bar.showMessage(
                "Cannot display physical units without an active Calibration Profile (Uncalibrated Pixel Mode)."
            )
            return

        self.calibration_engine.display_unit_override = target_unit
        self._recalculate_and_sync_all()
        self.status_bar.showMessage(f"Display unit updated to {target_unit.value}.")

    def check_active_calibration_validity(self) -> tuple[bool, list[str]]:
        """Validate the active calibration profile against current camera and image resolution."""
        active = self.calibration_engine.active_profile
        cam_id, resolution = self._current_context()
        result = CalibrationValidator.validate_for_context(
            active,
            camera_identifier=cam_id,
            resolution=resolution,
        )
        warnings_list = list(result.warnings)
        status = self.calibration_engine.status
        is_valid = result.is_valid and (status != CalibrationStatus.INVALID)
        if status == CalibrationStatus.SUSPECTED_CHANGE and not warnings_list:
            warnings_list.append("Suspected optical / magnification change — revalidation recommended.")
            is_valid = False
        elif status == CalibrationStatus.REVALIDATION_REQUIRED and not warnings_list:
            warnings_list.append("Reference target lost beyond grace period — revalidation required.")
            is_valid = False
        elif status == CalibrationStatus.INVALID:
            if not warnings_list:
                warnings_list.append("Optical configuration changed — calibration invalidated.")
            is_valid = False

        self._update_validity_indicators(active, is_valid, warnings_list)
        return is_valid, warnings_list

    def _recalculate_and_sync_all(self) -> None:
        active = self.calibration_engine.active_profile
        target_unit = self.calibration_engine.effective_unit
        valid_active = active if self.calibration_engine.is_calibration_valid else None
        self.measurement_engine.sync_calibration_preserving_snapshots(
            valid_active,
            target_unit=target_unit,
        )
        self.viewport.set_digital_reticle(
            self.calibration_engine.reticle_config,
            self.calibration_engine.active_snapshot,
        )
        self.measurement_controller.refresh_views()
        self.refresh_calibration_ui()
        valid_snap = (
            self.calibration_engine.active_snapshot
            if self.calibration_engine.is_calibration_valid
            else None
        )
        self.calibration_changed.emit(valid_snap, target_unit)

    def refresh_calibration_ui(self) -> None:
        """Refresh Right Toolbar profile selector, scale factor, validity banner, and Status Bar."""
        profiles = [
            (p.profile_id, f"{p.profile_name} ({p.resolution[0]}×{p.resolution[1]})")
            for p in self.calibration_engine.profiles
        ]
        active = self.calibration_engine.active_profile
        active_id = active.profile_id if active is not None else None
        self.right_toolbar.populate_calibration_profiles(profiles, active_id)

        eff_unit = self.calibration_engine.effective_unit
        self.right_toolbar.set_display_unit_selection(eff_unit)
        self.status_bar.update_unit(eff_unit)

        if active is None:
            self.right_toolbar.lbl_cal_factor.setText(
                "Scale Factor: — (Requires Reference Calibration)"
            )
            self.right_toolbar.lbl_cal_xy_scale.setText("X / Y Scale: —")
            self.right_toolbar.lbl_cal_quality.setText("Quality / Refs: —")
            self.viewport.set_calibration_display("Uncalibrated (px)")
        else:
            disp_unit = eff_unit if eff_unit != MeasurementUnit.PIXEL else active.unit
            scale_str = active.formatted_scale(disp_unit)
            self.right_toolbar.lbl_cal_factor.setText(f"Scale Factor: {scale_str}")
            self.right_toolbar.lbl_cal_xy_scale.setText(
                f"X / Y Scale: {active.effective_scale_x_um_per_pixel:.4f} / "
                f"{active.effective_scale_y_um_per_pixel:.4f} µm/px"
            )
            last_det = self.calibration_engine.last_detection_result
            if last_det is not None and last_det.quality.accepted_count > 0:
                qm = last_det.quality
                self.right_toolbar.lbl_cal_quality.setText(
                    f"Quality: Conf {qm.detection_confidence * 100.0:.0f}% | "
                    f"Refs {qm.accepted_count}/{qm.detected_count} (Rej {qm.rejected_count}) | "
                    f"CV {qm.scale_variation_cv * 100.0:.2f}%"
                )
            else:
                err_val = float(active.validation_error or 0.0)
                self.right_toolbar.lbl_cal_quality.setText(
                    f"Method: {active.calibration_method} | Err: {err_val:.3f} µm"
                )
            self.viewport.set_calibration_display(f"{active.profile_name} ({scale_str})")

        self._update_working_distance_preview()
        self.viewport.set_digital_reticle(
            self.calibration_engine.reticle_config,
            self.calibration_engine.active_snapshot,
        )
        self.check_active_calibration_validity()

    def _update_validity_indicators(
        self,
        active: CalibrationProfile | None,
        valid: bool,
        warnings: list[str],
    ) -> None:
        status = self.calibration_engine.status
        if active is None:
            self.right_toolbar.lbl_cal_validity.setText(
                "Status: Uncalibrated — Measurements reported in Pixels (px) only."
            )
            self.right_toolbar.lbl_cal_validity.setStyleSheet("color: #B45309; font-weight: 600;")
            self.status_bar.update_calibration(None)
            return

        disp_unit = (
            self.calibration_engine.effective_unit
            if self.calibration_engine.effective_unit != MeasurementUnit.PIXEL
            else active.unit
        )
        scale_str = active.formatted_scale(disp_unit)
        if valid:
            wd_tag = (
                f" @ WD {active.working_distance_mm:.1f} mm"
                if active.working_distance_mm is not None
                else ""
            )
            self.right_toolbar.lbl_cal_validity.setText(
                f"Status: Valid for {active.resolution[0]}×{active.resolution[1]} "
                f"({active.camera_identifier}){wd_tag}"
            )
            self.right_toolbar.lbl_cal_validity.setStyleSheet("color: #15803D; font-weight: 600;")
            self.status_bar.update_calibration(active.profile_name, scale_str, is_valid=True)
        elif status == CalibrationStatus.INVALID and not warnings:
            warn_text = self.calibration_engine.status_message or "Calibration Invalidated"
            self.right_toolbar.lbl_cal_validity.setText(f"✖ Invalid: {warn_text}")
            self.right_toolbar.lbl_cal_validity.setStyleSheet("color: #DC2626; font-weight: 700;")
            self.status_bar.update_calibration(
                active.profile_name,
                scale_str,
                is_valid=False,
                warning_tooltip=warn_text,
            )
        else:
            warn_text = " | ".join(warnings) if warnings else status.value
            self.right_toolbar.lbl_cal_validity.setText(f"⚠ Warning: {warn_text}")
            self.right_toolbar.lbl_cal_validity.setStyleSheet("color: #D97706; font-weight: 700;")
            self.status_bar.update_calibration(
                active.profile_name,
                scale_str,
                is_valid=False,
                warning_tooltip=warn_text,
            )

    # ------------------------------------------------------------------
    # Hybrid Calibration, Multi-Reference Detection & Digital Reticle
    # ------------------------------------------------------------------

    def set_calibration_mode(self, mode_str: str) -> None:
        """Switch calibration mode (Manual, Automatic, Profile, Hybrid)."""
        try:
            mode = CalibrationMode(str(mode_str).lower())
        except ValueError:
            mode = CalibrationMode.HYBRID
        self.calibration_engine.set_mode(mode)
        self.detection_worker.set_known_pitch_um(float(self.right_toolbar.spn_ref_pitch_um.value()))
        if mode in (CalibrationMode.AUTOMATIC, CalibrationMode.HYBRID):
            if not self.detection_worker.isRunning():
                self.detection_worker.start()
        self.status_bar.showMessage(f"Calibration mode set to {mode.value}.")

    def run_multi_reference_detection(self) -> MultiReferenceDetectionResult | None:
        """Detect horizontal, vertical, or 2D calibration markings on the active image and calibrate."""
        img = self.viewport.current_image_bgr
        if img is None:
            self.status_bar.showMessage("Load an image or start the camera before running reference detection.")
            return None

        pitch_um = float(self.right_toolbar.spn_ref_pitch_um.value())
        wd_val = float(self.right_toolbar.spn_working_distance_mm.value())
        working_distance_mm = wd_val if wd_val > 0.0 else None
        cam_id, resolution = self._current_context()
        name = (
            self.right_toolbar.txt_cal_name.text().strip()
            or f"Multi-Ref {resolution[0]}x{resolution[1]}"
        )

        result = self.calibration_engine.calibrate_from_multi_reference(
            img,
            known_pitch_um=pitch_um,
            camera_id=cam_id,
            resolution=resolution,
            working_distance_mm=working_distance_mm,
            save_profile_name=name,
        )
        self.viewport.set_reference_detection_markers(result.markers)
        self._log_detection_to_db(result)

        profile = self.calibration_engine.active_profile
        fusion = self.calibration_engine.last_fusion_report
        if result.quality.is_valid and profile is not None:
            self._persist_profile_and_history_to_db(profile)
            self.config_manager.config.active_calibration_profile_id = profile.profile_id
            self.config_manager.save()
            self.calibration_engine.display_unit_override = profile.unit
            self.right_toolbar.set_display_unit_selection(profile.unit)
            self._recalculate_and_sync_all()
            msg = (
                f"Multi-reference calibrated: {profile.effective_scale_x_um_per_pixel:.4f} / "
                f"{profile.effective_scale_y_um_per_pixel:.4f} µm/px "
                f"({result.quality.accepted_count} accepted, "
                f"{result.quality.rejected_count} rejected)."
            )
            if fusion is not None:
                msg += f" {fusion.summary_text}"
            self.status_bar.showMessage(msg)
        else:
            self.refresh_calibration_ui()
            self.status_bar.showMessage(
                f"Multi-reference detection incomplete: {result.quality.invalid_reason or self.calibration_engine.status_message}"
            )
        return result

    def load_multi_reference_target(self) -> None:
        """Load the synthetic multi-reference calibration slide into the viewport."""
        self.viewport.load_multi_reference_calibration_target(pitch_px=50.0)
        self.status_bar.showMessage(
            "Loaded Multi-Reference Calibration Test Slide (2.0 µm/px, 2D dot grid + X/Y micrometer scales)."
        )

    def revalidate_active_calibration(self) -> None:
        """Confirm or revalidate active calibration for the current optical configuration."""
        cam_id, resolution = self._current_context()
        wd_val = float(self.right_toolbar.spn_working_distance_mm.value())
        self.calibration_engine.optical_manager.update_current_configuration(
            camera_id=cam_id,
            resolution=resolution,
            working_distance_mm=wd_val if wd_val > 0.0 else None,
        )
        snap = self.calibration_engine.confirm_suspected_change_or_revalidate()
        if snap is not None:
            if self.calibration_engine.active_profile is not None:
                self._persist_profile_and_history_to_db(self.calibration_engine.active_profile)
            self._recalculate_and_sync_all()
            self.status_bar.showMessage("Active calibration revalidated for current optical configuration.")
        else:
            self.status_bar.showMessage("No active calibration profile to revalidate.")

    def reset_active_calibration(self) -> None:
        """Reset calibration to Uncalibrated (Pixel Mode Only)."""
        self.calibration_engine.reset_calibration()
        self.config_manager.config.active_calibration_profile_id = None
        self.config_manager.save()
        self.viewport.clear_calibration_reference_line()
        self.viewport.clear_reference_detection_markers()
        self._recalculate_and_sync_all()
        self.status_bar.showMessage("Calibration reset to Uncalibrated (Pixel Mode Only).")

    def apply_working_distance_estimate(self) -> CalibrationProfile | None:
        """Estimate calibration scale from the validated working-distance curve."""
        wd_val = float(self.right_toolbar.spn_working_distance_mm.value())
        if wd_val <= 0.0:
            self.status_bar.showMessage("Enter a positive Working Distance (mm) before estimating from curve.")
            return None
        cam_id, resolution = self._current_context()
        try:
            est = self.calibration_engine.estimate_from_working_distance(
                wd_val,
                camera_id=cam_id,
                resolution=resolution,
                activate_estimated_snapshot=True,
            )
        except ValueError as exc:
            self.status_bar.showMessage(str(exc))
            self.right_toolbar.lbl_wd_expected_scale.setText(f"WD Curve: {exc}")
            return None

        prof = self.calibration_engine.create_profile(
            profile_name=f"WD Estimated ({wd_val:.1f} mm)",
            reference_distance=est.scale_x_um_per_pixel * 100.0,
            pixel_distance=100.0,
            unit=MeasurementUnit.MICROMETER,
            camera_identifier=cam_id,
            resolution=resolution,
            working_distance_mm=wd_val,
            scale_x_um_per_pixel=est.scale_x_um_per_pixel,
            scale_y_um_per_pixel=est.scale_y_um_per_pixel,
            calibration_method=CalibrationMode.PROFILE.value,
            reference_type="working_distance_curve",
            set_active=True,
        )
        self._persist_profile_and_history_to_db(prof)
        self._recalculate_and_sync_all()
        self.status_bar.showMessage(est.note)
        return prof

    def on_reticle_config_changed(self) -> None:
        """Synchronize Digital Reticle configuration from Right Toolbar to CalibrationEngine and Viewport."""
        cfg = self.right_toolbar.read_reticle_config()
        self.calibration_engine.reticle_config = cfg
        self.calibration_engine.save_profiles()
        self.viewport.set_digital_reticle(cfg, self.calibration_engine.active_snapshot)
        self._persist_reticle_preferences(cfg)

    def _on_working_distance_changed(self, value: float) -> None:
        cam_id, resolution = self._current_context()
        wd = float(value) if value > 0.0 else None
        if self.calibration_engine.active_profile is not None and wd is not None:
            self.calibration_engine.notify_optical_context_changed(
                camera_id=cam_id,
                resolution=resolution,
                working_distance_mm=wd,
            )
        self._update_working_distance_preview()
        self.check_active_calibration_validity()

    def _update_working_distance_preview(self) -> None:
        curve = self.calibration_engine.working_distance_curve
        if len(curve.points) < 2:
            self.right_toolbar.lbl_wd_expected_scale.setText(
                f"WD Curve: {len(curve.points)}/2 validated WD points saved"
            )
            return
        wd_val = float(self.right_toolbar.spn_working_distance_mm.value())
        if wd_val <= 0.0:
            b = curve.validated_range_mm
            if b is not None:
                self.right_toolbar.lbl_wd_expected_scale.setText(
                    f"WD Curve Ready: [{b[0]:.1f}, {b[1]:.1f}] mm ({len(curve.points)} pts)"
                )
            return
        try:
            est = curve.estimate_scale(wd_val)
            self.right_toolbar.lbl_wd_expected_scale.setText(
                f"Expected WD Scale: {est.scale_x_um_per_pixel:.4f} / "
                f"{est.scale_y_um_per_pixel:.4f} µm/px (Profile-Estimated)"
            )
        except ValueError as exc:
            self.right_toolbar.lbl_wd_expected_scale.setText(f"WD Curve: {exc}")

    def _on_viewport_image_loaded(self, width: int, height: int) -> None:
        cam_id, _ = self._current_context()
        wd_val = float(self.right_toolbar.spn_working_distance_mm.value())
        self.calibration_engine.notify_optical_context_changed(
            camera_id=cam_id,
            resolution=(width, height),
            working_distance_mm=wd_val if wd_val > 0.0 else None,
        )
        self.check_active_calibration_validity()
        self.viewport.set_digital_reticle(
            self.calibration_engine.reticle_config,
            self.calibration_engine.active_snapshot,
        )

    def _on_camera_resolution_changed(self, width: int, height: int) -> None:
        cam_id, _ = self._current_context()
        self.calibration_engine.notify_optical_context_changed(
            camera_id=cam_id,
            resolution=(width, height),
        )
        self._recalculate_and_sync_all()

    def _on_camera_frame_ready(self, frame_bgr: object) -> None:
        mode = self.calibration_engine.mode
        if mode not in (CalibrationMode.AUTOMATIC, CalibrationMode.HYBRID):
            return
        import numpy as np

        if isinstance(frame_bgr, np.ndarray):
            self.detection_worker.set_known_pitch_um(
                float(self.right_toolbar.spn_ref_pitch_um.value())
            )
            if not self.detection_worker.isRunning():
                self.detection_worker.start()
            self.detection_worker.submit_frame(frame_bgr)

    def _on_worker_detection_completed(self, result_obj: object) -> None:
        if not isinstance(result_obj, MultiReferenceDetectionResult):
            return
        cam_id, resolution = self._current_context()
        wd_val = float(self.right_toolbar.spn_working_distance_mm.value())
        self.calibration_engine.calibrate_from_multi_reference(
            result_obj,
            known_pitch_um=float(self.right_toolbar.spn_ref_pitch_um.value()),
            camera_id=cam_id,
            resolution=resolution,
            working_distance_mm=wd_val if wd_val > 0.0 else None,
        )
        if result_obj.quality.is_valid:
            self.viewport.set_reference_detection_markers(result_obj.markers)
            self._recalculate_and_sync_all()
        else:
            self.check_active_calibration_validity()

    # ------------------------------------------------------------------
    # SQLite Persistence Helpers
    # ------------------------------------------------------------------

    def _persist_profile_and_history_to_db(self, profile: CalibrationProfile) -> None:
        if self.db_manager is None:
            return
        try:
            CalibrationProfileRepository(self.db_manager).upsert(profile)
            hist_repo = CalibrationHistoryRepository(self.db_manager)
            val_repo = CalibrationValidationRepository(self.db_manager)
            hist = self.calibration_engine.calibration_history
            if hist:
                latest = hist[-1]
                if latest.version > self._last_logged_version:
                    hist_repo.append_snapshot(latest)
                    self._last_logged_version = latest.version
            val_repo.record_validation(
                profile.profile_id,
                status=profile.validation_status,
                is_valid=(profile.validation_status == CalibrationStatus.VALID.value),
                expected_scale_um=profile.effective_scale_x_um_per_pixel,
                measured_scale_um=profile.effective_scale_x_um_per_pixel,
                percentage_error=0.0,
            )
        except Exception as exc:
            logger.debug("Optional calibration DB log skipped: %s", exc)

    def _log_detection_to_db(self, result: MultiReferenceDetectionResult) -> None:
        if self.db_manager is None:
            return
        try:
            cam_id, _ = self._current_context()
            ReferenceDetectionRepository(self.db_manager).record_detection(
                result,
                camera_id=cam_id,
            )
        except Exception as exc:
            logger.debug("Optional reference detection DB log skipped: %s", exc)

    def _persist_reticle_preferences(self, cfg: DigitalReticleConfig) -> None:
        if self.db_manager is None:
            return
        try:
            ApplicationSettingRepository(self.db_manager).set_value(
                "digital_reticle_config",
                cfg.to_dict(),
            )
        except Exception as exc:
            logger.debug("Optional reticle preference DB save skipped: %s", exc)

    def _restore_reticle_preferences(self) -> None:
        if self.db_manager is None:
            return
        try:
            raw = ApplicationSettingRepository(self.db_manager).get_value(
                "digital_reticle_config",
                None,
            )
            if isinstance(raw, dict):
                cfg = DigitalReticleConfig.from_dict(raw)
                self.calibration_engine.reticle_config = cfg
                self.right_toolbar.apply_reticle_config(cfg)
        except Exception as exc:
            logger.debug("Optional reticle preference DB restore skipped: %s", exc)

    # ------------------------------------------------------------------
    # Dialogs
    # ------------------------------------------------------------------

    def open_profile_manager_dialog(self) -> None:
        cam_id, resolution = self._current_context()
        px_dist = self._resolve_candidate_pixel_distance()
        dlg = CalibrationProfileManagerDialog(
            self.calibration_engine,
            camera_identifier=cam_id,
            resolution=resolution,
            initial_pixel_distance=px_dist if px_dist > 0 else 100.0,
            parent=self.parent_window,
        )
        dlg.exec()
        active = self.calibration_engine.active_profile
        self.config_manager.config.active_calibration_profile_id = (
            active.profile_id if active is not None else None
        )
        self.config_manager.save()
        if active is not None and self.calibration_engine.display_unit_override == MeasurementUnit.PIXEL:
            self.calibration_engine.display_unit_override = active.unit
        self._recalculate_and_sync_all()

    def open_verification_dialog(self) -> None:
        active = self.calibration_engine.active_profile
        if active is None:
            self.status_bar.showMessage("Activate or create a calibration profile before verifying.")
            if self.parent_window is not None and self.parent_window.isVisible():
                QMessageBox.information(
                    self.parent_window,
                    "No Active Calibration Profile",
                    "Please create or select an active calibration profile before running verification.",
                )
            return

        measured_px = self._resolve_candidate_pixel_distance()
        if measured_px <= 0:
            measured_px = active.pixel_distance

        dlg = CalibrationVerificationDialog(
            active,
            initial_pixel_distance=measured_px,
            parent=self.parent_window,
        )
        dlg.exec()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _current_context(self) -> tuple[str, tuple[int, int]]:
        w, h = self.viewport.image_dimensions
        resolution = (w, h) if (w > 0 and h > 0) else (1280, 800)
        cam_id = "Synthetic / Static Image"
        if self.camera_manager.active_device is not None:
            cam_id = self.camera_manager.active_device.display_label
        elif self.image_manager.metadata is not None and self.image_manager.metadata.camera_identifier:
            cam_id = self.image_manager.metadata.camera_identifier
        return cam_id, resolution

    def _active_scale_text(self) -> str:
        active = self.calibration_engine.active_profile
        if active is None:
            return ""
        disp_unit = (
            self.calibration_engine.effective_unit
            if self.calibration_engine.effective_unit != MeasurementUnit.PIXEL
            else active.unit
        )
        return active.formatted_scale(disp_unit)
