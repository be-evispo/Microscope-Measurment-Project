"""Centralized JSON configuration management for MicroMeasure."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
import sys
from typing import Any

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from app.constants import DEFAULT_CONFIG_PATH, MeasurementUnit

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

        viewport = ViewportSettings(
            **{k: v for k, v in viewport_data.items() if k in ViewportSettings.__dataclass_fields__}
        )
        camera = CameraPreferences(
            **{k: v for k, v in camera_data.items() if k in CameraPreferences.__dataclass_fields__}
        )
        window = WindowLayoutSettings(
            **{k: v for k, v in window_data.items() if k in WindowLayoutSettings.__dataclass_fields__}
        )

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
        return AppConfig(viewport=viewport, camera=camera, window=window, **kwargs)
