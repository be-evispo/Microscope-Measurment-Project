"""Regression tests for Windows SQLite handle release and Qt MainWindow teardown."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from database.database import DatabaseSessionManager
from tests.test_annotation_validation import (
    test_legacy_project_without_annotations_loads_cleanly as _run_legacy_project_test,
)
from tests.test_calibration import (
    test_calibration_controller_interactive_workflow_and_dialogs as _run_calibration_test,
)
from tests.test_detection import (
    test_auto_detection_controller_and_candidate_confirmation_workflow as _run_detection_test,
)
from tests.test_phase_6_10_3_exact_construction import (
    test_controller_preview_commit_parity_undo_redo_and_existing_compatibility as _run_phase_6_10_3_test,
)
from ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    return app if isinstance(app, QApplication) else QApplication([])


def test_detection_workflow_releases_sqlite_and_leaves_no_live_main_window(tmp_path: Path) -> None:
    """Previously leaking detection test closes MainWindow and allows immediate rmtree."""
    app = _ensure_qapp()
    sub = tmp_path / "detection_run"
    sub.mkdir()

    _run_detection_test(sub)
    db_file = sub / "micromeasure.db"
    assert db_file.exists()

    # Immediate directory removal must succeed without PermissionError: [WinError 32]
    shutil.rmtree(sub)
    assert not sub.exists()

    # Any MainWindow created by the test must already be closed (0 checked-in pool handles)
    for w in app.topLevelWidgets():
        if isinstance(w, MainWindow):
            assert w.db_manager.engine.pool.checkedin() == 0


def test_explicit_database_session_manager_close_releases_sqlite_handles(tmp_path: Path) -> None:
    """Explicit DatabaseSessionManager.close() disposes pooled connections cleanly."""
    sub = tmp_path / "db_lifecycle"
    sub.mkdir()
    db = DatabaseSessionManager(db_path=sub / "test.db")
    try:
        assert db.engine.pool.checkedin() >= 1
    finally:
        db.close()
        # Second close must be safe / idempotent
        db.close()

    assert db.engine.pool.checkedin() == 0
    shutil.rmtree(sub)
    assert not sub.exists()


def test_cleanup_releases_handles_when_exception_is_raised(tmp_path: Path) -> None:
    """Both try/finally and defensive teardown tolerate exceptions without leaking handles."""
    app = _ensure_qapp()
    sub = tmp_path / "exc_run"
    sub.mkdir()

    win = MainWindow(config_manager=ConfigurationManager(config_path=sub / "config.json"))
    with pytest.raises(RuntimeError, match="simulated failure"):
        try:
            assert win.db_manager.engine.pool.checkedin() >= 1
            raise RuntimeError("simulated failure")
        finally:
            win.close()
            win.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()

    shutil.rmtree(sub)
    assert not sub.exists()


def test_all_previously_leaking_tests_together_release_all_sqlite_files(tmp_path: Path) -> None:
    """Running all four previously leaking tests sequentially leaves zero locked DBs."""
    app = _ensure_qapp()
    dirs = [tmp_path / f"case_{i}" for i in range(4)]
    for d in dirs:
        d.mkdir()

    _run_detection_test(dirs[0])
    _run_calibration_test(dirs[1])
    _run_legacy_project_test(dirs[2])
    _run_phase_6_10_3_test(dirs[3])

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()

    for d in dirs:
        shutil.rmtree(d)
        assert not d.exists()
