from __future__ import annotations

from opencode_manager.cli.menus import clamp_page, page_count, page_items
from opencode_manager.services.projects import Project


def _project(index: int) -> Project:
    return Project(
        id=str(index),
        name=f"Project {index}",
        path=f"C:/projects/{index}",
        created_at="2026-01-01T00:00:00+00:00",
    )


def test_page_count() -> None:
    assert page_count(0) == 1
    assert page_count(1) == 1
    assert page_count(9) == 1
    assert page_count(10) == 2
    assert page_count(19) == 3


def test_clamp_page() -> None:
    assert clamp_page(-1, 20) == 0
    assert clamp_page(0, 20) == 0
    assert clamp_page(1, 20) == 1
    assert clamp_page(99, 20) == 2


def test_page_items() -> None:
    projects = [_project(index) for index in range(20)]
    first = page_items(projects, 0)
    second = page_items(projects, 1)
    assert [project.id for project in first] == [str(i) for i in range(9)]
    assert [project.id for project in second] == [str(i) for i in range(9, 18)]
