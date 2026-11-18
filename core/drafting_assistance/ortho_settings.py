"""Configurable settings for Ortho Tracking (Phase 6.2)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class OrthoSettings:
    """Configuration controlling Ortho directional constraints and guide rendering."""

    enabled: bool = False
    show_guide_line: bool = True

    def __post_init__(self) -> None:
        self.enabled = bool(self.enabled)
        self.show_guide_line = bool(self.show_guide_line)
