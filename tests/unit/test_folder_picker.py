from pathlib import Path

from opencode_manager.cli.folder_picker import (
    _dialog_start_directory,
    _picker_command,
    _start_directory,
)


def test_start_directory_returns_existing_dir(tmp_path: Path) -> None:
    assert _start_directory(str(tmp_path)) == tmp_path


def test_start_directory_uses_parent_for_missing_child(tmp_path: Path) -> None:
    missing = tmp_path / "nope"
    assert _start_directory(str(missing)) == tmp_path


def test_start_directory_strips_quotes(tmp_path: Path) -> None:
    assert _start_directory(f'"{tmp_path}"') == tmp_path


def test_start_directory_empty_returns_none() -> None:
    assert _start_directory("") is None
    assert _start_directory("   ") is None
    assert _start_directory(None) is None


def test_start_directory_expands_env(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("OPM_PICK", str(tmp_path))
    assert _start_directory("%OPM_PICK%") == tmp_path


def test_dialog_start_directory_falls_back_to_projects_dir(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("OPENCODE_MANAGER_PROJECTS_DIR", str(tmp_path))
    assert _dialog_start_directory("") == tmp_path
    assert _dialog_start_directory("   ") == tmp_path
    assert _dialog_start_directory(None) == tmp_path


def test_dialog_start_directory_prefers_existing_input(
    tmp_path: Path, monkeypatch
) -> None:
    projects_dir = tmp_path / "projects"
    typed_dir = tmp_path / "typed"
    projects_dir.mkdir()
    typed_dir.mkdir()
    monkeypatch.setenv("OPENCODE_MANAGER_PROJECTS_DIR", str(projects_dir))
    assert _dialog_start_directory(str(typed_dir)) == typed_dir


def test_picker_command_runs_package_module(tmp_path: Path) -> None:
    command = _picker_command(tmp_path)
    assert command[1:3] == ["-m", "opencode_manager.cli.folder_picker"]
    assert command[3] == str(tmp_path)


def test_picker_command_without_start_directory() -> None:
    assert _picker_command(None)[1:3] == ["-m", "opencode_manager.cli.folder_picker"]
