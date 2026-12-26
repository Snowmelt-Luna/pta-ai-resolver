"""Structured file + UI logging.

The file handler is bound lazily to ``data_dir()/app.log`` and can be re-pointed
with ``configure_logger()`` so tests never write into the user's real log.
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.core.events import bus
from app.infra.config import data_dir

LOG_NAME = "pta_resolver"
_FMT = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s", "%Y-%m-%d %H:%M:%S")


class _BusHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            bus.log(record.levelname, self.format(record))
        except RuntimeError:
            pass


def _log_path(root: Path | None = None) -> Path:
    base = root or data_dir()
    base.mkdir(parents=True, exist_ok=True)
    return base / "app.log"


def configure_logger(root: Path | None = None) -> logging.Logger:
    """(Re)bind the rotating file handler to ``root / app.log``."""
    target = logging.getLogger(LOG_NAME)
    target.setLevel(logging.INFO)
    for handler in list(target.handlers):
        if isinstance(handler, RotatingFileHandler):
            handler.close()
            target.removeHandler(handler)
    file_handler = RotatingFileHandler(
        _log_path(root), maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(_FMT)
    target.addHandler(file_handler)
    if not any(isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler)
               for h in target.handlers):
        console = logging.StreamHandler()
        console.setFormatter(_FMT)
        target.addHandler(console)
    if not any(isinstance(h, _BusHandler) for h in target.handlers):
        target.addHandler(_BusHandler())
    return target


def setup_logger() -> logging.Logger:
    target = logging.getLogger(LOG_NAME)
    if target.handlers:
        return target
    return configure_logger()


logger = setup_logger()
