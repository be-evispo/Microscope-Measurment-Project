"""Shared pytest fixtures for defensive Qt MainWindow resource teardown."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from typing import Any

import pytest


def _live_main_windows() -> tuple[Any, list[Any]]:
    """Return (QApplication | None, live MainWindow top-level instances) without forcing Qt imports."""
    qt_widgets = sys.modules.get("PySide6.QtWidgets")
    mw_mod = sys.modules.get("ui.main_window")
    if qt_widgets is None or mw_mod is None:
        return None, []

    app = qt_widgets.QApplication.instance()
    main_window_cls = getattr(mw_mod, "MainWindow", None)
    if app is None or main_window_cls is None:
        return app, []

    windows = [w for w in app.topLevelWidgets() if isinstance(w, main_window_cls)]
    return app, windows


@pytest.fixture(autouse=True)
def _close_leaked_main_windows() -> Iterator[None]:
    """Defensively close application-owned MainWindow instances created during a test.

    Preserves any MainWindow instances that already existed before the test started
    (e.g., module/session-scoped fixtures) and never touches unrelated top-level widgets.
    """
    _, before = _live_main_windows()
    before_ids = {id(w) for w in before}

    yield

    app, after = _live_main_windows()
    leaked = [w for w in after if id(w) not in before_ids]
    if not leaked or app is None:
        return

    from PySide6.QtCore import QCoreApplication, QEvent

    for win in leaked:
        win.close()
        win.deleteLater()

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
