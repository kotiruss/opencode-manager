from __future__ import annotations

import os
from pathlib import Path

import pytest

from opencode_manager.services.projects import (
    DEFAULT_DATA,
    ProjectLookupError,
    ProjectService,
    format_last_used,
)
from opencode_manager.storage.json_store import JsonStore


def _service(tmp_path: Path) -> ProjectService:
    return ProjectService(JsonStore(tmp_path / "projects.json", DEFAULT_DATA))


def _make_project_dir(tmp_path: Path, name: str) -> Path:
    path = tmp_path / name
    path.mkdir()
    return path


def test_add_persists_and_find_by_path(tmp_path: Path) -> None:
    service = _service(tmp_path)
    project_dir = _make_project_dir(tmp_path, "alpha")
    project = service.add(project_dir, "Alpha")

    assert service.find_by_path(project_dir) == project
    reloaded = _service(tmp_path)
    assert [item.name for item in reloaded.projects] == ["Alpha"]
    assert reloaded.projects[0].path == str(project_dir)


def test_find_by_path_accepts_variants(tmp_path: Path) -> None:
    service = _service(tmp_path)
    project_dir = _make_project_dir(tmp_path, "alpha")
    project = service.add(project_dir, "Alpha")

    assert service.find_by_path(f'"{project_dir}"') == project
    assert service.find_by_path(f'"{project_dir}" "') == project
    assert service.find_by_path(project_dir.as_uri()) == project
    assert service.find_by_path(str(project_dir).replace("\\", "/")) == project
    if os.name == "nt":
        raw = str(project_dir).replace("\\", "\\\\")
        assert service.find_by_path(raw) == project


def test_resolve_target_accepts_path_variants(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(tmp_path)
    project_dir = _make_project_dir(tmp_path, "alpha")
    project = service.add(project_dir, "Alpha")

    assert service.resolve_target(f'"{project_dir}"') == project
    assert service.resolve_target(f'"{project_dir}" "') == project
    assert service.resolve_target(project_dir.as_uri()) == project
    monkeypatch.setenv("OPM_TEST_DIR", str(project_dir))
    assert service.resolve_target("$env:OPM_TEST_DIR") == project
    if os.name == "nt":
        raw = str(project_dir).replace("\\", "\\\\")
        assert service.resolve_target(raw) == project


def test_update_changes_name_and_path(tmp_path: Path) -> None:
    service = _service(tmp_path)
    first = _make_project_dir(tmp_path, "first")
    second = _make_project_dir(tmp_path, "second")
    project = service.add(first, "First")

    updated = service.update(project.id, name="Second", path=second)

    assert updated is not None
    assert updated.name == "Second"
    assert updated.path == str(second)
    assert service.find_by_path(second) == updated


def test_delete_removes_project_and_last_selected(tmp_path: Path) -> None:
    service = _service(tmp_path)
    project = service.add(_make_project_dir(tmp_path, "alpha"), "Alpha")
    service.mark_launched(project.id)

    assert service.delete(project.id) is True
    assert service.projects == []
    assert service.last_selected_id is None
    assert service.delete(project.id) is False


def test_mark_launched_updates_counters(tmp_path: Path) -> None:
    service = _service(tmp_path)
    project = service.add(_make_project_dir(tmp_path, "alpha"), "Alpha")

    service.mark_launched(project.id)
    updated = service.get(project.id)

    assert updated is not None
    assert updated.launch_count == 1
    assert updated.last_used_at is not None
    assert service.last_selected_id == project.id


def test_resolve_target_by_id_name_path_and_prefix(tmp_path: Path) -> None:
    service = _service(tmp_path)
    alpha_dir = _make_project_dir(tmp_path, "alpha")
    beta_dir = _make_project_dir(tmp_path, "beta")
    alpha = service.add(alpha_dir, "Alpha")
    beta = service.add(beta_dir, "Beta")

    assert service.resolve_target(alpha.id) == alpha
    assert service.resolve_target("alpha") == alpha
    assert service.resolve_target("ALPHA") == alpha
    assert service.resolve_target(str(alpha_dir)) == alpha
    assert service.resolve_target(alpha.id[:8]) == alpha
    assert service.resolve_target(str(beta_dir)) == beta


def test_resolve_target_rejects_ambiguous_names(tmp_path: Path) -> None:
    service = _service(tmp_path)
    service.add(_make_project_dir(tmp_path, "one"), "Same")
    service.add(_make_project_dir(tmp_path, "two"), "Same")

    with pytest.raises(ProjectLookupError):
        service.resolve_target("Same")


def test_resolve_target_rejects_unknown(tmp_path: Path) -> None:
    service = _service(tmp_path)
    with pytest.raises(ProjectLookupError):
        service.resolve_target("missing")


def test_malformed_entries_are_skipped(tmp_path: Path) -> None:
    data = {
        "projects": [
            {
                "id": "valid",
                "name": "Valid",
                "path": str(tmp_path),
                "created_at": "2026-01-01T00:00:00+00:00",
            },
            {"broken": True},
        ],
        "last_selected_id": "missing",
    }
    store = JsonStore(tmp_path / "projects.json", DEFAULT_DATA)
    store.save(data)

    service = ProjectService(store)

    assert [project.name for project in service.projects] == ["Valid"]
    assert service.last_selected_id is None


def test_format_last_used() -> None:
    assert format_last_used(None) == "—"
    assert format_last_used("not-a-date") == "not-a-date"
    formatted = format_last_used("2026-01-02T03:04:05+00:00")
    assert "2026" in formatted
    assert ":" in formatted
