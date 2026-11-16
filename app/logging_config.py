"""Centralized logging configuration for MicroMeasure."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.constants import DEFAULT_LOG_DIR


def configure_logging(log_dir: Path | None = None, level: int = logging.INFO) -> Path:
    """Configure console and rotating file logging for the application.

    Args:
        log_dir: Directory where log files will be stored.
        level: Root logging level.

    Returns:
        Path to the active log file.
    """
    target_dir = log_dir or DEFAULT_LOG_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    log_file = target_dir / "micromeasure.log"

    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    if root_logger.handlers:
        return log_file

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    try:
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)
    except OSError as exc:
        root_logger.warning("Could not initialize file logging at %s: %s", log_file, exc)

    return log_file
