from __future__ import annotations

import pytest

from opencode_manager.cli.model import (
    MenuState,
    filter_projects,
    next_sort_mode,
    parse_opencode_args,
    sort_projects,
    visible_projects,
)
from opencode_manager.services.projects import Project
from opencode_manager.services.validator import ValidationError


def _project(
    index: int,
    *,
    name: str | None = None,
    last_used_at: str | None = None,
) -> Project:
    return Project(
        id=str(index),
        name=name or f"Project {index}",
        path=f"C:/projects/{index}",
        created_at="2026-01-01T00:00:00+00:00",
        last_used_at=last_used_at,
    )


def test_filter_projects_by_name_and_path() -> None:
    projects = [
        _project(1, name="Alpha"),
        _project(2, name="Beta"),
    ]
    assert [project.id for project in filter_projects(projects, "alp")] == ["1"]
    assert [project.id for project in filter_projects(projects, "projects/2")] == ["2"]
    assert filter_projects(projects, "  ") == projects


def test_sort_projects_recent_and_name() -> None:
    projects = [
        _project(1, name="Beta", last_used_at="2026-01-01T00:00:00+00:00"),
        _project(2, name="Alpha", last_used_at="2026-02-01T00:00:00+00:00"),
        _project(3, name="Gamma"),
    ]
    assert [project.id for project in sort_projects(projects, "recent")] == [
        "2",
        "1",
        "3",
    ]
    assert [project.id for project in sort_projects(projects, "name")] == [
        "2",
        "1",
        "3",
    ]
    assert [project.id for project in sort_projects(projects, "added")] == [
        "1",
        "2",
        "3",
    ]


def test_next_sort_mode_cycles() -> None:
    assert next_sort_mode("added") == "recent"
    assert next_sort_mode("recent") == "name"
    assert next_sort_mode("name") == "added"


def test_visible_projects_applies_sort_and_filter() -> None:
    projects = [
        _project(1, name="Beta"),
        _project(2, name="Alpha"),
        _project(3, name="Alphabet"),
    ]
    state = MenuState(search="alpha", sort_mode="name")

    assert [project.id for project in visible_projects(projects, state)] == ["2", "3"]


def test_parse_opencode_args() -> None:
    assert parse_opencode_args('--model "provider/model" --flag') == [
        "--model",
        "provider/model",
        "--flag",
    ]
    assert parse_opencode_args("") == []


def test_parse_opencode_args_reports_unbalanced_quotes() -> None:
    with pytest.raises(ValidationError):
        parse_opencode_args('"unbalanced')
