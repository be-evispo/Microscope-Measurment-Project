"""Configurable settings for Object Snap Tracking (Phase 6.3)."""

from __future__ import annotations

import math
from dataclasses import dataclass

from core.drafting_assistance.snap_models import SnapMode

ELIGIBLE_TRACKING_MODES: frozenset[SnapMode] = frozenset(
    {
        SnapMode.ENDPOINT,
        SnapMode.MIDPOINT,
        SnapMode.CENTER,
        SnapMode.QUADRANT,
        SnapMode.INTERSECTION,
    }
)


@dataclass
class TrackingSettings:
    """Configuration controlling Object Snap Tracking acquisition and resolution."""

    enabled: bool = False
    acquisition_tolerance_px: float = 8.0
    tracking_tolerance_px: float = 8.0
    dwell_ms: int = 250
    max_references: int = 2

    def __post_init__(self) -> None:
        self.enabled = bool(self.enabled)
        acq = float(self.acquisition_tolerance_px)
        trk = float(self.tracking_tolerance_px)
        if not math.isfinite(acq) or acq <= 0.0:
            raise ValueError("acquisition_tolerance_px must be finite and > 0.")
        if not math.isfinite(trk) or trk <= 0.0:
            raise ValueError("tracking_tolerance_px must be finite and > 0.")
        dwell = int(self.dwell_ms)
        if dwell < 0:
            raise ValueError("dwell_ms must be >= 0.")
        max_refs = int(self.max_references)
        if max_refs < 1 or max_refs > 4:
            raise ValueError("max_references must be between 1 and 4.")
        self.acquisition_tolerance_px = acq
        self.tracking_tolerance_px = trk
        self.dwell_ms = dwell
        self.max_references = max_refs
