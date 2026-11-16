"""Automated UI layout, QGroupBox clipping, and resize verification tests for MicroMeasure sidebars."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QGroupBox,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QWidget,
)

from app.configuration import ConfigurationManager
from app.constants import STYLES_DIR
from ui.main_window import MainWindow


def _ensure_styled_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    qss_path = STYLES_DIR / "industrial_light.qss"
    if qss_path.exists():
        app.setStyleSheet(qss_path.read_text(encoding="utf-8"))
    return app


def _direct_visible_widget_children(group: QGroupBox) -> list[QWidget]:
    """Return direct child widgets managed by the QGroupBox's layout hierarchy."""
    children: list[QWidget] = []
    for obj in group.children():
        if isinstance(obj, QWidget) and not obj.isHidden():
            children.append(obj)
    return children


@pytest.mark.parametrize(
    ("win_width", "win_height"),
    [
        (1024, 680),
        (1280, 800),
        (1600, 900),
    ],
)
def test_sidebar_layout_and_groupbox_geometry_across_window_sizes(
    tmp_path: Path,
    win_width: int,
    win_height: int,
) -> None:
    """Verify QGroupBox title clearance, widget heights, scroll policies, and zero overlaps."""
    app = _ensure_styled_qapp()
    cfg = ConfigurationManager(config_path=tmp_path / f"cfg_{win_width}x{win_height}.json")
    win = MainWindow(config_manager=cfg)
    win.resize(win_width, win_height)
    win.show()
    app.processEvents()

    try:
        # 1. Verify QScrollArea configuration in RightToolbarPanel and LeftToolbarPanel
        scroll_areas = win.right_toolbar.findChildren(QScrollArea) + win.left_toolbar.findChildren(
            QScrollArea
        )
        assert len(scroll_areas) == 5  # 4 right tabs + 1 left sidebar
        for scroll in scroll_areas:
            assert scroll.widgetResizable() is True
            assert (
                scroll.horizontalScrollBarPolicy()
                == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            assert (
                scroll.verticalScrollBarPolicy()
                == Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )

        # 2. Inspect all 4 tabs in RightToolbarPanel + LeftToolbarPanel
        for tab_idx in range(win.right_toolbar.tabs.count()):
            win.right_toolbar.tabs.setCurrentIndex(tab_idx)
            app.processEvents()

            tab_scroll = win.right_toolbar.tabs.currentWidget()
            assert isinstance(tab_scroll, QScrollArea)
            inner_panel = tab_scroll.widget()
            assert inner_panel is not None

            # Inner panel width must match or fit inside viewport width (no horizontal clipping)
            assert inner_panel.width() <= tab_scroll.viewport().width() + 2

            groups = inner_panel.findChildren(QGroupBox)
            assert len(groups) >= 2
            _verify_group_boxes(groups)

        # 3. Inspect LeftToolbarPanel group boxes
        left_groups = win.left_toolbar.findChildren(QGroupBox)
        assert len(left_groups) == 4
        _verify_group_boxes(left_groups)

    finally:
        win.close()


def _verify_group_boxes(groups: list[QGroupBox]) -> None:
    """Assert title visibility, top margin clearance, non-overlapping siblings, and control heights."""
    for grp in groups:
        title = grp.title()
        assert title, "Every sidebar QGroupBox must have a visible title"

        # Verify title text width fits inside the group box width without horizontal clipping
        fm = QFontMetrics(grp.font())
        title_px_width = fm.horizontalAdvance(title) + 24  # left offset + horizontal padding
        assert title_px_width <= grp.width(), (
            f"QGroupBox title '{title}' ({title_px_width}px) exceeds group width ({grp.width()}px)"
        )

        children = _direct_visible_widget_children(grp)
        assert len(children) >= 1

        for idx, child in enumerate(children):
            rect = child.geometry()
            # Every internal widget must start well below the QGroupBox title and top border (y >= 22px)
            assert rect.top() >= 22, (
                f"Widget {child.__class__.__name__} ('{getattr(child, 'text', lambda: '')()}') "
                f"in QGroupBox '{title}' starts at y={rect.top()}px, overlapping the title/border"
            )

            if isinstance(child, QPushButton):
                assert rect.height() >= 26, (
                    f"Button '{child.text()}' in '{title}' is vertically compressed ({rect.height()}px)"
                )
            elif isinstance(child, (QSlider, QCheckBox)):
                assert rect.height() >= 20, (
                    f"Control {child.__class__.__name__} in '{title}' is too short ({rect.height()}px)"
                )
            elif isinstance(child, QLabel):
                assert rect.height() >= fm.height(), (
                    f"Label '{child.text()}' in '{title}' is vertically clipped ({rect.height()}px)"
                )

            # Verify no sibling widgets inside the same QGroupBox overlap each other
            for other in children[idx + 1 :]:
                other_rect = other.geometry()
                intersection = rect.intersected(other_rect)
                assert intersection.isEmpty(), (
                    f"Overlapping widgets in QGroupBox '{title}': "
                    f"{child.__class__.__name__} {rect} overlaps {other.__class__.__name__} {other_rect}"
                )
