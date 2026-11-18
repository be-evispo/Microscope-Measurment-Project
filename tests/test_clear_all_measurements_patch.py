"""Focused regression tests for MeasurementController.clear_all_measurements()."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import MeasurementToolType
from core.measurement.coordinate_transform import Point2D
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_window(tmp_path: Path) -> MainWindow:
    _ensure_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / "settings.json")
    win = MainWindow(config_manager=cfg)
    # Keep window hidden so clear_all_measurements executes non-interactively
    return win


def test_clear_all_measurements_empty_populated_undo_redo_and_repeated(tmp_path: Path) -> None:
    """Verify clear_all_measurements handles empty/populated states, UI sync, signals, undo/redo, and repeats."""
    win = _make_window(tmp_path)
    try:
        mc = win.measurement_controller
        engine = win.measurement_engine

        created_events: list[object] = []
        mc.measurement_created.connect(created_events.append)

        # 1. Clearing an empty collection does not raise or emit measurement_created
        mc.clear_all_measurements()
        assert len(engine.records) == 0
        assert len(created_events) == 0
        assert win.status_bar.currentMessage() == "No measurements to clear."

        # 2. Add multiple measurements (hidden window avoids modal QMessageBox)
        r1 = engine.create_and_add(
            MeasurementToolType.DISTANCE,
            [Point2D(0.0, 0.0), Point2D(100.0, 0.0)],
        )
        r2 = engine.create_and_add(
            MeasurementToolType.DISTANCE,
            [Point2D(0.0, 10.0), Point2D(50.0, 10.0)],
        )
        mc.refresh_views()
        assert len(engine.records) == 2
        assert len(win.viewport._measurements) == 2  # noqa: SLF001
        assert win.results_panel.table.rowCount() == 2

        # 3. Clear all measurements -> no NameError, engine/viewport/table empty, status updated, no measurement_created
        mc.clear_all_measurements()
        assert len(engine.records) == 0
        assert len(win.viewport._measurements) == 0  # noqa: SLF001
        assert win.results_panel.table.rowCount() == 0
        assert len(created_events) == 0
        assert win.status_bar.currentMessage() == "Cleared all measurement overlays."

        # 4. Repeated call on now-empty collection is safe and idempotent
        mc.clear_all_measurements()
        assert len(engine.records) == 0
        assert win.results_panel.table.rowCount() == 0
        assert win.status_bar.currentMessage() == "No measurements to clear."

        # 5. Undo / Redo restores and re-clears measurements cleanly
        assert mc.undo() is True
        assert [r.measurement_id for r in engine.records] == [r1.measurement_id, r2.measurement_id]
        assert len(win.viewport._measurements) == 2  # noqa: SLF001
        assert win.results_panel.table.rowCount() == 2

        assert mc.redo() is True
        assert len(engine.records) == 0
        assert len(win.viewport._measurements) == 0  # noqa: SLF001
        assert win.results_panel.table.rowCount() == 0
    finally:
        win.close()
