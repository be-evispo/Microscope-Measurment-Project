"""Centralized JSON configuration management for MicroMeasure."""

from __future__ import annotations

import json
import logging
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
import sys
from typing import Any

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from app.constants import DEFAULT_CONFIG_PATH, MeasurementUnit
from core.drafting_assistance.ortho_settings import OrthoSettings
from core.drafting_assistance.snap_models import SnapMode
from core.drafting_assistance.snap_settings import SnapSettings, default_enabled_modes
from core.drafting_assistance.tracking_settings import TrackingSettings

logger = logging.getLogger(__name__)


@dataclass
class ViewportSettings:
    """User preferences for the central image viewport."""

    show_crosshair: bool = True
    show_grid: bool = False
    show_rulers: bool = True
    show_scale_bar: bool = True
    grid_spacing_px: int = 50
    antialiasing: bool = True
    default_overlay_color: str = "#00E5FF"
    line_width: int = 2
    decimal_places: int = 2


@dataclass
class CameraPreferences:
    """Default camera connection settings."""

    preferred_device_index: int = 0
    preferred_backend: str = "AUTO"
    preferred_width: int = 1920
    preferred_height: int = 1080
    preferred_fps: int = 30


@dataclass
class WindowLayoutSettings:
    """Persisted window geometry and panel visibility states."""

    width: int = 1480
    height: int = 920
    maximized: bool = False
    results_panel_visible: bool = True
    left_toolbar_visible: bool = True
    right_toolbar_visible: bool = True
    main_splitter_sizes: list[int] = field(default_factory=lambda: [260, 900, 320])
    center_vertical_splitter_sizes: list[int] = field(default_factory=lambda: [620, 220])


@dataclass
class OsnapPreferences:
    """Persisted Object Snap (OSNAP) user preferences."""

    enabled: bool = True
    tolerance_px: float = 8.0
    enabled_modes: dict[str, bool] = field(
        default_factory=lambda: {m.value: True for m in SnapMode}
    )

    def to_snap_settings(self) -> SnapSettings:
        """Build a validated SnapSettings instance from persisted preferences."""
        tol = float(self.tolerance_px)
        if not math.isfinite(tol) or tol <= 0.0:
            tol = 8.0
        modes = default_enabled_modes()
        for mode in SnapMode:
            if mode.value in self.enabled_modes:
                modes[mode] = bool(self.enabled_modes[mode.value])
        return SnapSettings(
            enabled=bool(self.enabled),
            enabled_modes=modes,
            tolerance_px=tol,
        )

    def apply_snap_settings(self, settings: SnapSettings) -> None:
        """Update persisted preferences from an authoritative SnapSettings instance."""
        self.enabled = bool(settings.enabled)
        self.tolerance_px = float(settings.tolerance_px)
        self.enabled_modes = {
            mode.value: bool(settings.enabled_modes.get(mode, True))
            for mode in SnapMode
        }


@dataclass
class OrthoPreferences:
    """Persisted Ortho Tracking user preferences."""

    enabled: bool = False
    show_guide_line: bool = True

    def to_ortho_settings(self) -> OrthoSettings:
        """Build a validated OrthoSettings instance from persisted preferences."""
        return OrthoSettings(
            enabled=bool(self.enabled),
            show_guide_line=bool(self.show_guide_line),
        )

    def apply_ortho_settings(self, settings: OrthoSettings) -> None:
        """Update persisted preferences from an authoritative OrthoSettings instance."""
        self.enabled = bool(settings.enabled)
        self.show_guide_line = bool(settings.show_guide_line)


@dataclass
class TrackingPreferences:
    """Persisted Object Snap Tracking (OST) user preferences."""

    enabled: bool = False
    acquisition_tolerance_px: float = 8.0
    tracking_tolerance_px: float = 8.0
    dwell_ms: int = 250
    max_references: int = 2

    def to_tracking_settings(self) -> TrackingSettings:
        """Build a validated TrackingSettings instance from persisted preferences."""
        acq = float(self.acquisition_tolerance_px)
        trk = float(self.tracking_tolerance_px)
        if not math.isfinite(acq) or acq <= 0.0:
            acq = 8.0
        if not math.isfinite(trk) or trk <= 0.0:
            trk = 8.0
        dwell = max(0, int(self.dwell_ms))
        max_refs = min(4, max(1, int(self.max_references)))
        return TrackingSettings(
            enabled=bool(self.enabled),
            acquisition_tolerance_px=acq,
            tracking_tolerance_px=trk,
            dwell_ms=dwell,
            max_references=max_refs,
        )

    def apply_tracking_settings(self, settings: TrackingSettings) -> None:
        """Update persisted preferences from an authoritative TrackingSettings instance."""
        self.enabled = bool(settings.enabled)
        self.acquisition_tolerance_px = float(settings.acquisition_tolerance_px)
        self.tracking_tolerance_px = float(settings.tracking_tolerance_px)
        self.dwell_ms = int(settings.dwell_ms)
        self.max_references = int(settings.max_references)


@dataclass
class AppConfig:
    """Root configuration model for MicroMeasure."""

    default_unit: str = MeasurementUnit.MILLIMETER.value
    active_calibration_profile_id: str | None = None
    operator_name: str = ""
    organization_name: str = ""
    recent_images: list[str] = field(default_factory=list)
    recent_projects: list[str] = field(default_factory=list)
    max_recent_items: int = 10
    viewport: ViewportSettings = field(default_factory=ViewportSettings)
    camera: CameraPreferences = field(default_factory=CameraPreferences)
    window: WindowLayoutSettings = field(default_factory=WindowLayoutSettings)
    osnap: OsnapPreferences = field(default_factory=OsnapPreferences)
    ortho: OrthoPreferences = field(default_factory=OrthoPreferences)
    tracking: TrackingPreferences = field(default_factory=TrackingPreferences)

    def add_recent_image(self, path: str | Path) -> None:
        """Record an image path at the top of the recent images list."""
        resolved = str(Path(path).resolve())
        if resolved in self.recent_images:
            self.recent_images.remove(resolved)
        self.recent_images.insert(0, resolved)
        self.recent_images = self.recent_images[: self.max_recent_items]

    def add_recent_project(self, path: str | Path) -> None:
        """Record a project path or identifier in recent projects."""
        entry = str(path)
        if entry in self.recent_projects:
            self.recent_projects.remove(entry)
        self.recent_projects.insert(0, entry)
        self.recent_projects = self.recent_projects[: self.max_recent_items]


class ConfigurationManager:
    """Loads, validates, and persists application configuration in JSON format."""

    def __init__(self, config_path: Path | None = None) -> None:
        self.config_path: Path = config_path or DEFAULT_CONFIG_PATH
        self.config: AppConfig = AppConfig()

    def load(self) -> AppConfig:
        """Load configuration from disk, or initialize defaults if missing/corrupt."""
        if not self.config_path.exists():
            logger.info("Configuration file not found at %s; using defaults.", self.config_path)
            self.save()
            return self.config

        try:
            raw_text = self.config_path.read_text(encoding="utf-8")
            data: dict[str, Any] = json.loads(raw_text)
            self.config = self._from_dict(data)
            logger.info("Loaded configuration from %s", self.config_path)
        except Exception as exc:
            logger.warning("Failed to parse configuration at %s (%s). Reverting to defaults.", self.config_path, exc)
            self.config = AppConfig()
        return self.config

    def save(self) -> bool:
        """Persist current configuration to disk."""
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            payload = asdict(self.config)
            self.config_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            return True
        except Exception as exc:
            logger.error("Failed to save configuration to %s: %s", self.config_path, exc)
            return False

    @staticmethod
    def _from_dict(data: dict[str, Any]) -> AppConfig:
        """Safely hydrate AppConfig and nested dataclasses from dictionary."""
        viewport_data = data.get("viewport", {})
        camera_data = data.get("camera", {})
        window_data = data.get("window", {})
        osnap_data = data.get("osnap", {})
        ortho_data = data.get("ortho", {})
        tracking_data = data.get("tracking", {})

        viewport = ViewportSettings(
            **{k: v for k, v in viewport_data.items() if k in ViewportSettings.__dataclass_fields__}
        )
        camera = CameraPreferences(
            **{k: v for k, v in camera_data.items() if k in CameraPreferences.__dataclass_fields__}
        )
        window = WindowLayoutSettings(
            **{k: v for k, v in window_data.items() if k in WindowLayoutSettings.__dataclass_fields__}
        )
        osnap = ConfigurationManager._parse_osnap(osnap_data)
        ortho = ConfigurationManager._parse_ortho(ortho_data)
        tracking = ConfigurationManager._parse_tracking(tracking_data)

        scalar_keys = {
            "default_unit",
            "active_calibration_profile_id",
            "operator_name",
            "organization_name",
            "recent_images",
            "recent_projects",
            "max_recent_items",
        }
        kwargs = {k: v for k, v in data.items() if k in scalar_keys}
        return AppConfig(
            viewport=viewport,
            camera=camera,
            window=window,
            osnap=osnap,
            ortho=ortho,
            tracking=tracking,
            **kwargs,
        )

    @staticmethod
    def _parse_tracking(raw: Any) -> TrackingPreferences:
        """Safely parse TrackingPreferences with fallback to defaults for invalid values."""
        if not isinstance(raw, dict):
            return TrackingPreferences()
        enabled = bool(raw["enabled"]) if isinstance(raw.get("enabled"), bool) else False

        def _parse_tol(key: str) -> float:
            try:
                v = float(raw.get(key, 8.0))
                return v if math.isfinite(v) and 1.0 <= v <= 50.0 else 8.0
            except (TypeError, ValueError):
                return 8.0

        try:
            dwell = int(raw.get("dwell_ms", 250))
            if dwell < 0 or dwell > 5000:
                dwell = 250
        except (TypeError, ValueError):
            dwell = 250

        try:
            max_refs = int(raw.get("max_references", 2))
            if max_refs < 1 or max_refs > 4:
                max_refs = 2
        except (TypeError, ValueError):
            max_refs = 2

        return TrackingPreferences(
            enabled=enabled,
            acquisition_tolerance_px=_parse_tol("acquisition_tolerance_px"),
            tracking_tolerance_px=_parse_tol("tracking_tolerance_px"),
            dwell_ms=dwell,
            max_references=max_refs,
        )

    @staticmethod
    def _parse_ortho(raw: Any) -> OrthoPreferences:
        """Safely parse OrthoPreferences with fallback to defaults for invalid values."""
        if not isinstance(raw, dict):
            return OrthoPreferences()
        enabled = bool(raw["enabled"]) if isinstance(raw.get("enabled"), bool) else False
        show_guide = (
            bool(raw["show_guide_line"])
            if isinstance(raw.get("show_guide_line"), bool)
            else True
        )
        return OrthoPreferences(enabled=enabled, show_guide_line=show_guide)

    @staticmethod
    def _parse_osnap(raw: Any) -> OsnapPreferences:
        """Safely parse OsnapPreferences with fallback to defaults for invalid values."""
        if not isinstance(raw, dict):
            return OsnapPreferences()
        enabled = bool(raw["enabled"]) if isinstance(raw.get("enabled"), bool) else True
        tol_raw = raw.get("tolerance_px", 8.0)
        try:
            tol = float(tol_raw)
            if not math.isfinite(tol) or tol < 2.0 or tol > 50.0:
                tol = 8.0
        except (TypeError, ValueError):
            tol = 8.0

        modes = {m.value: True for m in SnapMode}
        raw_modes = raw.get("enabled_modes")
        if isinstance(raw_modes, dict):
            for m in SnapMode:
                val = raw_modes.get(m.value)
                if isinstance(val, bool):
                    modes[m.value] = val
        return OsnapPreferences(enabled=enabled, tolerance_px=tol, enabled_modes=modes)
