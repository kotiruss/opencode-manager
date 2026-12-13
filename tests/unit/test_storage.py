from __future__ import annotations

import json
from pathlib import Path

import pytest

from opencode_manager.storage.json_store import JsonStore, StoreError


def test_load_missing_returns_independent_default(tmp_path: Path) -> None:
    default = {"projects": []}
    store = JsonStore(tmp_path / "data.json", default)
    loaded = store.load()
    loaded["projects"].append("item")
    assert default == {"projects": []}


def test_save_and_load_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "data.json"
    store = JsonStore(path, {})
    payload = {"projects": [{"id": "1", "name": "Демо"}]}
    store.save(payload)
    assert store.load() == payload
    assert not path.with_suffix(".json.tmp").exists()


def test_corrupt_json_creates_backup_and_fails(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    path.write_text("{not json", encoding="utf-8")
    store = JsonStore(path, {"projects": []})

    with pytest.raises(StoreError):
        store.load()

    backups = list(tmp_path.glob("data.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{not json"
    assert not store.backup_path.exists()


def test_identical_corrupt_file_is_not_copied_twice(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    path.write_text("{not json", encoding="utf-8")
    store = JsonStore(path, {"projects": []})

    for _ in range(3):
        with pytest.raises(StoreError):
            store.load()

    assert len(list(tmp_path.glob("data.json.corrupt-*"))) == 1


def test_different_corrupt_content_gets_its_own_copy(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    store = JsonStore(path, {"projects": []})

    path.write_text("{first", encoding="utf-8")
    with pytest.raises(StoreError):
        store.load()
    path.write_text("{second", encoding="utf-8")
    with pytest.raises(StoreError):
        store.load()

    contents = sorted(
        item.read_text(encoding="utf-8")
        for item in tmp_path.glob("data.json.corrupt-*")
    )
    assert contents == ["{first", "{second"]


def test_save_without_backup_keeps_rotation(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    store = JsonStore(path, {}, backup_count=2)
    store.save({"n": 1})
    store.save({"n": 2})
    assert json.loads(store.backup_path.read_text(encoding="utf-8")) == {"n": 1}

    store.save({"n": 3}, backup=False)

    assert json.loads(path.read_text(encoding="utf-8")) == {"n": 3}
    assert json.loads(store.backup_path.read_text(encoding="utf-8")) == {"n": 1}
    assert not store._backup_index_path(1).exists()


def test_signature_changes_after_save(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    store = JsonStore(path, {})
    assert store.signature() is None

    store.save({"n": 1})
    first = store.signature()
    store.save({"n": 22222})

    assert first is not None
    assert store.signature() != first


def test_read_error_is_not_treated_as_default(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    path.mkdir()
    store = JsonStore(path, {"projects": []})

    with pytest.raises(StoreError):
        store.load()

    assert not list(tmp_path.glob("*.bak*"))


def test_save_rotates_backups(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    store = JsonStore(path, {}, backup_count=2)

    store.save({"n": 1})
    assert not store.backup_path.exists()

    store.save({"n": 2})
    assert json.loads(store.backup_path.read_text(encoding="utf-8")) == {"n": 1}

    store.save({"n": 3})
    assert json.loads(store.backup_path.read_text(encoding="utf-8")) == {"n": 2}
    assert json.loads(store._backup_index_path(1).read_text(encoding="utf-8")) == {
        "n": 1
    }

    store.save({"n": 4})
    assert json.loads(store.backup_path.read_text(encoding="utf-8")) == {"n": 3}
    assert json.loads(store._backup_index_path(1).read_text(encoding="utf-8")) == {
        "n": 2
    }
    assert json.loads(store._backup_index_path(2).read_text(encoding="utf-8")) == {
        "n": 1
    }


def test_save_failure_keeps_previous_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "data.json"
    store = JsonStore(path, {})
    store.save({"n": 1})

    def fail_replace(source: str | Path, target: str | Path) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(
        "opencode_manager.storage.json_store.os.replace",
        fail_replace,
    )

    with pytest.raises(StoreError):
        store.save({"n": 2})

    assert json.loads(path.read_text(encoding="utf-8")) == {"n": 1}


def test_save_writes_utf8(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    store = JsonStore(path, {})
    store.save({"name": "Проект"})
    assert json.loads(path.read_text(encoding="utf-8"))["name"] == "Проект"
