"""Application bootstrap, QApplication lifecycle, and stylesheet loader."""

from __future__ import annotations

import logging
from pathlib import Path
import sys
from typing import Sequence

# Ensure project root is on sys.path even if application.py is executed directly
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.configuration import ConfigurationManager
from app.constants import (
    APP_NAME,
    APP_VERSION,
    ORGANIZATION_DOMAIN,
    ORGANIZATION_NAME,
    STYLES_DIR,
)
from app.logging_config import configure_logging
from resources.icons.icon_factory import ensure_svg_assets_on_disk, get_icon
from ui.main_window import MainWindow

logger = logging.getLogger(__name__)


class MicroMeasureApplication:
    """Encapsulates QApplication initialization, styling, and MainWindow creation."""

    def __init__(self, argv: Sequence[str] | None = None) -> None:
        configure_logging()
        logger.info("Initializing %s v%s", APP_NAME, APP_VERSION)

        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )

        existing_app = QApplication.instance()
        if existing_app is not None and isinstance(existing_app, QApplication):
            self.qt_app = existing_app
        else:
            self.qt_app = QApplication(list(argv) if argv is not None else sys.argv)

        self.qt_app.setApplicationName(APP_NAME)
        self.qt_app.setApplicationVersion(APP_VERSION)
        self.qt_app.setOrganizationName(ORGANIZATION_NAME)
        self.qt_app.setOrganizationDomain(ORGANIZATION_DOMAIN)

        # Ensure SVG icon files exist on disk in resources/icons/
        ensure_svg_assets_on_disk()
        self.qt_app.setWindowIcon(get_icon("crosshair", color="#0066CC", size=32))

        self._apply_stylesheet()
        self.config_manager = ConfigurationManager()
        self.main_window = MainWindow(config_manager=self.config_manager)

    def _apply_stylesheet(self) -> None:
        """Load industrial light QSS stylesheet from resources/styles/."""
        qss_path = STYLES_DIR / "industrial_light.qss"
        if qss_path.exists():
            try:
                stylesheet = qss_path.read_text(encoding="utf-8")
                self.qt_app.setStyleSheet(stylesheet)
                logger.info("Applied stylesheet from %s", qss_path)
            except OSError as exc:
                logger.warning("Failed to read stylesheet %s: %s", qss_path, exc)
        else:
            logger.warning("Stylesheet not found at %s", qss_path)

    def run(self) -> int:
        """Show the main window and enter the Qt event loop."""
        self.main_window.show()
        logger.info("MainWindow displayed; entering Qt event loop.")
        return self.qt_app.exec()


if __name__ == "__main__":
    sys.exit(MicroMeasureApplication(sys.argv).run())

