"""Hybrid Calibration Engine for managing profiles, optical state, multi-reference detection, and snapshots."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import time
from typing import Any, Sequence

import numpy as np
import numpy.typing as npt

from app.constants import DEFAULT_DATA_DIR, UNIT_TO_MM_FACTOR, MeasurementUnit
from core.calibration.calibration_models import (
    CalibrationMode,
    CalibrationSnapshot,
    CalibrationStatus,
    um_to_unit_factor,
    unit_to_um_factor,
)
from core.calibration.calibration_profile import CalibrationProfile
from core.calibration.calibration_validator import (
    CalibrationFusionReport,
    CalibrationValidator,
    WorkingDistanceCalibrationCurve,
    WorkingDistanceEstimate,
)
from core.calibration.digital_reticle import DigitalReticleConfig
from core.calibration.multi_reference_detector import (
    DetectedReferenceMarker,
    MultiReferenceDetectionResult,
    MultiReferenceDetector,
)
from core.calibration.optical_configuration import (
    OpticalConfiguration,
    OpticalConfigurationComparison,
    OpticalConfigurationManager,
)
from core.measurement.coordinate_transform import Point2D

logger = logging.getLogger(__name__)

DEFAULT_PROFILES_PATH: Path = DEFAULT_DATA_DIR / "calibration_profiles.json"


class CalibrationEngine:
    """Manages calibration profiles, optical configuration, multi-reference detection, fusion, and snapshots."""

    def __init__(self, storage_path: Path | None = None) -> None:
        self.storage_path: Path = storage_path or DEFAULT_PROFILES_PATH
        self._profiles: dict[str, CalibrationProfile] = {}
        self._active_profile_id: str | None = None
        self._display_unit_override: MeasurementUnit | None = None

        # Hybrid Calibration subsystems
        self.optical_manager = OpticalConfigurationManager()
        self.reference_detector = MultiReferenceDetector()
        self.working_distance_curve = WorkingDistanceCalibrationCurve()
        self.reticle_config = DigitalReticleConfig()

        self._mode: CalibrationMode = CalibrationMode.MANUAL
        self._status: CalibrationStatus = CalibrationStatus.UNCALIBRATED
        self._status_message: str = "Uncalibrated — Physical measurements disabled (Pixel mode active)."
        self._version_counter: int = 0
        self._active_snapshot: CalibrationSnapshot | None = None
        self._history: list[CalibrationSnapshot] = []
        self._last_detection: MultiReferenceDetectionResult | None = None
        self._last_fusion: CalibrationFusionReport | None = None
        self._last_valid_reference_mono: float | None = None
        self.reference_grace_period_sec: float = 3.0
        self.fusion_tolerance_percent: float = 2.0

    # ------------------------------------------------------------------
    # Properties & State Queries
    # ------------------------------------------------------------------

    @property
    def profiles(self) -> Sequence[CalibrationProfile]:
        """Return all stored calibration profiles in registration order."""
        return tuple(self._profiles.values())

    @property
    def active_profile(self) -> CalibrationProfile | None:
        """Return currently active calibration profile, or None if uncalibrated."""
        if self._active_profile_id is None:
            return None
        return self._profiles.get(self._active_profile_id)

    @property
    def active_profile_id(self) -> str | None:
        return self._active_profile_id

    @property
    def mode(self) -> CalibrationMode:
        """Current calibration operating mode (Manual, Automatic, Profile, Hybrid)."""
        return self._mode

    def set_mode(self, mode: CalibrationMode | str) -> None:
        self._mode = CalibrationMode(mode) if isinstance(mode, str) else mode

    @property
    def status(self) -> CalibrationStatus:
        """Current calibration validation state."""
        return self._status

    @property
    def status_message(self) -> str:
        """Human-readable explanation of current calibration status."""
        return self._status_message

    @property
    def is_calibration_valid(self) -> bool:
        """Return True ONLY when calibration is verified VALID and safe for physical measurements."""
        return (
            self._status == CalibrationStatus.VALID
            and self._active_snapshot is not None
            and self._active_snapshot.is_valid
        )

    @property
    def active_snapshot(self) -> CalibrationSnapshot | None:
        """Return the current immutable CalibrationSnapshot if calibration is VALID, else None."""
        if not self.is_calibration_valid:
            return None
        return self._active_snapshot

    @property
    def latest_snapshot_any_status(self) -> CalibrationSnapshot | None:
        """Return the most recent CalibrationSnapshot regardless of current validity state."""
        return self._active_snapshot

    @property
    def calibration_history(self) -> Sequence[CalibrationSnapshot]:
        """Return append-only versioned history of all created CalibrationSnapshots."""
        return tuple(self._history)

    @property
    def last_detection_result(self) -> MultiReferenceDetectionResult | None:
        return self._last_detection

    @property
    def last_fusion_report(self) -> CalibrationFusionReport | None:
        return self._last_fusion

    @property
    def display_unit_override(self) -> MeasurementUnit | None:
        """Optional unit override for displaying calibrated measurements in another physical unit."""
        return self._display_unit_override

    @display_unit_override.setter
    def display_unit_override(self, unit: MeasurementUnit | None) -> None:
        self._display_unit_override = unit

    def set_display_unit_override(self, unit: MeasurementUnit | None) -> None:
        """Set or clear a display unit override (e.g. convert mm profile results to µm or in)."""
        self._display_unit_override = unit

    @property
    def effective_unit(self) -> MeasurementUnit:
        """Return active display unit, or PIXEL when uncalibrated or invalid."""
        if not self.is_calibration_valid:
            return MeasurementUnit.PIXEL
        active = self.active_profile
        if active is None and self._active_snapshot is None:
            return MeasurementUnit.PIXEL
        if self._display_unit_override is not None:
            return self._display_unit_override
        if active is not None:
            return active.unit
        return MeasurementUnit.MICROMETER

    # ------------------------------------------------------------------
    # Manual & Anisotropic Calibration (Section 4.1)
    # ------------------------------------------------------------------

    def create_profile(
        self,
        profile_name: str,
        reference_distance: float,
        pixel_distance: float,
        unit: MeasurementUnit,
        camera_identifier: str = "Static File",
        resolution: tuple[int, int] = (0, 0),
        magnification: str = "",
        notes: str = "",
        set_active: bool = True,
        save: bool = True,
        *,
        working_distance_mm: float | None = None,
        scale_x_um_per_pixel: float | None = None,
        scale_y_um_per_pixel: float | None = None,
        calibration_method: str = CalibrationMode.MANUAL.value,
        reference_type: str = "stage_micrometer",
        reference_dimensions: dict[str, Any] | None = None,
        transformation_matrix: list[list[float]] | None = None,
    ) -> CalibrationProfile:
        """Validate parameters, construct a CalibrationProfile, register it, and persist to disk."""
        if not profile_name.strip():
            raise ValueError("Calibration profile name cannot be empty.")
        if reference_distance <= 0:
            raise ValueError("Known physical reference distance must be strictly positive.")
        if pixel_distance <= 0:
            raise ValueError("Measured pixel distance must be strictly positive.")
        if unit == MeasurementUnit.PIXEL:
            raise ValueError("Calibration profile must use a physical measurement unit (µm, mm, cm, in, mil).")

        self._version_counter += 1
        profile = CalibrationProfile(
            profile_name=profile_name.strip(),
            reference_distance=float(reference_distance),
            pixel_distance=float(pixel_distance),
            unit=unit,
            camera_identifier=camera_identifier,
            resolution=resolution,
            magnification=magnification.strip(),
            notes=notes.strip(),
            status="Valid",
            working_distance_mm=working_distance_mm,
            scale_x_um_per_pixel=scale_x_um_per_pixel,
            scale_y_um_per_pixel=scale_y_um_per_pixel,
            calibration_method=calibration_method,
            reference_type=reference_type,
            reference_dimensions=dict(reference_dimensions or {"known_distance": reference_distance, "unit": unit.value}),
            validation_status=CalibrationStatus.VALID.value,
            version=self._version_counter,
            transformation_matrix=transformation_matrix,
        )
        self.register_profile(profile, set_active=set_active, save=save)
        return profile

    def create_anisotropic_manual_profile(
        self,
        profile_name: str,
        *,
        point_x1: Point2D,
        point_x2: Point2D,
        known_distance_x: float,
        point_y1: Point2D,
        point_y2: Point2D,
        known_distance_y: float,
        unit: MeasurementUnit = MeasurementUnit.MICROMETER,
        camera_identifier: str = "Static File",
        resolution: tuple[int, int] = (0, 0),
        working_distance_mm: float | None = None,
        set_active: bool = True,
        save: bool = True,
    ) -> CalibrationProfile:
        """Create a manual calibration profile with separate X and Y physical scales."""
        if unit == MeasurementUnit.PIXEL:
            raise ValueError("Physical calibration unit cannot be PIXEL.")
        px_x = point_x1.distance_to(point_x2)
        px_y = point_y1.distance_to(point_y2)
        if px_x <= 0 or px_y <= 0:
            raise ValueError("X and Y pixel reference distances must be strictly positive.")
        if known_distance_x <= 0 or known_distance_y <= 0:
            raise ValueError("Known X and Y physical distances must be strictly positive.")

        um_mult = unit_to_um_factor(unit)
        sx_um = (known_distance_x * um_mult) / px_x
        sy_um = (known_distance_y * um_mult) / px_y

        return self.create_profile(
            profile_name=profile_name,
            reference_distance=known_distance_x,
            pixel_distance=px_x,
            unit=unit,
            camera_identifier=camera_identifier,
            resolution=resolution,
            working_distance_mm=working_distance_mm,
            scale_x_um_per_pixel=sx_um,
            scale_y_um_per_pixel=sy_um,
            calibration_method=CalibrationMode.MANUAL.value,
            reference_type="anisotropic_xy_standard",
            reference_dimensions={
                "known_distance_x": known_distance_x,
                "known_distance_y": known_distance_y,
                "pixel_distance_x": px_x,
                "pixel_distance_y": px_y,
                "unit": unit.value,
            },
            set_active=set_active,
            save=save,
        )

    def register_profile(
        self,
        profile: CalibrationProfile,
        set_active: bool = False,
        save: bool = True,
    ) -> None:
        """Store a calibration profile in the engine and optionally persist to disk."""
        _ = profile.calibration_factor  # Validate positive reference & pixel distances
        self._profiles[profile.profile_id] = profile
        self.working_distance_curve.rebuild_from_profiles(self.profiles)
        if set_active:
            self._activate_profile_internal(profile, reference_verified=True)
        if save:
            self.save_profiles()

    def _activate_profile_internal(
        self,
        profile: CalibrationProfile,
        *,
        reference_verified: bool = True,
        reference_quality: float | None = 1.0,
        is_profile_estimated: bool = False,
    ) -> CalibrationSnapshot:
        self._active_profile_id = profile.profile_id
        self._version_counter = max(self._version_counter + 1, profile.version)
        self._status = CalibrationStatus.VALID
        self._status_message = (
            f"Valid ({profile.profile_name}: X={profile.effective_scale_x_um_per_pixel:.4f} µm/px, "
            f"Y={profile.effective_scale_y_um_per_pixel:.4f} µm/px)"
        )
        opt_cfg = profile.optical_configuration()
        self.optical_manager.record_validated_baseline(
            opt_cfg,
            reference_verified=reference_verified,
        )
        snap = profile.to_snapshot(
            version=self._version_counter,
            calibration_status=CalibrationStatus.VALID,
            reference_quality=reference_quality,
            is_profile_estimated=is_profile_estimated,
        )
        self._active_snapshot = snap
        self._history.append(snap)
        self._last_valid_reference_mono = time.monotonic()
        return snap

    # ------------------------------------------------------------------
    # Multi-Reference Automatic & Hybrid Calibration (Sections 4.2, 5, 9)
    # ------------------------------------------------------------------

    def calibrate_from_multi_reference(
        self,
        detection_or_image: MultiReferenceDetectionResult | npt.NDArray[np.uint8],
        *,
        known_pitch_um: float = 100.0,
        known_pitch_y_um: float | None = None,
        camera_id: str = "USB Microscope",
        resolution: tuple[int, int] | None = None,
        working_distance_mm: float | None = None,
        allow_affine: bool = True,
        save_profile_name: str | None = None,
    ) -> MultiReferenceDetectionResult:
        """Process a multi-reference detection result or frame and update calibration state."""
        if isinstance(detection_or_image, np.ndarray):
            if resolution is None:
                h, w = detection_or_image.shape[:2]
                resolution = (w, h)
            det = self.reference_detector.detect_from_image(
                detection_or_image,
                known_pitch_um=known_pitch_um,
                known_pitch_y_um=known_pitch_y_um,
                allow_affine=allow_affine,
            )
        else:
            det = detection_or_image
            if resolution is None:
                resolution = self.optical_manager.current_configuration.resolution

        self._last_detection = det
        now_mono = time.monotonic()

        # Check optical comparison against baseline
        self.optical_manager.update_current_configuration(
            camera_id=camera_id,
            resolution=resolution,
            working_distance_mm=working_distance_mm,
        )
        opt_comp = self.optical_manager.evaluate_against_baseline()

        if not det.quality.is_valid:
            # Handle temporary reference loss vs invalidation
            elapsed_since_valid = (
                (now_mono - self._last_valid_reference_mono)
                if self._last_valid_reference_mono is not None
                else 999.0
            )
            new_status, msg = CalibrationValidator.evaluate_state_transition(
                current_status=self._status,
                has_active_calibration=self._active_snapshot is not None,
                reference_detected_valid=False,
                seconds_since_last_reference=elapsed_since_valid,
                grace_period_sec=self.reference_grace_period_sec,
                optical_comparison=opt_comp,
            )
            self._status = new_status
            self._status_message = det.quality.invalid_reason or msg
            return det

        # Valid multi-reference detection!
        self._last_valid_reference_mono = now_mono

        # If in HYBRID mode or a profile/working-distance expectation exists, run Calibration Fusion
        expected_scale_um: float | None = None
        if self.active_profile is not None:
            expected_scale_um = self.active_profile.effective_scale_x_um_per_pixel
        elif working_distance_mm is not None and self.working_distance_curve.points:
            try:
                wd_est = self.working_distance_curve.estimate_scale(working_distance_mm)
                expected_scale_um = wd_est.scale_x_um_per_pixel
            except ValueError:
                expected_scale_um = None

        if self._mode == CalibrationMode.HYBRID and expected_scale_um is not None:
            fusion = CalibrationValidator.fuse_profile_and_reference(
                profile_expected_scale_um=expected_scale_um,
                reference_detected_scale_um=det.isotropic_scale_um_per_pixel,
                reference_quality_valid=det.quality.is_valid,
                tolerance_percent=self.fusion_tolerance_percent,
            )
            self._last_fusion = fusion
            if not fusion.within_tolerance:
                self._status = CalibrationStatus.SUSPECTED_CHANGE
                self._status_message = fusion.summary_text
                return det
        else:
            self._last_fusion = None

        # Check for unexpected scale variation if previously calibrated in Automatic mode
        if (
            self._mode == CalibrationMode.AUTOMATIC
            and self._active_snapshot is not None
            and self._status == CalibrationStatus.VALID
            and not opt_comp.has_known_configuration_change
        ):
            prev_scale = self._active_snapshot.isotropic_scale_um_per_pixel
            pct_shift = abs(det.isotropic_scale_um_per_pixel - prev_scale) / prev_scale * 100.0
            if pct_shift > self.fusion_tolerance_percent * 2.5:
                self._status = CalibrationStatus.SUSPECTED_CHANGE
                self._status_message = (
                    f"Suspected magnification change: detected scale shifted by {pct_shift:.2f}% "
                    f"({prev_scale:.4f} → {det.isotropic_scale_um_per_pixel:.4f} µm/px). Revalidate to confirm."
                )
                return det

        # Create/update validated snapshot (and optional profile)
        self._version_counter += 1
        mat_tuple = (
            tuple(tuple(float(v) for v in row) for row in det.spatial_fit.transformation_matrix)
            if det.spatial_fit.transformation_matrix is not None
            else None
        )

        if save_profile_name:
            prof = self.create_profile(
                profile_name=save_profile_name,
                reference_distance=known_pitch_um,
                pixel_distance=known_pitch_um / det.scale_x_um_per_pixel,
                unit=MeasurementUnit.MICROMETER,
                camera_identifier=camera_id,
                resolution=resolution or (0, 0),
                working_distance_mm=working_distance_mm,
                scale_x_um_per_pixel=det.scale_x_um_per_pixel,
                scale_y_um_per_pixel=det.scale_y_um_per_pixel,
                calibration_method=self._mode.value,
                reference_type="multi_reference_grid",
                reference_dimensions={
                    "known_pitch_um": known_pitch_um,
                    "accepted_references": det.quality.accepted_count,
                    "transform_model": det.spatial_fit.transform_model,
                },
                transformation_matrix=det.spatial_fit.transformation_matrix,
                set_active=True,
                save=True,
            )
            prof.validation_error = det.quality.residual_error_um
            self.save_profiles()
        else:
            snap = CalibrationSnapshot(
                calibration_id=f"AUTO-{self._version_counter:04d}",
                version=self._version_counter,
                scale_x_um_per_pixel=det.scale_x_um_per_pixel,
                scale_y_um_per_pixel=det.scale_y_um_per_pixel,
                transformation_matrix=mat_tuple,
                calibration_method=self._mode.value,
                calibration_status=CalibrationStatus.VALID.value,
                camera_id=camera_id,
                image_resolution=resolution or (0, 0),
                working_distance_mm=working_distance_mm,
                reference_quality=det.quality.detection_confidence,
                timestamp=det.quality.timestamp,
                profile_id=self._active_profile_id,
                is_profile_estimated=False,
            )
            self._active_snapshot = snap
            self._history.append(snap)
            self._status = CalibrationStatus.VALID
            opt_cfg = OpticalConfiguration(
                camera_id=camera_id,
                resolution_width=resolution[0] if resolution else 0,
                resolution_height=resolution[1] if resolution else 0,
                working_distance_mm=working_distance_mm,
                calibration_profile_id=self._active_profile_id,
                calibration_scale_um_per_pixel=det.scale_x_um_per_pixel,
            )
            self.optical_manager.record_validated_baseline(opt_cfg, reference_verified=True)
            self._status_message = (
                f"Multi-Reference Valid ({det.quality.accepted_count}/{det.quality.detected_count} refs, "
                f"X={det.scale_x_um_per_pixel:.4f}, Y={det.scale_y_um_per_pixel:.4f} µm/px, "
                f"CV={det.quality.scale_variation_cv * 100.0:.2f}%)"
            )

        return det

    def confirm_suspected_change_or_revalidate(self) -> CalibrationSnapshot | None:
        """Accept the latest valid multi-reference detection or re-verify active profile."""
        if self._last_detection is not None and self._last_detection.quality.is_valid:
            det = self._last_detection
            self._version_counter += 1
            res = self.optical_manager.current_configuration.resolution
            cam_id = self.optical_manager.current_configuration.camera_id
            wd = self.optical_manager.current_configuration.working_distance_mm
            mat_tuple = (
                tuple(tuple(float(v) for v in row) for row in det.spatial_fit.transformation_matrix)
                if det.spatial_fit.transformation_matrix is not None
                else None
            )
            snap = CalibrationSnapshot(
                calibration_id=f"REVAL-{self._version_counter:04d}",
                version=self._version_counter,
                scale_x_um_per_pixel=det.scale_x_um_per_pixel,
                scale_y_um_per_pixel=det.scale_y_um_per_pixel,
                transformation_matrix=mat_tuple,
                calibration_method=self._mode.value,
                calibration_status=CalibrationStatus.VALID.value,
                camera_id=cam_id,
                image_resolution=res,
                working_distance_mm=wd,
                reference_quality=det.quality.detection_confidence,
                timestamp=datetime.now(timezone.utc),
                profile_id=self._active_profile_id,
            )
            self._active_snapshot = snap
            self._history.append(snap)
            self._status = CalibrationStatus.VALID
            self._last_valid_reference_mono = time.monotonic()
            self.optical_manager.record_validated_baseline(
                self.optical_manager.current_configuration,
                reference_verified=True,
            )
            self._status_message = (
                f"Revalidated from reference: X={det.scale_x_um_per_pixel:.4f}, "
                f"Y={det.scale_y_um_per_pixel:.4f} µm/px."
            )
            return snap

        if self.active_profile is not None:
            curr = self.optical_manager.current_configuration
            val = CalibrationValidator.validate_for_context(
                self.active_profile,
                camera_identifier=curr.camera_id,
                resolution=curr.resolution,
                working_distance_mm=curr.working_distance_mm,
            )
            if val.is_valid:
                return self._activate_profile_internal(self.active_profile, reference_verified=True)
            self._status = val.status
            self._status_message = " | ".join(val.warnings)
        return None

    # ------------------------------------------------------------------
    # Optical Configuration & Working Distance Tracking (Sections 3 & 8)
    # ------------------------------------------------------------------

    def notify_optical_context_changed(
        self,
        *,
        camera_id: str | None = None,
        resolution: tuple[int, int] | None = None,
        digital_zoom: float | None = None,
        crop_region: dict[str, int] | None = None,
        working_distance_mm: float | None = None,
        clear_working_distance: bool = False,
    ) -> OpticalConfigurationComparison:
        """Update optical parameters and immediately transition calibration validity state."""
        self.optical_manager.update_current_configuration(
            camera_id=camera_id,
            resolution=resolution,
            digital_zoom=digital_zoom,
            crop_region=crop_region,
            working_distance_mm=working_distance_mm,
            clear_working_distance=clear_working_distance,
        )
        comp = self.optical_manager.evaluate_against_baseline()
        if self._active_snapshot is None and self.active_profile is None:
            self._status = CalibrationStatus.UNCALIBRATED
            self._status_message = "Uncalibrated — Physical measurements disabled."
            return comp

        if comp.has_known_configuration_change:
            if "resolution" in comp.changed_fields and len(comp.changed_fields) == 1:
                self._status = CalibrationStatus.REVALIDATION_REQUIRED
            else:
                self._status = CalibrationStatus.INVALID
            self._status_message = " | ".join(comp.warnings)
        elif comp.has_suspected_optical_change:
            if "working_distance_mm" in comp.changed_fields:
                self._status = CalibrationStatus.REVALIDATION_REQUIRED
            else:
                self._status = CalibrationStatus.SUSPECTED_CHANGE
            self._status_message = " | ".join(comp.warnings)

        return comp

    def estimate_from_working_distance(
        self,
        working_distance_mm: float,
        *,
        camera_id: str | None = None,
        resolution: tuple[int, int] | None = None,
        activate_estimated_snapshot: bool = False,
    ) -> WorkingDistanceEstimate:
        """Estimate physical scale from the validated working-distance curve (Section 8).

        Never extrapolates outside the measured working-distance range.
        Marks the result as profile-estimated (`is_profile_estimated=True`).
        """
        self.working_distance_curve.rebuild_from_profiles(
            self.profiles,
            camera_id=camera_id,
            resolution=resolution,
        )
        est = self.working_distance_curve.estimate_scale(working_distance_mm)
        if activate_estimated_snapshot:
            self._version_counter += 1
            curr = self.optical_manager.update_current_configuration(
                camera_id=camera_id,
                resolution=resolution,
                working_distance_mm=working_distance_mm,
                calibration_profile_id=est.matched_profile_id,
                calibration_scale_um_per_pixel=est.scale_x_um_per_pixel,
            )
            snap = CalibrationSnapshot(
                calibration_id=est.matched_profile_id or f"WD-EST-{self._version_counter:04d}",
                version=self._version_counter,
                scale_x_um_per_pixel=est.scale_x_um_per_pixel,
                scale_y_um_per_pixel=est.scale_y_um_per_pixel,
                transformation_matrix=None,
                calibration_method=CalibrationMode.PROFILE.value,
                calibration_status=CalibrationStatus.VALID.value,
                camera_id=curr.camera_id,
                image_resolution=curr.resolution,
                working_distance_mm=working_distance_mm,
                reference_quality=None,
                timestamp=datetime.now(timezone.utc),
                profile_id=est.matched_profile_id,
                is_profile_estimated=True,
            )
            self._active_snapshot = snap
            self._history.append(snap)
            self._status = CalibrationStatus.VALID
            self.optical_manager.record_validated_baseline(curr, reference_verified=False)
            self._status_message = (
                f"Profile-Estimated at WD={working_distance_mm:.1f} mm: "
                f"{est.scale_x_um_per_pixel:.4f} µm/px (Verify with physical reference)"
            )
        return est

    # ------------------------------------------------------------------
    # Profile CRUD & Persistence
    # ------------------------------------------------------------------

    def delete_profile(self, profile_id: str, save: bool = True) -> bool:
        """Remove a calibration profile by ID."""
        if profile_id not in self._profiles:
            return False
        del self._profiles[profile_id]
        self.working_distance_curve.rebuild_from_profiles(self.profiles)
        if self._active_profile_id == profile_id:
            self.reset_calibration(save=False)
        if save:
            self.save_profiles()
        return True

    def get_profile(self, profile_id: str) -> CalibrationProfile | None:
        """Retrieve a profile by ID."""
        return self._profiles.get(profile_id)

    def set_active_profile(self, profile_id: str | None, save: bool = True) -> CalibrationProfile | None:
        """Activate a stored calibration profile by ID, or switch to uncalibrated mode if None."""
        if profile_id is None or profile_id == "":
            self.reset_calibration(save=save)
            return None
        if profile_id not in self._profiles:
            raise KeyError(f"Calibration profile '{profile_id}' not found.")
        prof = self._profiles[profile_id]
        self._activate_profile_internal(prof, reference_verified=True)
        if save:
            self.save_profiles()
        return prof

    def reset_calibration(self, *, save: bool = True) -> None:
        """Clear active calibration and return to UNCALIBRATED pixel-only state."""
        self._active_profile_id = None
        self._active_snapshot = None
        self._status = CalibrationStatus.UNCALIBRATED
        self._status_message = "Uncalibrated — Measurements reported in Pixels (px) only."
        self._last_detection = None
        self._last_fusion = None
        self.optical_manager.clear_baseline()
        if save:
            self.save_profiles()

    def invalidate_calibration(self, reason: str, *, suspected_only: bool = False) -> None:
        """Mark the current calibration as INVALID or SUSPECTED_CHANGE so it cannot be silently reused."""
        self._status = (
            CalibrationStatus.SUSPECTED_CHANGE if suspected_only else CalibrationStatus.INVALID
        )
        self._status_message = reason
        self.optical_manager.flag_suspected_optical_change(reason)

    def load_profiles(self) -> list[CalibrationProfile]:
        """Load saved calibration profiles and active profile ID from JSON storage."""
        if not self.storage_path.exists():
            return []
        try:
            raw = json.loads(self.storage_path.read_text(encoding="utf-8"))
            items = raw.get("profiles", [])
            self._profiles.clear()
            for item in items:
                prof = CalibrationProfile.from_dict(item)
                self._profiles[prof.profile_id] = prof
                self._version_counter = max(self._version_counter, prof.version)

            self.working_distance_curve.rebuild_from_profiles(self.profiles)

            reticle_raw = raw.get("reticle_config")
            if isinstance(reticle_raw, dict):
                self.reticle_config = DigitalReticleConfig.from_dict(reticle_raw)

            active_id = raw.get("active_profile_id")
            if active_id in self._profiles:
                self._activate_profile_internal(self._profiles[active_id], reference_verified=True)
            else:
                self.reset_calibration(save=False)
            logger.info("Loaded %d calibration profile(s) from %s", len(self._profiles), self.storage_path)
            return list(self._profiles.values())
        except Exception as exc:
            logger.warning("Failed to load calibration profiles from %s: %s", self.storage_path, exc)
            return []

    def save_profiles(self) -> bool:
        """Persist all calibration profiles, active profile ID, and reticle settings to JSON storage."""
        try:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "active_profile_id": self._active_profile_id,
                "calibration_mode": self._mode.value,
                "reticle_config": self.reticle_config.to_dict(),
                "profiles": [p.to_dict() for p in self._profiles.values()],
            }
            self.storage_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            return True
        except Exception as exc:
            logger.error("Failed to save calibration profiles to %s: %s", self.storage_path, exc)
            return False

    # ------------------------------------------------------------------
    # Unit Conversion Utilities
    # ------------------------------------------------------------------

    @staticmethod
    def convert_unit(value: float, from_unit: MeasurementUnit, to_unit: MeasurementUnit) -> float:
        """Convert a linear physical value between supported metric/imperial units."""
        if from_unit == to_unit:
            return value
        if from_unit == MeasurementUnit.PIXEL or to_unit == MeasurementUnit.PIXEL:
            raise ValueError(
                "Cannot convert directly between PIXEL and physical units without a CalibrationProfile."
            )
        mm_value = value * UNIT_TO_MM_FACTOR[from_unit]
        return mm_value / UNIT_TO_MM_FACTOR[to_unit]

    @staticmethod
    def convert_area_unit(area_value: float, from_unit: MeasurementUnit, to_unit: MeasurementUnit) -> float:
        """Convert a 2D physical area value between squared physical units."""
        if from_unit == to_unit:
            return area_value
        if from_unit == MeasurementUnit.PIXEL or to_unit == MeasurementUnit.PIXEL:
            raise ValueError(
                "Cannot convert area between PIXEL and physical units without a CalibrationProfile."
            )
        linear_ratio = UNIT_TO_MM_FACTOR[from_unit] / UNIT_TO_MM_FACTOR[to_unit]
        return area_value * (linear_ratio * linear_ratio)
