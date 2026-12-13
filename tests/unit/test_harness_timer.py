"""Tests for the optional PI Harness intermission (OPM-013)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from opencode_manager import harness_timer


def _write_config(script_dir: Path, payload: object) -> Path:
    script_dir.mkdir(parents=True, exist_ok=True)
    path = script_dir / harness_timer.CONFIG_NAME
    text = payload if isinstance(payload, str) else json.dumps(payload)
    path.write_text(text, encoding="utf-8")
    return path


def _write_script(script_dir: Path) -> Path:
    script_dir.mkdir(parents=True, exist_ok=True)
    script = script_dir / harness_timer.SCRIPT_NAME
    script.write_text("# stand-in for pi-harness-timer.py\n", encoding="utf-8")
    return script


def test_defaults_point_at_the_repository_scripts_folder() -> None:
    assert harness_timer.config_path().name == "pi-harness-timer.json"
    assert harness_timer.script_path().name == "pi-harness-timer.py"
    assert harness_timer.config_path().parent.name == "scripts"


def test_enabled_requires_explicit_true(tmp_path: Path) -> None:
    _write_config(tmp_path, {"enabled": True})
    assert harness_timer.is_enabled(harness_timer.config_path(tmp_path)) is True


@pytest.mark.parametrize(
    "payload",
    [
        {"enabled": False},
        {"enabled": "true"},
        {"enabled": 1},
        {"seconds": 30},
        {},
        [True],
        "true",
    ],
)
def test_anything_but_true_means_off(tmp_path: Path, payload: object) -> None:
    _write_config(tmp_path, payload)
    assert harness_timer.is_enabled(harness_timer.config_path(tmp_path)) is False


def test_missing_config_means_off(tmp_path: Path) -> None:
    assert harness_timer.is_enabled(harness_timer.config_path(tmp_path)) is False


def test_broken_config_means_off_and_does_not_raise(tmp_path: Path) -> None:
    _write_config(tmp_path, "{not json")
    assert harness_timer.is_enabled(harness_timer.config_path(tmp_path)) is False


def test_start_after_launch_does_nothing_when_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_script(tmp_path)
    _write_config(tmp_path, {"enabled": False})
    spawned: list[Path] = []
    monkeypatch.setattr(harness_timer, "_spawn", spawned.append)

    assert harness_timer.start_after_launch(delay=0, script_dir=tmp_path) is None
    assert spawned == []


def test_start_after_launch_does_nothing_without_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_script(tmp_path)
    spawned: list[Path] = []
    monkeypatch.setattr(harness_timer, "_spawn", spawned.append)

    assert harness_timer.start_after_launch(delay=0, script_dir=tmp_path) is None
    assert spawned == []


def test_start_after_launch_reports_missing_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_config(tmp_path, {"enabled": True})
    spawned: list[Path] = []
    monkeypatch.setattr(harness_timer, "_spawn", spawned.append)

    assert harness_timer.start_after_launch(delay=0, script_dir=tmp_path) is None
    assert spawned == []


def test_start_after_launch_spawns_the_script_a_second_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = _write_script(tmp_path)
    _write_config(tmp_path, {"enabled": True})
    spawned: list[Path] = []
    monkeypatch.setattr(harness_timer, "_spawn", spawned.append)

    timer = harness_timer.start_after_launch(delay=0, script_dir=tmp_path)

    assert timer is not None
    assert timer.daemon is True
    timer.join(5)
    assert spawned == [script]


def test_start_after_launch_swallows_a_broken_delay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_script(tmp_path)
    _write_config(tmp_path, {"enabled": True})
    spawned: list[Path] = []
    monkeypatch.setattr(harness_timer, "_spawn", spawned.append)

    timer = harness_timer.start_after_launch(delay=-5, script_dir=tmp_path)

    assert timer is not None
    timer.join(5)
    assert len(spawned) == 1


def test_child_environment_drops_credentials() -> None:
    environment = {
        "PATH": r"C:\Windows",
        "TEMP": r"C:\Temp",
        "OPENROUTER_API_KEY": "hidden",
        "DOTENV_PRIVATE_KEY_DEV": "hidden",
        "OPM_AUDITOR_TOKEN": "hidden",
        "OPM_GEMINI_KEYS": "hidden",
        "GH_TOKEN": "hidden",
        "MY_PASSWORD": "hidden",
        "SOME_SECRET": "hidden",
        "OPENCODE_CLI_CONFIG_CONTENT": "{}",
    }

    assert harness_timer.child_environment(environment) == {
        "PATH": r"C:\Windows",
        "TEMP": r"C:\Temp",
    }


def test_spawn_runs_the_script_with_the_same_interpreter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = _write_script(tmp_path)
    calls: list[tuple[list[str], dict[str, object]]] = []

    class _FakePopen:
        def __init__(self, command: list[str], **kwargs: object) -> None:
            calls.append((command, kwargs))

    monkeypatch.setattr(harness_timer.subprocess, "Popen", _FakePopen)

    harness_timer._spawn(script)

    assert len(calls) == 1
    command, kwargs = calls[0]
    assert command == [harness_timer.sys.executable, str(script)]
    assert kwargs["cwd"] == str(script.parent)
    assert kwargs["stdin"] is harness_timer.subprocess.DEVNULL
    assert kwargs["stdout"] is harness_timer.subprocess.DEVNULL
    assert kwargs["stderr"] is harness_timer.subprocess.DEVNULL
    assert kwargs["close_fds"] is True
    assert "OPENROUTER_API_KEY" not in kwargs["env"]  # type: ignore[operator]


def test_spawn_failure_is_logged_not_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = _write_script(tmp_path)

    def failing_popen(*args: object, **kwargs: object) -> None:
        raise OSError("cannot start")

    monkeypatch.setattr(harness_timer.subprocess, "Popen", failing_popen)

    harness_timer._spawn(script)
