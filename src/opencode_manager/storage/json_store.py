from __future__ import annotations

import copy
import json
import logging
import os
import shutil
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

BACKUP_COUNT = 5
LOCK_TIMEOUT_SECONDS = 5.0
LOCK_POLL_SECONDS = 0.05


class StoreError(Exception):
    pass


class JsonStore:
    """JSON-хранилище с атомарной записью, бэкапами и файловой блокировкой."""

    def __init__(
        self,
        path: Path,
        default: T,
        *,
        backup_count: int = BACKUP_COUNT,
        lock_timeout: float = LOCK_TIMEOUT_SECONDS,
    ) -> None:
        self.path = path
        self.default = default
        self.backup_count = backup_count
        self.lock_timeout = lock_timeout

    @property
    def backup_path(self) -> Path:
        return self.path.with_suffix(self.path.suffix + ".bak")

    def _backup_index_path(self, index: int) -> Path:
        return self.path.with_suffix(self.path.suffix + f".bak.{index}")

    def _lock_path(self) -> Path:
        return self.path.with_suffix(self.path.suffix + ".lock")

    def signature(self) -> tuple[int, int] | None:
        """Дешёвый отпечаток файла (mtime, размер) для проверки изменений."""
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return None
        except OSError:
            return (-1, -1)
        return (stat.st_mtime_ns, stat.st_size)

    def load(self) -> T:
        if not self.path.exists():
            return copy.deepcopy(self.default)
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                data: Any = json.load(handle)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            backup = self._backup_corrupt()
            suffix = f" Копия: {backup}" if backup is not None else ""
            raise StoreError(f"Повреждён JSON {self.path}: {exc}.{suffix}") from exc
        except OSError as exc:
            raise StoreError(f"Не удалось прочитать {self.path}: {exc}") from exc
        return data

    def save(self, data: T, *, backup: bool = True) -> None:
        """Атомарно записывает данные.

        backup=False — не сдвигать ротацию .bak (для технических обновлений
        вроде счётчика запусков).
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if backup:
            self._rotate_backup()
        tmp = self.path.with_suffix(self.path.suffix + f".{os.getpid()}.tmp")
        try:
            with tmp.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
        except OSError as exc:
            logger.exception("Не удалось сохранить %s", self.path)
            raise StoreError(f"Не удалось сохранить {self.path}: {exc}") from exc
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass

    def _rotate_backup(self) -> None:
        if not self.path.exists() or self.backup_count <= 0:
            return
        try:
            for index in range(self.backup_count - 1, 0, -1):
                source = self._backup_index_path(index)
                if source.exists():
                    os.replace(source, self._backup_index_path(index + 1))
            if self.backup_path.exists():
                os.replace(self.backup_path, self._backup_index_path(1))
            shutil.copy2(self.path, self.backup_path)
        except OSError as exc:
            logger.warning("Не удалось обновить бэкап %s: %s", self.backup_path, exc)

    def _find_corrupt_copy(self, content: bytes) -> Path | None:
        prefix = f"{self.path.name}.corrupt-"
        try:
            candidates = sorted(self.path.parent.iterdir())
        except OSError:
            return None
        for candidate in candidates:
            if not candidate.name.startswith(prefix):
                continue
            try:
                if candidate.stat().st_size != len(content):
                    continue
                if candidate.read_bytes() == content:
                    return candidate
            except OSError:
                continue
        return None

    def _backup_corrupt(self) -> Path | None:
        try:
            content = self.path.read_bytes()
        except OSError as exc:
            logger.warning("Не удалось прочитать повреждённый файл: %s", exc)
            return None
        existing = self._find_corrupt_copy(content)
        if existing is not None:
            return existing
        timestamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        target = self.path.with_suffix(self.path.suffix + f".corrupt-{timestamp}")
        index = 1
        while target.exists():
            target = self.path.with_suffix(
                self.path.suffix + f".corrupt-{timestamp}-{index}"
            )
            index += 1
        try:
            shutil.copy2(self.path, target)
        except OSError as exc:
            logger.warning("Не удалось создать копию повреждённого файла: %s", exc)
            return None
        return target

    @contextmanager
    def locked(self) -> Iterator[None]:
        lock_path = self._lock_path()
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            handle = lock_path.open("a+b")
        except OSError as exc:
            raise StoreError(
                f"Не удалось открыть блокировку {lock_path}: {exc}"
            ) from exc
        with handle:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            self._acquire_lock(handle.fileno(), lock_path)
            try:
                yield
            finally:
                self._release_lock(handle.fileno())

    def _acquire_lock(self, fileno: int, lock_path: Path) -> None:
        deadline = time.monotonic() + self.lock_timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(fileno, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fileno, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise StoreError(
                        f"Не удалось заблокировать {lock_path} "
                        f"за {self.lock_timeout:.1f} с"
                    ) from exc
                time.sleep(LOCK_POLL_SECONDS)

    def _release_lock(self, fileno: int) -> None:
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(fileno, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fileno, fcntl.LOCK_UN)
        except OSError as exc:
            logger.warning("Не удалось снять блокировку %s: %s", self.path, exc)
