"""Optical Configuration Manager and configuration fingerprinting (Section 3).

Tracks camera and optical parameters that affect physical calibration validity,
distinguishing between:
1. Known configuration changes (camera ID, resolution, digital zoom, crop region, image transforms).
2. Suspected optical changes (working distance shift, manual lens movement, scale discrepancy).
3. Verified calibration validity (explicitly validated against a physical reference or profile).

Never assumes that an unchanged camera fingerprint alone guarantees unchanged optical magnification.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
from typing import Any


@dataclass(frozen=True)
class OpticalConfiguration:
    """Fingerprint of camera and optical setup parameters at a point in time."""

    camera_id: str = "Unknown"
    resolution_width: int = 0
    resolution_height: int = 0
    digital_zoom: float = 1.0
    crop_region: dict[str, int] | None = None
    working_distance_mm: float | None = None
    calibration_profile_id: str | None = None
    calibration_scale_um_per_pixel: float | None = None
    image_transform: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.digital_zoom <= 0:
            raise ValueError("Digital zoom must be strictly positive.")
        if self.working_distance_mm is not None and self.working_distance_mm <= 0:
            raise ValueError("Working distance (mm) must be strictly positive when provided.")

    @property
    def resolution(self) -> tuple[int, int]:
        """Return (width, height) resolution tuple."""
        return (int(self.resolution_width), int(self.resolution_height))

    def fingerprint_hash(self) -> str:
        """Compute deterministic SHA-256 hex digest of the optical configuration."""
        payload = {
            "camera_id": self.camera_id,
            "resolution_width": int(self.resolution_width),
            "resolution_height": int(self.resolution_height),
            "digital_zoom": round(float(self.digital_zoom), 6),
            "crop_region": self.crop_region,
            "working_distance_mm": (
                round(float(self.working_distance_mm), 4)
                if self.working_distance_mm is not None
                else None
            ),
            "calibration_profile_id": self.calibration_profile_id,
            "image_transform": self.image_transform,
        }
        serialized = json.dumps(payload, sort_keys=True)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        """Serialize OpticalConfiguration to a JSON-compatible dictionary."""
        return {
            "camera_id": self.camera_id,
            "resolution_width": int(self.resolution_width),
            "resolution_height": int(self.resolution_height),
            "digital_zoom": float(self.digital_zoom),
            "crop_region": dict(self.crop_region) if self.crop_region is not None else None,
            "working_distance_mm": (
                float(self.working_distance_mm) if self.working_distance_mm is not None else None
            ),
            "calibration_profile_id": self.calibration_profile_id,
            "calibration_scale_um_per_pixel": (
                float(self.calibration_scale_um_per_pixel)
                if self.calibration_scale_um_per_pixel is not None
                else None
            ),
            "image_transform": (
                dict(self.image_transform) if self.image_transform is not None else None
            ),
            "fingerprint_hash": self.fingerprint_hash(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> OpticalConfiguration:
        """Hydrate OpticalConfiguration from a dictionary."""
        wd = data.get("working_distance_mm")
        scale = data.get("calibration_scale_um_per_pixel")
        return cls(
            camera_id=str(data.get("camera_id", "Unknown")),
            resolution_width=int(data.get("resolution_width", 0)),
            resolution_height=int(data.get("resolution_height", 0)),
            digital_zoom=float(data.get("digital_zoom", 1.0)),
            crop_region=data.get("crop_region"),
            working_distance_mm=float(wd) if wd is not None else None,
            calibration_profile_id=data.get("calibration_profile_id"),
            calibration_scale_um_per_pixel=float(scale) if scale is not None else None,
            image_transform=data.get("image_transform"),
        )


@dataclass(frozen=True)
class OpticalConfigurationComparison:
    """Detailed comparison between a validated baseline configuration and current setup."""

    has_known_configuration_change: bool
    has_suspected_optical_change: bool
    is_verified_valid: bool
    changed_fields: tuple[str, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)
    recommended_scale_multiplier: float | None = None


class OpticalConfigurationManager:
    """Tracks active camera/optical configuration and evaluates changes against a calibrated baseline."""

    def __init__(self) -> None:
        self._current: OpticalConfiguration = OpticalConfiguration()
        self._validated_baseline: OpticalConfiguration | None = None
        self._reference_verified: bool = False
        self._suspected_manual_lens_change: bool = False
        self._suspected_reason: str = ""

    @property
    def current_configuration(self) -> OpticalConfiguration:
        """Return the current optical configuration state."""
        return self._current

    @property
    def validated_baseline(self) -> OpticalConfiguration | None:
        """Return the optical configuration captured at the last validated calibration."""
        return self._validated_baseline

    @property
    def is_reference_verified(self) -> bool:
        """Return True only if the current optical state has been verified against a reference."""
        return self._reference_verified and not self._suspected_manual_lens_change

    def update_current_configuration(
        self,
        *,
        camera_id: str | None = None,
        resolution: tuple[int, int] | None = None,
        digital_zoom: float | None = None,
        crop_region: dict[str, int] | None = None,
         clear_crop_region: bool = False,
        working_distance_mm: float | None = None,
        clear_working_distance: bool = False,
        calibration_profile_id: str | None = None,
        clear_profile_id: bool = False,
        calibration_scale_um_per_pixel: float | None = None,
        image_transform: dict[str, Any] | None = None,
    ) -> OpticalConfiguration:
        """Update one or more fields on the active OpticalConfiguration."""
        cam = camera_id if camera_id is not None else self._current.camera_id
        res_w = resolution[0] if resolution is not None else self._current.resolution_width
        res_h = resolution[1] if resolution is not None else self._current.resolution_height
        dz = digital_zoom if digital_zoom is not None else self._current.digital_zoom
        crop = (
            None
            if clear_crop_region
            else (crop_region if crop_region is not None else self._current.crop_region)
        )
        wd = (
            None
            if clear_working_distance
            else (
                working_distance_mm
                if working_distance_mm is not None
                else self._current.working_distance_mm
            )
        )
        prof_id = (
            None
            if clear_profile_id
            else (
                calibration_profile_id
                if calibration_profile_id is not None
                else self._current.calibration_profile_id
            )
        )
        scale = (
            calibration_scale_um_per_pixel
            if calibration_scale_um_per_pixel is not None
            else self._current.calibration_scale_um_per_pixel
        )
        img_tf = image_transform if image_transform is not None else self._current.image_transform

        self._current = OpticalConfiguration(
            camera_id=cam,
            resolution_width=int(res_w),
            resolution_height=int(res_h),
            digital_zoom=float(dz),
            crop_region=crop,
            working_distance_mm=float(wd) if wd is not None else None,
            calibration_profile_id=prof_id,
            calibration_scale_um_per_pixel=float(scale) if scale is not None else None,
            image_transform=img_tf,
        )
        return self._current

    def record_validated_baseline(
        self,
        config: OpticalConfiguration | None = None,
        *,
        reference_verified: bool = True,
    ) -> OpticalConfiguration:
        """Lock in a validated optical configuration fingerprint after calibration succeeds."""
        target = config if config is not None else self._current
        self._current = target
        self._validated_baseline = target
        self._reference_verified = bool(reference_verified)
        self._suspected_manual_lens_change = False
        self._suspected_reason = ""
        return target

    def flag_suspected_optical_change(self, reason: str = "Suspected manual focus/working-distance shift.") -> None:
        """Flag that optical magnification may have changed even if camera metadata is unchanged."""
        self._suspected_manual_lens_change = True
        self._reference_verified = False
        self._suspected_reason = reason

    def clear_baseline(self) -> None:
        """Clear validated baseline when calibration is reset."""
        self._validated_baseline = None
        self._reference_verified = False
        self._suspected_manual_lens_change = False
        self._suspected_reason = ""

    def evaluate_against_baseline(
        self,
        candidate: OpticalConfiguration | None = None,
        baseline: OpticalConfiguration | None = None,
    ) -> OpticalConfigurationComparison:
        """Compare `candidate` configuration against `baseline` and classify changes."""
        curr = candidate if candidate is not None else self._current
        base = baseline if baseline is not None else self._validated_baseline

        if base is None:
            return OpticalConfigurationComparison(
                has_known_configuration_change=False,
                has_suspected_optical_change=self._suspected_manual_lens_change,
                is_verified_valid=False,
                changed_fields=(),
                warnings=("No validated optical configuration baseline recorded.",),
            )

        changed_fields: list[str] = []
        warnings: list[str] = []
        known_change = False
        suspected_change = self._suspected_manual_lens_change
        recommended_mult: float | None = None

        # 1. Camera identifier check
        if (
            base.camera_id
            and curr.camera_id
            and base.camera_id != "Unknown"
            and curr.camera_id != "Unknown"
            and base.camera_id != curr.camera_id
        ):
            known_change = True
            changed_fields.append("camera_id")
            warnings.append(
                f"Camera device changed from '{base.camera_id}' to '{curr.camera_id}'."
            )

        # 2. Resolution check
        if (
            base.resolution != (0, 0)
            and curr.resolution != (0, 0)
            and base.resolution != curr.resolution
        ):
            known_change = True
            changed_fields.append("resolution")
            warnings.append(
                f"Camera resolution changed from {base.resolution_width}x{base.resolution_height} "
                f"to {curr.resolution_width}x{curr.resolution_height}."
            )

        # 3. Digital zoom check
        if not math.isclose(base.digital_zoom, curr.digital_zoom, rel_tol=1e-4):
            known_change = True
            changed_fields.append("digital_zoom")
            recommended_mult = base.digital_zoom / curr.digital_zoom
            warnings.append(
                f"Digital zoom changed from {base.digital_zoom:.2f}x to {curr.digital_zoom:.2f}x."
            )

        # 4. Crop region check
        if base.crop_region != curr.crop_region:
            known_change = True
            changed_fields.append("crop_region")
            warnings.append("Camera crop region changed.")

        # 5. Image scaling / transformation check
        if base.image_transform != curr.image_transform:
            known_change = True
            changed_fields.append("image_transform")
            warnings.append("Image scaling/transformation settings changed.")

        # 6. Working distance check (optical magnification change even if resolution is identical)
        if base.working_distance_mm is not None and curr.working_distance_mm is not None:
            if not math.isclose(base.working_distance_mm, curr.working_distance_mm, abs_tol=0.05):
                suspected_change = True
                changed_fields.append("working_distance_mm")
                warnings.append(
                    f"Working distance changed from {base.working_distance_mm:.2f} mm "
                    f"to {curr.working_distance_mm:.2f} mm."
                )
        elif base.working_distance_mm is not None and curr.working_distance_mm is None:
            suspected_change = True
            changed_fields.append("working_distance_mm")
            warnings.append(
                f"Working distance cleared (calibrated at {base.working_distance_mm:.2f} mm)."
            )

        if self._suspected_manual_lens_change and self._suspected_reason:
            warnings.append(self._suspected_reason)

        is_verified = (
            self._reference_verified
            and not known_change
            and not suspected_change
        )

        return OpticalConfigurationComparison(
            has_known_configuration_change=known_change,
            has_suspected_optical_change=suspected_change,
            is_verified_valid=is_verified,
            changed_fields=tuple(changed_fields),
            warnings=tuple(warnings),
            recommended_scale_multiplier=recommended_mult,
        )
