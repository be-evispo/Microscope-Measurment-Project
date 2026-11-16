"""Entrypoint for MicroMeasure — Universal Digital Microscope Measurement & Image Analysis Software."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

_PROJECT_ROOT = str(Path(__file__).resolve().parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from PySide6.QtCore import QTimer

from app.application import MicroMeasureApplication


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line options for normal launch or automated smoke verification."""
    parser = argparse.ArgumentParser(
        prog="micromeasure",
        description="MicroMeasure — Universal Digital Microscope Measurement & Image Analysis Platform",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Launch the GUI, verify layout rendering, and exit cleanly after 400 ms.",
    )
    return parser.parse_known_args(argv)[0]


def main(argv: list[str] | None = None) -> int:
    """Launch MicroMeasure desktop application."""
    args = parse_args(argv)
    app = MicroMeasureApplication(argv)

    if args.smoke_test:
        QTimer.singleShot(400, app.main_window.close)

    return app.run()


if __name__ == "__main__":
    sys.exit(main())
