from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from opencode_manager.services.projects import (
    DEFAULT_DATA,
    ProjectExistsError,
    ProjectLookupError,
    ProjectService,
    format_last_used,
)
from opencode_manager.storage.json_store import JsonStore, StoreError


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


def test_update_rejects_duplicate_path(tmp_path: Path) -> None:
    service = _service(tmp_path)
    first = _make_project_dir(tmp_path, "first")
    second = _make_project_dir(tmp_path, "second")
    one = service.add(first, "One")
    service.add(second, "Two")

    with pytest.raises(ProjectExistsError):
        service.update(one.id, path=second)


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

    service.mark_launched("valid")
    saved = json.loads((tmp_path / "projects.json").read_text(encoding="utf-8"))
    assert {"broken": True} in saved["projects"]
    assert saved["version"] == 2


def test_unknown_fields_are_preserved(tmp_path: Path) -> None:
    data = {
        "version": 1,
        "custom": {"owner": "test"},
        "projects": [
            {
                "id": "valid",
                "name": "Valid",
                "path": str(tmp_path),
                "created_at": "2026-01-01T00:00:00+00:00",
                "color": "red",
                "nested": {"keep": True},
            }
        ],
        "last_selected_id": None,
    }
    path = tmp_path / "projects.json"
    store = JsonStore(path, DEFAULT_DATA)
    store.save(data)

    service = ProjectService(store)
    service.update("valid", name="Renamed")

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["custom"] == {"owner": "test"}
    assert saved["projects"][0]["color"] == "red"
    assert saved["projects"][0]["nested"] == {"keep": True}
    assert saved["projects"][0]["name"] == "Renamed"


def test_two_services_merge_changes(tmp_path: Path) -> None:
    path = tmp_path / "projects.json"
    first = ProjectService(JsonStore(path, DEFAULT_DATA))
    second = ProjectService(JsonStore(path, DEFAULT_DATA))

    first.add(_make_project_dir(tmp_path, "one"), "One")
    second.add(_make_project_dir(tmp_path, "two"), "Two")

    reloaded = ProjectService(JsonStore(path, DEFAULT_DATA))
    assert [project.name for project in reloaded.projects] == ["One", "Two"]


def test_save_failure_rolls_back_memory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(tmp_path)
    project_dir = _make_project_dir(tmp_path, "alpha")
    service.add(_make_project_dir(tmp_path, "beta"), "Beta")

    def fail_replace(source: str | Path, target: str | Path) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(
        "opencode_manager.storage.json_store.os.replace",
        fail_replace,
    )

    with pytest.raises(StoreError):
        service.add(project_dir, "Alpha")

    assert [project.name for project in service.projects] == ["Beta"]


def test_add_duplicate_path_raises(tmp_path: Path) -> None:
    service = _service(tmp_path)
    project_dir = _make_project_dir(tmp_path, "alpha")
    service.add(project_dir, "Alpha")

    with pytest.raises(ProjectExistsError):
        service.add(project_dir, "Other")


def test_add_allows_more_than_nine_projects(tmp_path: Path) -> None:
    service = _service(tmp_path)
    for index in range(25):
        service.add(_make_project_dir(tmp_path, f"project-{index}"), f"Project {index}")

    assert len(service.projects) == 25
    assert service.projects[-1].name == "Project 24"


def test_mark_launched_repairs_invalid_counter(tmp_path: Path) -> None:
    data = {
        "projects": [
            {
                "id": "valid",
                "name": "Valid",
                "path": str(tmp_path),
                "created_at": "2026-01-01T00:00:00+00:00",
                "launch_count": "broken",
            }
        ]
    }
    path = tmp_path / "projects.json"
    store = JsonStore(path, DEFAULT_DATA)
    store.save(data)
    service = ProjectService(store)

    assert service.mark_launched("valid") is True
    assert service.get("valid").launch_count == 1


def test_project_args_are_persisted(tmp_path: Path) -> None:
    service = _service(tmp_path)
    project = service.add(
        _make_project_dir(tmp_path, "alpha"),
        "Alpha",
        ["--model", "provider/model"],
    )

    reloaded = _service(tmp_path)
    assert reloaded.get(project.id).args == ["--model", "provider/model"]

    service.update(project.id, args=[])
    assert _service(tmp_path).get(project.id).args == []


def test_newer_data_version_is_refused_and_not_modified(tmp_path: Path) -> None:
    path = tmp_path / "projects.json"
    original = '{"version": 99, "projects": []}\n'
    path.write_text(original, encoding="utf-8")

    with pytest.raises(StoreError, match="более новой"):
        _service(tmp_path)

    assert path.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("version", ["2", True, 0, -1, None])
def test_invalid_data_version_is_refused(tmp_path: Path, version: object) -> None:
    path = tmp_path / "projects.json"
    path.write_text(json.dumps({"version": version, "projects": []}), encoding="utf-8")

    with pytest.raises(StoreError, match="версия"):
        _service(tmp_path)


@pytest.mark.parametrize("payload_version", [1, None])
def test_old_or_missing_version_is_migrated_in_memory(
    tmp_path: Path, payload_version: int | None
) -> None:
    path = tmp_path / "projects.json"
    project = {
        "id": "p1",
        "name": "Old",
        "path": str(tmp_path),
        "created_at": "2026-01-01T00:00:00+00:00",
    }
    payload: dict[str, object] = {"projects": [project]}
    if payload_version is not None:
        payload["version"] = payload_version
    path.write_text(json.dumps(payload), encoding="utf-8")

    service = _service(tmp_path)

    assert [item.name for item in service.projects] == ["Old"]
    assert service.projects[0].args == []
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk.get("version") == payload_version

    service.mark_launched("p1")
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 2


def test_refresh_picks_up_changes_from_another_instance(tmp_path: Path) -> None:
    first = _service(tmp_path)
    second = _service(tmp_path)

    first.add(_make_project_dir(tmp_path, "one"), "One")
    assert second.projects == []

    assert second.refresh() is True
    assert [project.name for project in second.projects] == ["One"]
    assert second.refresh() is False


def test_own_save_does_not_trigger_refresh(tmp_path: Path) -> None:
    service = _service(tmp_path)
    service.add(_make_project_dir(tmp_path, "one"), "One")
    assert service.refresh() is False

    project = service.projects[0]
    service.mark_launched(project.id)
    assert service.refresh() is False


def test_reload_raises_store_error_for_corrupt_file(tmp_path: Path) -> None:
    service = _service(tmp_path)
    service.add(_make_project_dir(tmp_path, "one"), "One")
    (tmp_path / "projects.json").write_text("{broken", encoding="utf-8")

    with pytest.raises(StoreError):
        service.refresh()


def test_mark_launched_does_not_rotate_backups(tmp_path: Path) -> None:
    store = JsonStore(tmp_path / "projects.json", DEFAULT_DATA)
    service = ProjectService(store)
    project = service.add(_make_project_dir(tmp_path, "one"), "One")
    service.add(_make_project_dir(tmp_path, "two"), "Two")
    backup_before = store.backup_path.read_text(encoding="utf-8")
    assert [item["name"] for item in json.loads(backup_before)["projects"]] == ["One"]

    for _ in range(3):
        service.mark_launched(project.id)

    assert store.backup_path.read_text(encoding="utf-8") == backup_before
    assert not store._backup_index_path(1).exists()
    assert service.get(project.id).launch_count == 3


def test_add_edit_delete_still_rotate_backups(tmp_path: Path) -> None:
    store = JsonStore(tmp_path / "projects.json", DEFAULT_DATA)
    service = ProjectService(store)
    project = service.add(_make_project_dir(tmp_path, "one"), "One")
    service.update(project.id, name="Renamed")
    service.delete(project.id)

    assert store.backup_path.exists()
    assert store._backup_index_path(1).exists()


def test_format_last_used() -> None:
    assert format_last_used(None) == "—"
    assert format_last_used("not-a-date") == "not-a-date"
    formatted = format_last_used("2026-01-02T03:04:05+00:00")
    assert "2026" in formatted
    assert ":" in formatted
