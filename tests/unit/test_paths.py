from __future__ import annotations

from pathlib import Path

import pytest

from opencode_manager.config.paths import (
    DEFAULT_PROJECTS_DIR,
    resolve_log_dir,
    resolve_projects_dir,
    resolve_state_dir,
)


def test_default_state_dir_is_project_data_state() -> None:
    state_dir = resolve_state_dir()
    assert state_dir.name == "state"
    assert state_dir.parent.name == "data"


def test_default_log_dir_is_project_data_logs() -> None:
    log_dir = resolve_log_dir()
    assert log_dir.name == "logs"
    assert log_dir.parent.name == "data"


def test_state_dir_env_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom = tmp_path / "custom-state"
    monkeypatch.setenv("OPENCODE_MANAGER_STATE_DIR", str(custom))
    assert resolve_state_dir() == custom.resolve()


def test_state_dir_argument_has_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir = tmp_path / "env-state"
    override = tmp_path / "arg-state"
    monkeypatch.setenv("OPENCODE_MANAGER_STATE_DIR", str(env_dir))
    assert resolve_state_dir(str(override)) == override.resolve()


def test_log_dir_env_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    custom = tmp_path / "custom-logs"
    monkeypatch.setenv("OPENCODE_MANAGER_LOG_DIR", str(custom))
    assert resolve_log_dir() == custom.resolve()


def test_default_projects_dir() -> None:
    assert resolve_projects_dir() == DEFAULT_PROJECTS_DIR


def test_projects_dir_env_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom = tmp_path / "custom-projects"
    monkeypatch.setenv("OPENCODE_MANAGER_PROJECTS_DIR", str(custom))
    assert resolve_projects_dir() == custom.resolve()
