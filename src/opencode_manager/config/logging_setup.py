from __future__ import annotations

import logging
from pathlib import Path

from .paths import resolve_log_dir

LOG_FILE_NAME = "app.log"


def setup_logging(*, log_dir: Path | None = None, level: str = "INFO") -> Path:
    target = log_dir or resolve_log_dir()
    target.mkdir(parents=True, exist_ok=True)
    log_file = target / LOG_FILE_NAME
    logging.basicConfig(
        filename=str(log_file),
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        encoding="utf-8",
        force=True,
    )
    return log_file
