"""Structured file + UI logging."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from app.core.events import bus
from app.infra.config import data_dir


class _BusHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            bus.log(record.levelname, self.format(record))
        except RuntimeError:
            pass


def setup_logger() -> logging.Logger:
    logger = logging.getLogger("pta_resolver")
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s", "%Y-%m-%d %H:%M:%S")

    log_path = data_dir() / "app.log"
    file_handler = RotatingFileHandler(log_path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8")
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    console = logging.StreamHandler()
    console.setFormatter(fmt)
    logger.addHandler(console)
    logger.addHandler(_BusHandler())
    return logger


logger = setup_logger()
