"""Tests for OSNAP settings (Phase 6.1)."""

from __future__ import annotations

import pytest

from core.drafting_assistance import DEFAULT_SNAP_PRIORITY, SnapMode, SnapSettings


def test_snap_settings_defaults_and_validation() -> None:
    s = SnapSettings()
    assert s.enabled is True
    assert s.tolerance_px == 8.0
    assert s.exclude_locked is False
    assert s.priority_order == DEFAULT_SNAP_PRIORITY
    for mode in SnapMode:
        assert s.is_mode_enabled(mode) is True

    s.enabled_modes[SnapMode.NEAREST] = False
    assert s.is_mode_enabled(SnapMode.NEAREST) is False

    s.enabled = False
    assert s.is_mode_enabled(SnapMode.ENDPOINT) is False

    with pytest.raises(ValueError):
        SnapSettings(tolerance_px=0.0)
    with pytest.raises(ValueError):
        SnapSettings(tolerance_px=-5.0)
