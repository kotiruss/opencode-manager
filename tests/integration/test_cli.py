from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

import pytest

from opencode_manager.__main__ import main


def _base_args(tmp_path: Path) -> list[str]:
    return [
        "--no-color",
        "--state-dir",
        str(tmp_path / "state"),
        "--log-dir",
        str(tmp_path / "logs"),
    ]


def _make_project_dir(tmp_path: Path, name: str = "project") -> Path:
    path = tmp_path / name
    path.mkdir()
    return path


def _read_state(tmp_path: Path) -> dict:
    path = tmp_path / "state" / "projects.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _write_fake_opencode(tmp_path: Path, exit_code: int = 7) -> tuple[Path, Path, Path]:
    cwd_file = tmp_path / "cwd.txt"
    args_file = tmp_path / "args.txt"
    fake = tmp_path / "opencode.cmd"
    fake.write_text(
        "@echo off\r\n"
        f'cd > "{cwd_file}"\r\n'
        f'echo %* > "{args_file}"\r\n'
        f"exit /b {exit_code}\r\n",
        encoding="utf-8",
    )
    return (fake, cwd_file, args_file)


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "opm 0.1.0" in capsys.readouterr().out


def test_add_list_edit_remove(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project_dir = _make_project_dir(tmp_path, "demo")

    assert main([*_base_args(tmp_path), "add", str(project_dir), "--name", "Demo"]) == 0
    state = _read_state(tmp_path)
    assert state["projects"][0]["name"] == "Demo"
    assert state["projects"][0]["path"] == str(project_dir.resolve())
    capsys.readouterr()

    assert main([*_base_args(tmp_path), "list", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["projects"][0]["name"] == "Demo"

    assert main([*_base_args(tmp_path), "edit", "Demo", "--name", "Renamed"]) == 0
    assert _read_state(tmp_path)["projects"][0]["name"] == "Renamed"
    capsys.readouterr()

    assert main([*_base_args(tmp_path), "remove", "Renamed", "--yes"]) == 0
    assert _read_state(tmp_path)["projects"] == []


def test_list_empty(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([*_base_args(tmp_path), "list"]) == 0
    assert "Проектов нет." in capsys.readouterr().out


def test_add_duplicate_path(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project_dir = _make_project_dir(tmp_path)

    assert main([*_base_args(tmp_path), "add", str(project_dir)]) == 0
    capsys.readouterr()
    assert main([*_base_args(tmp_path), "add", str(project_dir)]) == 1
    assert "уже есть" in capsys.readouterr().err


def test_add_accepts_extra_quotes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project_dir = _make_project_dir(tmp_path, "demo")

    raw = f'  "{project_dir}" "  '
    assert main([*_base_args(tmp_path), "add", raw]) == 0
    assert _read_state(tmp_path)["projects"][0]["path"] == str(project_dir.resolve())


def test_add_accepts_file_uri(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project_dir = _make_project_dir(tmp_path, "demo")

    assert main([*_base_args(tmp_path), "add", project_dir.as_uri()]) == 0
    assert _read_state(tmp_path)["projects"][0]["path"] == str(project_dir.resolve())


def test_add_expands_powershell_environment(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir = _make_project_dir(tmp_path, "demo")
    monkeypatch.setenv("OPM_TEST_PROJECT", str(project_dir))

    assert main([*_base_args(tmp_path), "add", "$env:OPM_TEST_PROJECT"]) == 0
    assert _read_state(tmp_path)["projects"][0]["path"] == str(project_dir.resolve())


def test_add_duplicate_path_variant(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project_dir = _make_project_dir(tmp_path)

    assert main([*_base_args(tmp_path), "add", str(project_dir)]) == 0
    capsys.readouterr()
    assert main([*_base_args(tmp_path), "add", project_dir.as_uri()]) == 1
    assert "уже есть" in capsys.readouterr().err


def test_edit_target_path_variant(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project_dir = _make_project_dir(tmp_path, "demo")
    assert main([*_base_args(tmp_path), "add", str(project_dir), "--name", "Demo"]) == 0
    capsys.readouterr()

    target = f'"{project_dir}" "'
    assert main([*_base_args(tmp_path), "edit", target, "--name", "Renamed"]) == 0
    assert _read_state(tmp_path)["projects"][0]["name"] == "Renamed"


def test_edit_without_changes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project_dir = _make_project_dir(tmp_path)
    assert main([*_base_args(tmp_path), "add", str(project_dir)]) == 0
    capsys.readouterr()

    assert main([*_base_args(tmp_path), "edit", "project"]) == 1
    assert "--name" in capsys.readouterr().err


def test_remove_requires_yes_without_tty(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir = _make_project_dir(tmp_path, "demo")
    assert main([*_base_args(tmp_path), "add", str(project_dir), "--name", "Demo"]) == 0
    capsys.readouterr()
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))

    assert main([*_base_args(tmp_path), "remove", "Demo"]) == 1
    assert _read_state(tmp_path)["projects"][0]["name"] == "Demo"
    assert "--yes" in capsys.readouterr().err


def test_launch_unknown_target(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([*_base_args(tmp_path), "launch", "missing"]) == 1
    assert "не найден" in capsys.readouterr().err


@pytest.mark.skipif(os.name != "nt", reason="Runs a Windows .cmd stub")
def test_launch_saved_project_marks_launched(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project_dir = _make_project_dir(tmp_path, "demo")
    fake, cwd_file, args_file = _write_fake_opencode(tmp_path)
    assert main([*_base_args(tmp_path), "add", str(project_dir), "--name", "Demo"]) == 0
    capsys.readouterr()

    code = main(
        [
            *_base_args(tmp_path),
            "--opencode",
            str(fake),
            "launch",
            "Demo",
            "--",
            "-c",
        ]
    )

    assert code == 7
    actual_cwd = Path(cwd_file.read_text(encoding="utf-8").strip())
    assert actual_cwd.resolve() == project_dir.resolve()
    assert "-c" in args_file.read_text(encoding="utf-8")
    state = _read_state(tmp_path)
    assert state["projects"][0]["launch_count"] == 1
    assert state["last_selected_id"] == state["projects"][0]["id"]


@pytest.mark.skipif(os.name != "nt", reason="Runs a Windows .cmd stub")
def test_launch_unsaved_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project_dir = _make_project_dir(tmp_path, "unsaved")
    fake, cwd_file, _ = _write_fake_opencode(tmp_path)

    code = main(
        [
            *_base_args(tmp_path),
            "--opencode",
            str(fake),
            "launch",
            str(project_dir),
        ]
    )

    assert code == 7
    actual_cwd = Path(cwd_file.read_text(encoding="utf-8").strip())
    assert actual_cwd.resolve() == project_dir.resolve()
    assert not (tmp_path / "state" / "projects.json").exists()


@pytest.mark.skipif(os.name != "nt", reason="Runs a Windows .cmd stub")
def test_launch_unsaved_path_variant(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project_dir = _make_project_dir(tmp_path, "unsaved")
    fake, cwd_file, _ = _write_fake_opencode(tmp_path)

    code = main(
        [
            *_base_args(tmp_path),
            "--opencode",
            str(fake),
            "launch",
            project_dir.as_uri(),
        ]
    )

    assert code == 7
    actual_cwd = Path(cwd_file.read_text(encoding="utf-8").strip())
    assert actual_cwd.resolve() == project_dir.resolve()


@pytest.mark.skipif(os.name != "nt", reason="Runs a Windows .cmd stub")
def test_menu_returns_after_opencode_exit(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir = _make_project_dir(tmp_path, "demo")
    fake, _, _ = _write_fake_opencode(tmp_path, exit_code=0)
    assert main([*_base_args(tmp_path), "add", str(project_dir), "--name", "Demo"]) == 0
    capsys.readouterr()

    keys = iter(["1", "0"])
    monkeypatch.setattr("opencode_manager.cli.menus.get_key", lambda: next(keys))

    assert main([*_base_args(tmp_path), "--opencode", str(fake)]) == 0
    output = capsys.readouterr().out
    assert output.count("Менеджер проектов opencode") == 2
    assert _read_state(tmp_path)["projects"][0]["launch_count"] == 1


def test_log_file_created(tmp_path: Path) -> None:
    assert main([*_base_args(tmp_path), "list"]) == 0
    assert (tmp_path / "logs" / "app.log").exists()
