"""Configurable settings for the Object Snap (OSNAP) Engine (Phase 6.1)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from core.drafting_assistance.snap_models import SnapMode

DEFAULT_SNAP_PRIORITY: tuple[SnapMode, ...] = (
    SnapMode.INTERSECTION,
    SnapMode.ENDPOINT,
    SnapMode.CENTER,
    SnapMode.QUADRANT,
    SnapMode.MIDPOINT,
    SnapMode.PERPENDICULAR,
    SnapMode.TANGENT,
    SnapMode.NEAREST,
)


def default_enabled_modes() -> dict[SnapMode, bool]:
    """Return default OSNAP mode flags (all supported modes enabled)."""
    return {mode: True for mode in DEFAULT_SNAP_PRIORITY}


@dataclass
class SnapSettings:
    """Configuration controlling OSNAP modes, tolerance, priority, and lock filtering."""

    enabled: bool = True
    enabled_modes: dict[SnapMode, bool] = field(default_factory=default_enabled_modes)
    tolerance_px: float = 8.0
    priority_order: tuple[SnapMode, ...] = DEFAULT_SNAP_PRIORITY
    exclude_locked: bool = False

    def __post_init__(self) -> None:
        tol = float(self.tolerance_px)
        if not math.isfinite(tol) or tol <= 0.0:
            raise ValueError("tolerance_px must be finite and > 0.")
        self.tolerance_px = tol
        merged = default_enabled_modes()
        merged.update({SnapMode(k): bool(v) for k, v in self.enabled_modes.items()})
        self.enabled_modes = merged
        self.priority_order = tuple(SnapMode(m) for m in self.priority_order)

    def is_mode_enabled(self, mode: SnapMode) -> bool:
        """Return True if global OSNAP and `mode` are both enabled."""
        return bool(self.enabled and self.enabled_modes.get(mode, False))

    def priority_rank(self, mode: SnapMode) -> int:
        """Return 0-based priority rank (lower is higher priority)."""
        try:
            return self.priority_order.index(mode)
        except ValueError:
            return len(self.priority_order)
