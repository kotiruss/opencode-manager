from __future__ import annotations

import json
from pathlib import Path

from opencode_manager.storage.json_store import JsonStore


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


def test_corrupt_json_creates_backup(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    path.write_text("{not json", encoding="utf-8")
    store = JsonStore(path, {"projects": []})
    assert store.load() == {"projects": []}
    backup = store.backup_path
    assert backup.exists()
    assert backup.read_text(encoding="utf-8") == "{not json"


def test_save_writes_utf8(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    store = JsonStore(path, {})
    store.save({"name": "Проект"})
    assert json.loads(path.read_text(encoding="utf-8"))["name"] == "Проект"
