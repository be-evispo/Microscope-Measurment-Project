"""Calibration validity, state machine, working-distance curve, and calibration fusion (Sections 7, 8, 9)."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Sequence

from core.calibration.calibration_models import CalibrationStatus
from core.calibration.calibration_profile import CalibrationProfile
from core.calibration.optical_configuration import (
    OpticalConfiguration,
    OpticalConfigurationComparison,
)


@dataclass(frozen=True)
class CalibrationValidationResult:
    """Result of checking whether a calibration profile matches current imaging conditions."""

    is_valid: bool
    warnings: tuple[str, ...]
    status: CalibrationStatus = CalibrationStatus.VALID


@dataclass(frozen=True)
class CalibrationVerificationReport:
    """Comparison of a measured reference against a known physical value."""

    expected_value: float
    measured_value: float
    absolute_error: float
    percentage_error: float


@dataclass(frozen=True)
class WorkingDistancePoint:
    """Single experimentally measured working-distance calibration point."""

    working_distance_mm: float
    scale_x_um_per_pixel: float
    scale_y_um_per_pixel: float
    profile_id: str | None = None


@dataclass(frozen=True)
class WorkingDistanceEstimate:
    """Estimated scale from a validated working-distance calibration curve."""

    working_distance_mm: float
    scale_x_um_per_pixel: float
    scale_y_um_per_pixel: float
    is_exact_profile_match: bool
    is_profile_estimated: bool = True
    matched_profile_id: str | None = None
    note: str = "Profile-estimated scale (working distance curve)"


@dataclass(frozen=True)
class CalibrationFusionReport:
    """Comparison between a profile/working-distance expected scale and a reference-detected scale (Section 9).

    Never blends conflicting calibration values: reference-derived scale takes priority
    when within tolerance; discrepancies beyond tolerance trigger SUSPECTED_CHANGE.
    """

    profile_expected_scale_um: float
    reference_detected_scale_um: float
    absolute_difference_um: float
    percentage_difference: float
    tolerance_percent: float
    within_tolerance: bool
    resulting_status: CalibrationStatus
    authoritative_scale_um: float | None
    summary_text: str


class WorkingDistanceCalibrationCurve:
    """Experimentally established Working Distance (mm) -> Physical Scale (µm/px) curve (Section 8).

    Rules:
    - Interpolation is restricted strictly to the experimentally validated working-distance range.
    - Extrapolation outside [min_wd, max_wd] is rejected with ValueError.
    - Never assumes a linear relationship across unmeasured ranges; uses piecewise monotone
      interpolation between measured calibration points.
    """

    def __init__(self, points: Sequence[WorkingDistancePoint] | None = None) -> None:
        self._points: list[WorkingDistancePoint] = []
        if points:
            for pt in points:
                self.add_point(
                    pt.working_distance_mm,
                    pt.scale_x_um_per_pixel,
                    pt.scale_y_um_per_pixel,
                    profile_id=pt.profile_id,
                )

    @property
    def points(self) -> tuple[WorkingDistancePoint, ...]:
        """Return measured working-distance points sorted by working_distance_mm."""
        return tuple(self._points)

    @property
    def validated_range_mm(self) -> tuple[float, float] | None:
        """Return (min_wd_mm, max_wd_mm) if at least one point exists, else None."""
        if not self._points:
            return None
        return (self._points[0].working_distance_mm, self._points[-1].working_distance_mm)

    def clear(self) -> None:
        self._points.clear()

    def rebuild_from_profiles(
        self,
        profiles: Sequence[CalibrationProfile],
        *,
        camera_id: str | None = None,
        resolution: tuple[int, int] | None = None,
    ) -> None:
        """Populate the working-distance curve from validated CalibrationProfiles that have working_distance_mm."""
        self._points.clear()
        for prof in profiles:
            if prof.working_distance_mm is None or prof.working_distance_mm <= 0:
                continue
            if (
                camera_id
                and prof.camera_identifier
                and prof.camera_identifier != "Unknown"
                and camera_id != "Unknown"
                and prof.camera_identifier != camera_id
            ):
                continue
            if (
                resolution is not None
                and resolution != (0, 0)
                and prof.resolution != (0, 0)
                and prof.resolution != resolution
            ):
                continue
            self.add_point(
                prof.working_distance_mm,
                prof.effective_scale_x_um_per_pixel,
                prof.effective_scale_y_um_per_pixel,
                profile_id=prof.profile_id,
            )

    def add_point(
        self,
        working_distance_mm: float,
        scale_x_um_per_pixel: float,
        scale_y_um_per_pixel: float | None = None,
        *,
        profile_id: str | None = None,
    ) -> WorkingDistancePoint:
        """Register an experimentally measured (working_distance_mm, scale_um_per_px) point."""
        if working_distance_mm <= 0:
            raise ValueError("Working distance (mm) must be strictly positive.")
        if scale_x_um_per_pixel <= 0:
            raise ValueError("Physical scale (µm/pixel) must be strictly positive.")
        sy = float(scale_y_um_per_pixel if scale_y_um_per_pixel is not None else scale_x_um_per_pixel)
        if sy <= 0:
            raise ValueError("Y physical scale (µm/pixel) must be strictly positive.")

        pt = WorkingDistancePoint(
            working_distance_mm=float(working_distance_mm),
            scale_x_um_per_pixel=float(scale_x_um_per_pixel),
            scale_y_um_per_pixel=sy,
            profile_id=profile_id,
        )
        # Replace existing entry at identical working distance (within 1e-4 mm)
        self._points = [
            existing
            for existing in self._points
            if not math.isclose(existing.working_distance_mm, pt.working_distance_mm, abs_tol=1e-4)
        ]
        self._points.append(pt)
        self._points.sort(key=lambda item: item.working_distance_mm)
        return pt

    def estimate_scale(self, working_distance_mm: float) -> WorkingDistanceEstimate:
        """Estimate physical scale at `working_distance_mm` within the validated range.

        Raises ValueError if no curve points exist or if `working_distance_mm` lies
        outside the experimentally validated [min_wd, max_wd] range (no extrapolation).
        """
        if working_distance_mm <= 0:
            raise ValueError("Working distance (mm) must be strictly positive.")
        if not self._points:
            raise ValueError("No working-distance calibration points available.")

        # Check exact match first
        for pt in self._points:
            if math.isclose(pt.working_distance_mm, working_distance_mm, abs_tol=1e-3):
                return WorkingDistanceEstimate(
                    working_distance_mm=working_distance_mm,
                    scale_x_um_per_pixel=pt.scale_x_um_per_pixel,
                    scale_y_um_per_pixel=pt.scale_y_um_per_pixel,
                    is_exact_profile_match=True,
                    is_profile_estimated=True,
                    matched_profile_id=pt.profile_id,
                    note=f"Profile match at WD={pt.working_distance_mm:.1f} mm (requires reference verification)",
                )

        if len(self._points) < 2:
            only = self._points[0]
            raise ValueError(
                f"Cannot interpolate working distance {working_distance_mm:.2f} mm from a single point "
                f"({only.working_distance_mm:.2f} mm). Extrapolation is prohibited."
            )

        min_wd = self._points[0].working_distance_mm
        max_wd = self._points[-1].working_distance_mm
        if working_distance_mm < min_wd or working_distance_mm > max_wd:
            raise ValueError(
                f"Working distance {working_distance_mm:.2f} mm is outside the validated range "
                f"[{min_wd:.2f} mm, {max_wd:.2f} mm]. Extrapolation is rejected."
            )

        # Piecewise PCHIP / monotone cubic Hermite interpolation inside [min_wd, max_wd]
        xs = [p.working_distance_mm for p in self._points]
        ys_x = [p.scale_x_um_per_pixel for p in self._points]
        ys_y = [p.scale_y_um_per_pixel for p in self._points]

        est_sx = self._pchip_interpolate(xs, ys_x, working_distance_mm)
        est_sy = self._pchip_interpolate(xs, ys_y, working_distance_mm)

        return WorkingDistanceEstimate(
            working_distance_mm=working_distance_mm,
            scale_x_um_per_pixel=est_sx,
            scale_y_um_per_pixel=est_sy,
            is_exact_profile_match=False,
            is_profile_estimated=True,
            matched_profile_id=None,
            note=(
                f"Profile-estimated scale interpolated at WD={working_distance_mm:.1f} mm "
                f"within [{min_wd:.1f}, {max_wd:.1f}] mm."
            ),
        )

    @staticmethod
    def _pchip_interpolate(xs: list[float], ys: list[float], x_eval: float) -> float:
        """Fritsch-Carlson monotone piecewise cubic Hermite interpolation."""
        n = len(xs)
        if n == 2:
            t = (x_eval - xs[0]) / (xs[1] - xs[0])
            return ys[0] + t * (ys[1] - ys[0])

        h = [xs[i + 1] - xs[i] for i in range(n - 1)]
        delta = [(ys[i + 1] - ys[i]) / h[i] for i in range(n - 1)]

        # Compute tangents d_i preserving monotonicity
        d = [0.0] * n
        for i in range(1, n - 1):
            if delta[i - 1] * delta[i] <= 0:
                d[i] = 0.0
            else:
                w1 = 2.0 * h[i] + h[i - 1]
                w2 = h[i] + 2.0 * h[i - 1]
                d[i] = (w1 + w2) / (w1 / delta[i - 1] + w2 / delta[i])

        # Endpoint slopes
        d0 = ((2.0 * h[0] + h[1]) * delta[0] - h[0] * delta[1]) / (h[0] + h[1])
        if d0 * delta[0] <= 0:
            d0 = 0.0
        elif (delta[0] * delta[1] <= 0) and (abs(d0) > abs(3.0 * delta[0])):
            d0 = 3.0 * delta[0]
        d[0] = d0

        dn = ((2.0 * h[-1] + h[-2]) * delta[-1] - h[-1] * delta[-2]) / (h[-1] + h[-2])
        if dn * delta[-1] <= 0:
            dn = 0.0
        elif (delta[-1] * delta[-2] <= 0) and (abs(dn) > abs(3.0 * delta[-1])):
            dn = 3.0 * delta[-1]
        d[-1] = dn

        # Locate interval [xs[k], xs[k+1]]
        k = 0
        for i in range(n - 1):
            if xs[i] <= x_eval <= xs[i + 1]:
                k = i
                break

        hk = h[k]
        t = (x_eval - xs[k]) / hk
        t2 = t * t
        t3 = t2 * t
        h00 = 2.0 * t3 - 3.0 * t2 + 1.0
        h10 = t3 - 2.0 * t2 + t
        h01 = -2.0 * t3 + 3.0 * t2
        h11 = t3 - t2
        return float(h00 * ys[k] + h10 * hk * d[k] + h01 * ys[k + 1] + h11 * hk * d[k + 1])


class CalibrationValidator:
    """Validates imaging consistency, evaluates calibration state transitions, and fuses profile + reference scales."""

    @staticmethod
    def validate_for_context(
        profile: CalibrationProfile | None,
        camera_identifier: str,
        resolution: tuple[int, int],
        *,
        working_distance_mm: float | None = None,
        optical_comparison: OpticalConfigurationComparison | None = None,
    ) -> CalibrationValidationResult:
        """Check whether the calibration profile matches the active camera, resolution, and optical context."""
        if profile is None:
            return CalibrationValidationResult(
                is_valid=False,
                warnings=("No active calibration profile selected (Uncalibrated Pixel Mode).",),
                status=CalibrationStatus.UNCALIBRATED,
            )
        warnings: list[str] = []
        status = CalibrationStatus.VALID

        if (
            profile.camera_identifier
            and camera_identifier
            and profile.camera_identifier != "Unknown"
            and profile.camera_identifier != camera_identifier
        ):
            warnings.append(
                f"Camera mismatch: profile calibrated on '{profile.camera_identifier}', "
                f"active source is '{camera_identifier}'."
            )
            status = CalibrationStatus.INVALID

        if (
            profile.resolution != (0, 0)
            and resolution != (0, 0)
            and profile.resolution != resolution
        ):
            warnings.append(
                f"Resolution mismatch: profile calibrated at {profile.resolution[0]}x{profile.resolution[1]}, "
                f"active image is {resolution[0]}x{resolution[1]}."
            )
            status = CalibrationStatus.REVALIDATION_REQUIRED

        if (
            profile.working_distance_mm is not None
            and working_distance_mm is not None
            and not math.isclose(profile.working_distance_mm, working_distance_mm, abs_tol=0.1)
        ):
            warnings.append(
                f"Working distance mismatch: profile calibrated at {profile.working_distance_mm:.1f} mm, "
                f"current WD is {working_distance_mm:.1f} mm."
            )
            if status == CalibrationStatus.VALID:
                status = CalibrationStatus.REVALIDATION_REQUIRED

        if optical_comparison is not None:
            if optical_comparison.has_known_configuration_change:
                for w in optical_comparison.warnings:
                    if w not in warnings:
                        warnings.append(w)
                status = CalibrationStatus.INVALID
            elif optical_comparison.has_suspected_optical_change:
                for w in optical_comparison.warnings:
                    if w not in warnings:
                        warnings.append(w)
                if status == CalibrationStatus.VALID:
                    status = CalibrationStatus.SUSPECTED_CHANGE

        return CalibrationValidationResult(
            is_valid=len(warnings) == 0,
            warnings=tuple(warnings),
            status=status if warnings else CalibrationStatus.VALID,
        )

    @staticmethod
    def verify_measurement(expected_value: float, measured_value: float) -> CalibrationVerificationReport:
        """Compare a measured physical value against a known reference standard."""
        if expected_value <= 0:
            raise ValueError("Expected physical reference value must be positive.")
        abs_error = measured_value - expected_value
        pct_error = (abs(abs_error) / expected_value) * 100.0
        return CalibrationVerificationReport(
            expected_value=expected_value,
            measured_value=measured_value,
            absolute_error=abs_error,
            percentage_error=pct_error,
        )

    @staticmethod
    def fuse_profile_and_reference(
        profile_expected_scale_um: float,
        reference_detected_scale_um: float,
        *,
        reference_quality_valid: bool = True,
        tolerance_percent: float = 2.0,
    ) -> CalibrationFusionReport:
        """Compare a profile/WD expected scale against a reference-detected scale (Section 9).

        Rules:
        - Do NOT blend conflicting calibration values.
        - Reference-derived measurement is the primary source when detection quality is valid
          and discrepancy is within tolerance.
        - If both sources disagree beyond `tolerance_percent`, mark status as SUSPECTED_CHANGE
          and block unverified physical measurements.
        """
        if profile_expected_scale_um <= 0 or reference_detected_scale_um <= 0:
            raise ValueError("Profile and reference scales (µm/pixel) must be strictly positive.")

        abs_diff = abs(reference_detected_scale_um - profile_expected_scale_um)
        pct_diff = (abs_diff / profile_expected_scale_um) * 100.0

        if not reference_quality_valid:
            return CalibrationFusionReport(
                profile_expected_scale_um=profile_expected_scale_um,
                reference_detected_scale_um=reference_detected_scale_um,
                absolute_difference_um=abs_diff,
                percentage_difference=pct_diff,
                tolerance_percent=tolerance_percent,
                within_tolerance=False,
                resulting_status=CalibrationStatus.REVALIDATION_REQUIRED,
                authoritative_scale_um=None,
                summary_text=(
                    f"Reference detection quality unreliable (Diff: {pct_diff:.2f}%). "
                    "Calibration not updated."
                ),
            )

        within_tol = pct_diff <= tolerance_percent
        if within_tol:
            return CalibrationFusionReport(
                profile_expected_scale_um=profile_expected_scale_um,
                reference_detected_scale_um=reference_detected_scale_um,
                absolute_difference_um=abs_diff,
                percentage_difference=pct_diff,
                tolerance_percent=tolerance_percent,
                within_tolerance=True,
                resulting_status=CalibrationStatus.VALID,
                authoritative_scale_um=reference_detected_scale_um,
                summary_text=(
                    f"Profile: {profile_expected_scale_um:.4f} µm/px | "
                    f"Reference: {reference_detected_scale_um:.4f} µm/px | "
                    f"Diff: {pct_diff:.2f}% (VALID ≤ {tolerance_percent:.1f}%)"
                ),
            )

        return CalibrationFusionReport(
            profile_expected_scale_um=profile_expected_scale_um,
            reference_detected_scale_um=reference_detected_scale_um,
            absolute_difference_um=abs_diff,
            percentage_difference=pct_diff,
            tolerance_percent=tolerance_percent,
            within_tolerance=False,
            resulting_status=CalibrationStatus.SUSPECTED_CHANGE,
            authoritative_scale_um=None,
            summary_text=(
                f"⚠ Scale Discrepancy: Profile expected {profile_expected_scale_um:.4f} µm/px vs "
                f"Reference detected {reference_detected_scale_um:.4f} µm/px "
                f"({pct_diff:.2f}% > {tolerance_percent:.1f}% tolerance). Inspect optics or recalibrate."
            ),
        )

    @staticmethod
    def evaluate_state_transition(
        *,
        current_status: CalibrationStatus,
        has_active_calibration: bool,
        reference_detected_valid: bool | None = None,
        reference_scale_um: float | None = None,
        previous_scale_um: float | None = None,
        seconds_since_last_reference: float = 0.0,
        grace_period_sec: float = 3.0,
        optical_comparison: OpticalConfigurationComparison | None = None,
        scale_variation_tolerance_pct: float = 2.0,
    ) -> tuple[CalibrationStatus, str]:
        """Evaluate the CalibrationStatus state machine according to Section 7 validation rules."""
        # 1. Optical configuration known change check
        if optical_comparison is not None and optical_comparison.has_known_configuration_change:
            if "resolution" in optical_comparison.changed_fields and len(optical_comparison.changed_fields) == 1:
                return (
                    CalibrationStatus.REVALIDATION_REQUIRED,
                    "Camera resolution changed; recalibration or compatible profile validation required.",
                )
            return (
                CalibrationStatus.INVALID,
                "Optical configuration changed: " + " ".join(optical_comparison.warnings),
            )

        # 2. Valid reference detected in current frame
        if reference_detected_valid is True and reference_scale_um is not None and reference_scale_um > 0:
            if previous_scale_um is not None and previous_scale_um > 0:
                pct_shift = abs(reference_scale_um - previous_scale_um) / previous_scale_um * 100.0
                if pct_shift > scale_variation_tolerance_pct:
                    return (
                        CalibrationStatus.SUSPECTED_CHANGE,
                        f"Unexpected scale variation detected ({pct_shift:.2f}% shift from {previous_scale_um:.4f} to {reference_scale_um:.4f} µm/px).",
                    )
            return (
                CalibrationStatus.VALID,
                f"Reference verified ({reference_scale_um:.4f} µm/px).",
            )

        # 3. Reference temporarily lost or unreliable during live tracking
        if reference_detected_valid is False:
            if not has_active_calibration:
                return (
                    CalibrationStatus.UNCALIBRATED,
                    "No valid calibration reference detected.",
                )
            if optical_comparison is not None and (
                optical_comparison.has_known_configuration_change
                or optical_comparison.has_suspected_optical_change
            ):
                return (
                    CalibrationStatus.INVALID,
                    "Reference lost and optical configuration changed; calibration invalidated.",
                )
            if seconds_since_last_reference <= grace_period_sec and current_status == CalibrationStatus.VALID:
                return (
                    CalibrationStatus.VALID,
                    f"Reference temporarily obscured; preserving last valid calibration (grace period {seconds_since_last_reference:.1f}/{grace_period_sec:.1f}s).",
                )
            return (
                CalibrationStatus.REVALIDATION_REQUIRED,
                "Physical reference lost beyond grace period; revalidation required.",
            )

        # 4. Suspected optical / working-distance change without live reference
        if optical_comparison is not None and optical_comparison.has_suspected_optical_change:
            if "working_distance_mm" in optical_comparison.changed_fields:
                return (
                    CalibrationStatus.REVALIDATION_REQUIRED,
                    "Working distance changed; validate against a profile or recalibrate.",
                )
            return (
                CalibrationStatus.SUSPECTED_CHANGE,
                " ".join(optical_comparison.warnings) or "Suspected optical magnification change.",
            )

        if not has_active_calibration:
            return (
                CalibrationStatus.UNCALIBRATED,
                "No calibration available; physical measurements disabled.",
            )

        return (current_status, "Calibration state unchanged.")
