"""Pure project-list logic shared by the TUI and tests."""

from __future__ import annotations

import shlex
from dataclasses import dataclass

from ..services.projects import Project
from ..services.validator import ValidationError

SORT_MODES = ("added", "recent", "name")
SORT_LABELS = {
    "added": "добавление",
    "recent": "последний запуск",
    "name": "имя",
}


@dataclass
class MenuState:
    """Состояние списка проектов, которое переживает перерисовки и запуски."""

    search: str = ""
    sort_mode: str = "added"
    selected_id: str | None = None


def sort_projects(projects: list[Project], mode: str) -> list[Project]:
    if mode == "recent":
        return sorted(
            projects,
            key=lambda project: (
                project.last_used_at or "",
                project.name.casefold(),
            ),
            reverse=True,
        )
    if mode == "name":
        return sorted(
            projects,
            key=lambda project: (project.name.casefold(), project.path.casefold()),
        )
    return list(projects)


def filter_projects(projects: list[Project], query: str) -> list[Project]:
    needle = query.strip().casefold()
    if not needle:
        return list(projects)
    return [
        project
        for project in projects
        if needle in project.name.casefold() or needle in project.path.casefold()
    ]


def visible_projects(projects: list[Project], state: MenuState) -> list[Project]:
    return filter_projects(sort_projects(projects, state.sort_mode), state.search)


def next_sort_mode(mode: str) -> str:
    index = (SORT_MODES.index(mode) + 1) % len(SORT_MODES)
    return SORT_MODES[index]


def parse_opencode_args(raw: str) -> list[str]:
    try:
        parts = shlex.split(raw, posix=False)
    except ValueError as exc:
        raise ValidationError(f"Некорректные аргументы: {exc}") from exc
    result: list[str] = []
    for part in parts:
        if len(part) >= 2 and part[0] == part[-1] and part[0] in "\"'":
            part = part[1:-1]
        result.append(part)
    return result
