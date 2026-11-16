"""Metadata model for captured or loaded microscope images."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4


@dataclass
class ImageMetadata:
    """Stores provenance and technical properties of an image."""

    filename: str
    width: int
    height: int
    channels: int = 3
    file_path: Path | None = None
    camera_identifier: str = "Static File"
    capture_timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    image_id: str = field(default_factory=lambda: f"IMG-{uuid4().hex[:8].upper()}")
    extra_attributes: dict[str, Any] = field(default_factory=dict)

    @property
    def resolution_str(self) -> str:
        """Return formatted WxH string."""
        return f"{self.width} × {self.height}"
