from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from ..storage.json_store import JsonStore, StoreError
from .validator import ValidationError, normalize_project_path

logger = logging.getLogger(__name__)

DATA_VERSION = 2
DEFAULT_DATA: dict[str, Any] = {
    "version": DATA_VERSION,
    "projects": [],
    "last_selected_id": None,
}

T = TypeVar("T")


@dataclass
class Project:
    id: str
    name: str
    path: str
    created_at: str
    last_used_at: str | None = None
    launch_count: int = 0
    args: list[str] = field(default_factory=list)


class ProjectLookupError(Exception):
    pass


class ProjectExistsError(Exception):
    pass


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _path_key(value: str | Path) -> str:
    return os.path.normcase(str(value))


def _normalized_path_key(value: str | Path) -> str | None:
    try:
        return _path_key(normalize_project_path(value))
    except ValidationError:
        return None


def _safe_project(raw: Any) -> Project | None:
    if not isinstance(raw, dict):
        return None
    project_id = raw.get("id")
    name = raw.get("name")
    path = raw.get("path")
    created_at = raw.get("created_at")
    if not isinstance(project_id, str) or not project_id:
        return None
    if not isinstance(name, str) or not name:
        return None
    if not isinstance(path, str) or not path:
        return None
    if not isinstance(created_at, str) or not created_at:
        created_at = _now_iso()
    last_used_at = raw.get("last_used_at")
    if last_used_at is not None and not isinstance(last_used_at, str):
        last_used_at = None
    try:
        launch_count = int(raw.get("launch_count", 0))
    except (TypeError, ValueError):
        launch_count = 0
    if launch_count < 0:
        launch_count = 0
    raw_args = raw.get("args")
    if isinstance(raw_args, list):
        args = [item for item in raw_args if isinstance(item, str)]
    else:
        args = []
    return Project(
        id=project_id,
        name=name,
        path=path,
        created_at=created_at,
        last_used_at=last_used_at,
        launch_count=launch_count,
        args=args,
    )


def _raw_id(raw: Any) -> str | None:
    if not isinstance(raw, dict):
        return None
    value = raw.get("id")
    return value if isinstance(value, str) and value else None


class ProjectService:
    def __init__(self, store: JsonStore) -> None:
        self._store = store
        self._signature: tuple[int, int] | None = None
        self._data: dict[str, Any] = {}
        self._reload()

    def _prepare(self, data: Any) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise StoreError(
                f"{self._store.path}: ожидался объект JSON, "
                f"получен {type(data).__name__}"
            )
        raw_projects = data.get("projects")
        if raw_projects is None:
            data["projects"] = []
        elif not isinstance(raw_projects, list):
            raise StoreError(f"{self._store.path}: поле projects должно быть списком")
        self._migrate(data)
        data.setdefault("last_selected_id", None)
        valid_ids = {
            project.id
            for item in data["projects"]
            if (project := _safe_project(item)) is not None
        }
        if data["last_selected_id"] not in valid_ids:
            data["last_selected_id"] = None
        return data

    def _migrate(self, data: dict[str, Any]) -> None:
        """Приводит данные к текущему формату только в памяти."""
        version = data.get("version", 1)
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise StoreError(
                f"{self._store.path}: некорректная версия данных: {version!r}"
            )
        if version > DATA_VERSION:
            raise StoreError(
                f"{self._store.path}: файл создан более новой версией opm "
                f"(формат {version}, поддерживается до {DATA_VERSION}). "
                "Обновите opm; файл не изменён."
            )
        data["version"] = DATA_VERSION

    def _reload(self) -> None:
        signature = self._store.signature()
        self._data = self._prepare(self._store.load())
        self._signature = signature

    def reload(self) -> None:
        """Принудительно перечитывает файл (под блокировкой записи)."""
        with self._store.locked():
            self._reload()

    def refresh(self) -> bool:
        """Перечитывает файл, только если его изменил другой экземпляр."""
        if self._store.signature() == self._signature:
            return False
        self.reload()
        return True

    def _transaction(self, mutate: Callable[[], T], *, backup: bool = True) -> T:
        with self._store.locked():
            self._reload()
            result = mutate()
            try:
                self._store.save(self._data, backup=backup)
            except StoreError:
                self._reload()
                raise
            self._signature = self._store.signature()
            return result

    def _find_raw(self, project_id: str) -> dict[str, Any] | None:
        for item in self._data["projects"]:
            if _raw_id(item) == project_id:
                return item
        return None

    @property
    def projects(self) -> list[Project]:
        result: list[Project] = []
        for item in self._data["projects"]:
            project = _safe_project(item)
            if project is not None:
                result.append(project)
        return result

    @property
    def last_selected_id(self) -> str | None:
        value = self._data.get("last_selected_id")
        return value if isinstance(value, str) else None

    def get(self, project_id: str) -> Project | None:
        raw = self._find_raw(project_id)
        return _safe_project(raw) if raw is not None else None

    def find_by_path(self, path: Path | str) -> Project | None:
        target = _normalized_path_key(path)
        if target is None:
            return None
        for item in self._data["projects"]:
            if not isinstance(item, dict):
                continue
            stored_path = item.get("path")
            if not isinstance(stored_path, str):
                continue
            stored = _normalized_path_key(stored_path) or _path_key(stored_path)
            if stored == target:
                return _safe_project(item)
        return None

    def add(
        self,
        path: Path,
        name: str,
        args: Sequence[str] | None = None,
    ) -> Project:
        project = Project(
            id=str(uuid.uuid4()),
            name=name,
            path=str(path),
            created_at=_now_iso(),
            args=list(args or []),
        )

        def mutate() -> Project:
            if self.find_by_path(path) is not None:
                raise ProjectExistsError(f"Проект с таким путём уже есть: {path}")
            self._data["projects"].append(asdict(project))
            return project

        result = self._transaction(mutate)
        logger.info("Добавлен проект %s (%s)", name, path)
        return result

    def update(
        self,
        project_id: str,
        *,
        name: str | None = None,
        path: Path | None = None,
        args: Sequence[str] | None = None,
    ) -> Project | None:
        def mutate() -> Project | None:
            raw = self._find_raw(project_id)
            if raw is None:
                return None
            if name is not None:
                raw["name"] = name
            if path is not None:
                target = _normalized_path_key(path)
                if target is not None:
                    for item in self._data["projects"]:
                        if not isinstance(item, dict) or _raw_id(item) == project_id:
                            continue
                        stored_path = item.get("path")
                        if not isinstance(stored_path, str):
                            continue
                        stored = _normalized_path_key(stored_path) or _path_key(
                            stored_path
                        )
                        if stored == target:
                            raise ProjectExistsError(
                                f"Проект с таким путём уже есть: {path}"
                            )
                raw["path"] = str(path)
            if args is not None:
                raw["args"] = list(args)
            return _safe_project(raw)

        result = self._transaction(mutate)
        if result is not None:
            logger.info("Изменён проект %s", project_id)
        return result

    def delete(self, project_id: str) -> bool:
        def mutate() -> bool:
            before = len(self._data["projects"])
            self._data["projects"] = [
                item for item in self._data["projects"] if _raw_id(item) != project_id
            ]
            if len(self._data["projects"]) == before:
                return False
            if self._data.get("last_selected_id") == project_id:
                self._data["last_selected_id"] = None
            return True

        result = self._transaction(mutate)
        if result:
            logger.info("Удалён проект %s", project_id)
        return result

    def mark_launched(self, project_id: str) -> bool:
        def mutate() -> bool:
            raw = self._find_raw(project_id)
            if raw is None:
                return False
            raw["last_used_at"] = _now_iso()
            try:
                count = int(raw.get("launch_count", 0))
            except (TypeError, ValueError):
                count = 0
            raw["launch_count"] = max(0, count) + 1
            self._data["last_selected_id"] = project_id
            return True

        result = self._transaction(mutate, backup=False)
        if result:
            logger.info("Запущен проект %s", project_id)
        else:
            logger.warning("mark_launched: проект %s не найден", project_id)
        return result

    def resolve_target(self, target: str) -> Project:
        query = target.strip()
        if not query:
            raise ProjectLookupError("Пустой идентификатор проекта")
        projects = self.projects
        matches = [project for project in projects if project.id == query]
        if not matches:
            target_path = _normalized_path_key(query)
            if target_path is not None:
                matches = [
                    project
                    for project in projects
                    if (_normalized_path_key(project.path) or _path_key(project.path))
                    == target_path
                ]
        if not matches:
            matches = [
                project
                for project in projects
                if project.name.casefold() == query.casefold()
            ]
        if not matches:
            matches = [project for project in projects if project.id.startswith(query)]
        if not matches:
            raise ProjectLookupError(f"Проект не найден: {query}")
        if len(matches) > 1:
            names = ", ".join(
                f"{project.name} ({project.id[:8]})" for project in matches
            )
            raise ProjectLookupError(
                f"Неоднозначный проект: {query}. Совпадения: {names}"
            )
        return matches[0]


def format_last_used(value: str | None) -> str:
    if not value:
        return "—"
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone().strftime("%Y-%m-%d %H:%M")
