from __future__ import annotations

import logging
import os
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..storage.json_store import JsonStore
from .validator import ValidationError, normalize_project_path

logger = logging.getLogger(__name__)

DEFAULT_DATA: dict[str, Any] = {
    "version": 1,
    "projects": [],
    "last_selected_id": None,
}


@dataclass
class Project:
    id: str
    name: str
    path: str
    created_at: str
    last_used_at: str | None = None
    launch_count: int = 0


class ProjectLookupError(Exception):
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
    return Project(
        id=project_id,
        name=name,
        path=path,
        created_at=created_at,
        last_used_at=last_used_at,
        launch_count=launch_count,
    )


class ProjectService:
    def __init__(self, store: JsonStore) -> None:
        self._store = store
        data = store.load()
        if not isinstance(data, dict):
            logger.warning(
                "projects.json: ожидался объект, получен %s", type(data).__name__
            )
            data = {}
        raw_projects = data.get("projects")
        projects: list[Project] = []
        if isinstance(raw_projects, list):
            for item in raw_projects:
                project = _safe_project(item)
                if project is None:
                    logger.warning("projects.json: пропущена некорректная запись")
                    continue
                projects.append(project)
        elif raw_projects is not None:
            logger.warning("projects.json: поле projects должно быть списком")
        last_selected_id = data.get("last_selected_id")
        if not isinstance(last_selected_id, str):
            last_selected_id = None
        if last_selected_id is not None and not any(
            project.id == last_selected_id for project in projects
        ):
            last_selected_id = None
        self._data: dict[str, Any] = {
            "version": 1,
            "projects": [asdict(project) for project in projects],
            "last_selected_id": last_selected_id,
        }

    @property
    def projects(self) -> list[Project]:
        return [Project(**item) for item in self._data["projects"]]

    @property
    def last_selected_id(self) -> str | None:
        value = self._data.get("last_selected_id")
        return value if isinstance(value, str) else None

    def save(self) -> None:
        self._store.save(self._data)

    def get(self, project_id: str) -> Project | None:
        for item in self._data["projects"]:
            if item["id"] == project_id:
                return Project(**item)
        return None

    def find_by_path(self, path: Path | str) -> Project | None:
        target = _normalized_path_key(path)
        if target is None:
            return None
        for item in self._data["projects"]:
            stored = _normalized_path_key(item["path"]) or _path_key(item["path"])
            if stored == target:
                return Project(**item)
        return None

    def add(self, path: Path, name: str) -> Project:
        project = Project(
            id=str(uuid.uuid4()),
            name=name,
            path=str(path),
            created_at=_now_iso(),
        )
        self._data["projects"].append(asdict(project))
        self.save()
        logger.info("Добавлен проект %s (%s)", name, path)
        return project

    def update(
        self,
        project_id: str,
        *,
        name: str | None = None,
        path: Path | None = None,
    ) -> Project | None:
        for item in self._data["projects"]:
            if item["id"] == project_id:
                if name is not None:
                    item["name"] = name
                if path is not None:
                    item["path"] = str(path)
                self.save()
                logger.info("Изменён проект %s", project_id)
                return Project(**item)
        return None

    def delete(self, project_id: str) -> bool:
        before = len(self._data["projects"])
        self._data["projects"] = [
            item for item in self._data["projects"] if item["id"] != project_id
        ]
        if len(self._data["projects"]) == before:
            return False
        if self._data.get("last_selected_id") == project_id:
            self._data["last_selected_id"] = None
        self.save()
        logger.info("Удалён проект %s", project_id)
        return True

    def mark_launched(self, project_id: str) -> None:
        for item in self._data["projects"]:
            if item["id"] == project_id:
                item["last_used_at"] = _now_iso()
                item["launch_count"] = int(item.get("launch_count", 0)) + 1
                self._data["last_selected_id"] = project_id
                self.save()
                logger.info("Запущен проект %s", item["name"])
                return
        logger.warning("mark_launched: проект %s не найден", project_id)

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
