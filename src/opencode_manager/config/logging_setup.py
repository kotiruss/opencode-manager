from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

from .paths import resolve_log_dir

LOG_FILE_NAME = "app.log"
LOG_MAX_BYTES = 1_000_000
LOG_BACKUP_COUNT = 3


def setup_logging(*, log_dir: Path | None = None, level: str = "INFO") -> Path:
    target = log_dir or resolve_log_dir()
    target.mkdir(parents=True, exist_ok=True)
    log_file = target / LOG_FILE_NAME
    handler = logging.handlers.RotatingFileHandler(
        log_file,
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    logging.basicConfig(
        handlers=[handler],
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        force=True,
    )
    return log_file
