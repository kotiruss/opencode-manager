from __future__ import annotations

import copy
import json
import logging
import shutil
from pathlib import Path
from typing import Any, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")


class JsonStore:
    """Атомарная запись JSON с резервной копией при повреждении."""

    def __init__(self, path: Path, default: T) -> None:
        self.path = path
        self.default = default

    @property
    def backup_path(self) -> Path:
        return self.path.with_suffix(self.path.suffix + ".bak")

    def load(self) -> T:
        if not self.path.exists():
            return copy.deepcopy(self.default)
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                data: Any = json.load(handle)
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Повреждён JSON %s: %s — создаю .bak", self.path, exc)
            self._backup_corrupt()
            return copy.deepcopy(self.default)
        return data

    def _backup_corrupt(self) -> None:
        try:
            if self.path.exists():
                shutil.copy2(self.path, self.backup_path)
        except OSError as exc:
            logger.warning("Не удалось создать бэкап %s: %s", self.backup_path, exc)

    def save(self, data: T) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            with tmp.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            tmp.replace(self.path)
        except OSError:
            logger.exception("Не удалось сохранить %s", self.path)
            raise
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
