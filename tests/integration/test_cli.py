from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

import pytest

import opencode_manager.__main__ as main_module
from opencode_manager.__main__ import main
from opencode_manager.cli import tui as tui_module


@pytest.fixture(autouse=True)
def _launch_without_auditor(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests cover CLI wiring, not the GUI auditor startup."""

    for module in (main_module, tui_module):
        real_launch = module.launch_opencode

        def launch(
            *args: object,
            _real: object = real_launch,
            **kwargs: object,
        ) -> int:
            kwargs.setdefault("enable_auditor", False)
            return _real(*args, **kwargs)  # type: ignore[operator]

        monkeypatch.setattr(module, "launch_opencode", launch)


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
        'if "%~1"=="--version" (\r\n'
        "  echo opencode 2.4.5\r\n"
        "  exit /b 0\r\n"
        ")\r\n"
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


def test_add_allows_more_than_nine_projects(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for index in range(12):
        project_dir = _make_project_dir(tmp_path, f"project-{index}")
        assert main([*_base_args(tmp_path), "add", str(project_dir)]) == 0
    capsys.readouterr()

    projects = _read_state(tmp_path)["projects"]
    assert len(projects) == 12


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
def test_project_args_are_used_for_launch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project_dir = _make_project_dir(tmp_path, "demo")
    fake, _, args_file = _write_fake_opencode(tmp_path, exit_code=0)

    assert (
        main(
            [
                *_base_args(tmp_path),
                "add",
                str(project_dir),
                "--name",
                "Demo",
                "--arg=-c",
                "--arg=project",
            ]
        )
        == 0
    )
    assert _read_state(tmp_path)["projects"][0]["args"] == ["-c", "project"]

    code = main(
        [
            *_base_args(tmp_path),
            "--opencode",
            str(fake),
            "launch",
            "Demo",
            "--",
            "--model",
            "provider/model",
        ]
    )

    assert code == 0
    assert "-c project --model provider/model" in args_file.read_text(encoding="utf-8")


@pytest.mark.skipif(os.name != "nt", reason="Runs a Windows .cmd stub")
def test_edit_can_clear_project_args(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project_dir = _make_project_dir(tmp_path, "demo")
    assert main([*_base_args(tmp_path), "add", str(project_dir), "--arg=-c"]) == 0
    capsys.readouterr()

    assert main([*_base_args(tmp_path), "edit", "demo", "--clear-args"]) == 0
    assert _read_state(tmp_path)["projects"][0]["args"] == []


def test_default_command_runs_interactive_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, object]] = []

    class FakeApp:
        def __init__(self, *args: object, **kwargs: object) -> None:
            calls.append(kwargs)

        def run(self) -> int:
            return 0

    monkeypatch.setattr("opencode_manager.__main__.App", FakeApp)

    assert main([*_base_args(tmp_path)]) == 0
    assert calls


def test_corrupt_state_is_not_overwritten(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    state_file = state_dir / "projects.json"
    state_file.write_text("{broken", encoding="utf-8")

    assert main([*_base_args(tmp_path), "list"]) == 1
    assert state_file.read_text(encoding="utf-8") == "{broken"
    assert "Повреждён JSON" in capsys.readouterr().err


def test_newer_state_version_is_refused_and_not_modified(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    state_file = state_dir / "projects.json"
    original = '{"version": 99, "projects": []}\n'
    state_file.write_text(original, encoding="utf-8")

    assert main([*_base_args(tmp_path), "list"]) == 1
    assert state_file.read_text(encoding="utf-8") == original
    assert "более новой версией" in capsys.readouterr().err


def test_repeated_runs_do_not_multiply_corrupt_copies(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    (state_dir / "projects.json").write_text("{broken", encoding="utf-8")

    for _ in range(3):
        assert main([*_base_args(tmp_path), "list"]) == 1

    assert len(list(state_dir.glob("projects.json.corrupt-*"))) == 1


def test_log_file_created(tmp_path: Path) -> None:
    assert main([*_base_args(tmp_path), "list"]) == 0
    assert (tmp_path / "logs" / "app.log").exists()
