from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from opencode_manager import launcher
from opencode_manager.launcher import (
    LaunchError,
    OpencodeNotFoundError,
    build_command,
    launch_opencode,
    resolve_opencode_binary,
)


@pytest.fixture(autouse=True)
def _no_global_plugin_removal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never touch the real OpenCode config directory from launcher tests."""

    monkeypatch.setattr(
        launcher, "remove_global_plugin", lambda environment=None: False
    )


def test_build_command() -> None:
    assert build_command("opencode") == ["opencode"]
    assert build_command("opencode", ("-c", "--model", "x")) == [
        "opencode",
        "-c",
        "--model",
        "x",
    ]


def test_safe_cli_config_removes_ctrl_c_and_adds_mandatory_shell_policies() -> None:
    config = json.loads(launcher.safe_cli_config_content(None))
    assert config["keybinds"]["app.exit"] == launcher.SAFE_APP_EXIT
    assert "ctrl+c" not in config["keybinds"]["app.exit"]
    assert config["policies"] == list(launcher.OPM_REQUIRED_POLICIES)
    assert config["policies"][0] == {
        "action": "experimental.tool.auto",
        "resource": "shell:*",
        "effect": "deny",
    }
    assert config["policies"][1] == {
        "action": "experimental.permission.save",
        "resource": "*",
        "effect": "deny",
    }


def test_safe_cli_config_without_auditor_keeps_exit_binding_only() -> None:
    user_policy = {
        "action": "tool.use",
        "resource": "shell:git status*",
        "effect": "allow",
    }
    existing = json.dumps({"theme": "dark", "policies": [user_policy]})

    config = json.loads(
        launcher.safe_cli_config_content(existing, enable_auditor=False)
    )

    assert config["theme"] == "dark"
    assert config["keybinds"]["app.exit"] == launcher.SAFE_APP_EXIT
    assert config["policies"] == [user_policy]


def test_safe_cli_config_keeps_user_settings_and_appends_shell_policies() -> None:
    user_policy = {
        "action": "tool.use",
        "resource": "shell:git status*",
        "effect": "allow",
    }
    existing = json.dumps(
        {
            "theme": "dark",
            "keybinds": {"app.exit": "ctrl+c", "editor.open": "e"},
            "policies": [user_policy],
        }
    )

    config = json.loads(launcher.safe_cli_config_content(existing))

    assert config["theme"] == "dark"
    assert config["keybinds"]["editor.open"] == "e"
    assert config["keybinds"]["app.exit"] == launcher.SAFE_APP_EXIT
    assert config["policies"][0] == user_policy
    assert config["policies"][-2:] == list(launcher.OPM_REQUIRED_POLICIES)


def test_safe_cli_config_drops_legacy_exit_binding() -> None:
    existing = json.dumps({"keybinds": {"app_exit": "ctrl+c"}})

    config = json.loads(launcher.safe_cli_config_content(existing))

    assert "app_exit" not in config["keybinds"]
    assert config["keybinds"]["app.exit"] == launcher.SAFE_APP_EXIT


def test_safe_cli_config_survives_broken_json() -> None:
    config = json.loads(launcher.safe_cli_config_content("{not json"))

    assert config["keybinds"]["app.exit"] == launcher.SAFE_APP_EXIT



def test_read_opencode_version_parses_release_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class Completed:
        returncode = 0
        stdout = "opencode 2.4.5\n"
        stderr = ""

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return Completed()

    monkeypatch.setattr(launcher.subprocess, "run", fake_run)
    version = launcher.read_opencode_version(
        "opencode.exe", env={"PATH": "clean"}, cwd=tmp_path
    )

    assert version == (2, 4, 5)
    assert captured["command"] == ["opencode.exe", "--version"]
    assert captured["env"] == {"PATH": "clean"}
    assert captured["timeout"] == 10


def test_supported_opencode_version_boundary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        launcher,
        "read_opencode_version",
        lambda *args, **kwargs: (2, 4, 5),
    )
    assert launcher._require_supported_opencode_version(
        "opencode.exe", env={}, cwd=tmp_path
    ) == (2, 4, 5)

    monkeypatch.setattr(
        launcher,
        "read_opencode_version",
        lambda *args, **kwargs: (2, 4, 4),
    )
    with pytest.raises(LaunchError, match="2.4.5"):
        launcher._require_supported_opencode_version(
            "opencode.exe", env={}, cwd=tmp_path
        )


def test_version_check_fails_closed_when_output_has_no_version(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Completed:
        returncode = 0
        stdout = "OpenCode is ready"
        stderr = ""

    monkeypatch.setattr(launcher.subprocess, "run", lambda *a, **k: Completed())
    with pytest.raises(LaunchError, match="определить версию"):
        launcher.read_opencode_version(
            "opencode.exe", env={}, cwd=tmp_path
        )

def test_resolve_explicit_file(tmp_path: Path) -> None:
    binary = tmp_path / "opencode.exe"
    binary.write_text("", encoding="utf-8")
    assert resolve_opencode_binary(str(binary)) == str(binary)


def test_resolve_explicit_directory(tmp_path: Path) -> None:
    binary = tmp_path / "opencode.cmd"
    binary.write_text("@echo off\r\n", encoding="utf-8")
    assert resolve_opencode_binary(str(tmp_path)) == str(binary)


def test_resolve_env_bin(tmp_path: Path) -> None:
    binary = tmp_path / "opencode.exe"
    binary.write_text("", encoding="utf-8")
    env = {"OPENCODE_BIN": str(binary), "PATH": str(tmp_path / "empty")}
    assert resolve_opencode_binary(env=env) == str(binary)


def test_resolve_missing_explicit_raises(tmp_path: Path) -> None:
    with pytest.raises(OpencodeNotFoundError):
        resolve_opencode_binary(str(tmp_path / "missing"))


def test_resolve_missing_directory_binary_raises(tmp_path: Path) -> None:
    with pytest.raises(OpencodeNotFoundError):
        resolve_opencode_binary(str(tmp_path))


@pytest.mark.skipif(os.name != "nt", reason="Windows PATH/PATHEXT lookup")
def test_resolve_from_path(tmp_path: Path) -> None:
    binary = tmp_path / "opencode.cmd"
    binary.write_text("@echo off\r\n", encoding="utf-8")
    env = {"PATH": str(tmp_path), "APPDATA": str(tmp_path / "appdata")}
    resolved = resolve_opencode_binary(env=env)
    assert os.path.normcase(resolved) == os.path.normcase(str(binary))


def test_resolve_from_npm_fallback(tmp_path: Path) -> None:
    npm = tmp_path / "npm"
    npm.mkdir()
    binary = npm / "opencode.cmd"
    binary.write_text("@echo off\r\n", encoding="utf-8")
    env = {
        "PATH": str(tmp_path / "empty"),
        "APPDATA": str(tmp_path),
    }
    assert resolve_opencode_binary(env=env) == str(binary)


def test_resolve_npm_shim_to_real_exe(tmp_path: Path) -> None:
    npm = tmp_path / "npm"
    target = npm / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
    target.parent.mkdir(parents=True)
    target.write_text("", encoding="utf-8")
    shim = npm / "opencode.cmd"
    shim.write_text(
        '@ECHO off\r\n"%dp0%\\node_modules\\opencode-ai\\bin\\opencode.exe" %*\r\n',
        encoding="utf-8",
    )

    assert resolve_opencode_binary(str(shim)) == str(target)


def test_resolve_path_shim_to_real_exe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
    target.parent.mkdir(parents=True)
    target.write_text("", encoding="utf-8")
    shim = tmp_path / "opencode.cmd"
    shim.write_text(
        '@ECHO off\r\n"%dp0%\\node_modules\\opencode-ai\\bin\\opencode.exe" %*\r\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(launcher.shutil, "which", lambda *args, **kwargs: str(shim))

    assert resolve_opencode_binary(env={"PATH": str(tmp_path)}) == str(target)


class _FakeProcess:
    def __init__(
        self,
        events: list[str],
        code: int = 0,
        wait_error: BaseException | None = None,
    ) -> None:
        self.events = events
        self.code = code
        self.wait_error = wait_error

    def __enter__(self) -> _FakeProcess:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None

    def wait(self) -> int:
        self.events.append("wait")
        if self.wait_error is not None:
            raise self.wait_error
        return self.code

    def kill(self) -> None:
        self.events.append("kill")


def _prepare_launch(tmp_path: Path, suffix: str = ".exe") -> tuple[Path, Path]:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    binary = tmp_path / f"opencode{suffix}"
    binary.write_text("", encoding="utf-8")
    return (project_dir, binary)


def _stub_supported_version(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip the real ``--version`` probe for tests that fake the spawn only."""

    monkeypatch.setattr(
        launcher, "read_opencode_version", lambda *args, **kwargs: (2, 4, 5)
    )


def test_on_start_runs_after_spawn_before_wait(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    events: list[str] = []

    def fake_popen(command: list[str], **kwargs: object) -> _FakeProcess:
        events.append("spawn")
        return _FakeProcess(events, code=3)

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    _stub_supported_version(monkeypatch)

    code = launch_opencode(
        project_dir,
        binary=str(binary),
        on_start=lambda: events.append("start"),
        enable_auditor=False,
    )

    assert code == 3
    assert events == ["spawn", "start", "wait"]


def test_intermission_is_scheduled_after_a_successful_spawn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    events: list[str] = []

    def fake_popen(command: list[str], **kwargs: object) -> _FakeProcess:
        events.append("spawn")
        return _FakeProcess(events, code=0)

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(
        launcher, "start_after_launch", lambda: events.append("intermission")
    )
    _stub_supported_version(monkeypatch)

    launch_opencode(
        project_dir,
        binary=str(binary),
        on_start=lambda: events.append("start"),
        enable_auditor=False,
    )

    assert events == ["spawn", "intermission", "start", "wait"]


def test_intermission_not_scheduled_when_spawn_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    events: list[str] = []

    def failing_popen(command: list[str], **kwargs: object) -> _FakeProcess:
        raise OSError("cannot start")

    monkeypatch.setattr(launcher.subprocess, "Popen", failing_popen)
    monkeypatch.setattr(
        launcher, "start_after_launch", lambda: events.append("intermission")
    )

    with pytest.raises(LaunchError):
        launch_opencode(
            project_dir,
            binary=str(binary),
            enable_auditor=False,
        )

    assert events == []


def test_on_start_failure_does_not_cancel_launch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    events: list[str] = []
    monkeypatch.setattr(
        launcher.subprocess,
        "Popen",
        lambda command, **kwargs: _FakeProcess(events, code=5),
    )
    _stub_supported_version(monkeypatch)

    def broken_on_start() -> None:
        raise RuntimeError("stats are unavailable")

    code = launch_opencode(
        project_dir,
        binary=str(binary),
        on_start=broken_on_start,
        enable_auditor=False,
    )

    assert code == 5
    assert events == ["wait"]


def test_on_start_not_called_when_spawn_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    events: list[str] = []

    def failing_popen(command: list[str], **kwargs: object) -> _FakeProcess:
        raise OSError("cannot start")

    monkeypatch.setattr(launcher.subprocess, "Popen", failing_popen)

    with pytest.raises(LaunchError):
        launch_opencode(
            project_dir,
            binary=str(binary),
            on_start=lambda: events.append("start"),
            enable_auditor=False,
        )

    assert events == []


def test_unsafe_cmd_args_rejected_before_spawn_and_on_start(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path, suffix=".cmd")
    events: list[str] = []

    def fake_popen(command: list[str], **kwargs: object) -> _FakeProcess:
        events.append("spawn")
        return _FakeProcess(events)

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)

    with pytest.raises(LaunchError):
        launch_opencode(
            project_dir,
            binary=str(binary),
            extra_args=("a&b",),
            on_start=lambda: events.append("start"),
        )

    assert events == []


def test_keyboard_interrupt_kills_child(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    events: list[str] = []
    monkeypatch.setattr(
        launcher.subprocess,
        "Popen",
        lambda command, **kwargs: _FakeProcess(events, wait_error=KeyboardInterrupt()),
    )
    _stub_supported_version(monkeypatch)

    with pytest.raises(KeyboardInterrupt):
        launch_opencode(project_dir, binary=str(binary), enable_auditor=False)

    assert events == ["wait", "kill"]


def _fake_process_tree(events: list[str]) -> type:
    class FakeTree:
        def close(self) -> None:
            events.append("tree-close")

    class FakeProcessTree:
        @staticmethod
        def attach(process: object) -> FakeTree:
            return FakeTree()

    return FakeProcessTree


def test_process_tree_closed_after_wait(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    events: list[str] = []
    monkeypatch.setattr(launcher, "ProcessTree", _fake_process_tree(events))
    monkeypatch.setattr(
        launcher.subprocess,
        "Popen",
        lambda command, **kwargs: _FakeProcess(events, code=0),
    )
    _stub_supported_version(monkeypatch)

    assert (
        launch_opencode(project_dir, binary=str(binary), enable_auditor=False) == 0
    )
    assert events == ["wait", "tree-close"]


def test_auditor_is_disabled_by_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    events: list[str] = []
    removed: list[object] = []
    monkeypatch.setattr(
        launcher,
        "remove_global_plugin",
        lambda environment=None: removed.append(environment),
    )
    monkeypatch.setattr(launcher, "ProcessTree", _fake_process_tree(events))
    monkeypatch.setattr(
        launcher.subprocess,
        "Popen",
        lambda command, **kwargs: _FakeProcess(events, code=0),
    )
    monkeypatch.setattr(
        launcher,
        "AuditorRuntime",
        lambda environment: (_ for _ in ()).throw(
            AssertionError("auditor must stay disabled by default")
        ),
    )

    assert launch_opencode(project_dir, binary=str(binary)) == 0
    assert len(removed) == 1
    assert events == ["wait", "tree-close"]


def test_process_tree_closed_on_interrupt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    events: list[str] = []
    monkeypatch.setattr(launcher, "ProcessTree", _fake_process_tree(events))
    monkeypatch.setattr(
        launcher.subprocess,
        "Popen",
        lambda command, **kwargs: _FakeProcess(events, wait_error=KeyboardInterrupt()),
    )
    _stub_supported_version(monkeypatch)

    with pytest.raises(KeyboardInterrupt):
        launch_opencode(project_dir, binary=str(binary), enable_auditor=False)

    assert events == ["wait", "kill", "tree-close"]


def test_terminal_is_prepared_before_spawn_and_reset_after_tree_close(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    events: list[str] = []
    monkeypatch.setattr(
        launcher, "install_exit_cleanup", lambda: events.append("cleanup")
    )
    monkeypatch.setattr(
        launcher, "prepare_terminal", lambda: events.append("prepare")
    )
    monkeypatch.setattr(
        launcher, "reset_terminal", lambda: events.append("reset")
    )
    monkeypatch.setattr(launcher, "ProcessTree", _fake_process_tree(events))

    def fake_popen(command, **kwargs):
        events.append("spawn")
        return _FakeProcess(events, code=0)

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    _stub_supported_version(monkeypatch)

    assert (
        launch_opencode(project_dir, binary=str(binary), enable_auditor=False) == 0
    )
    assert events == [
        "cleanup",
        "prepare",
        "spawn",
        "wait",
        "tree-close",
        "reset",
    ]


def test_terminal_is_reset_when_spawn_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    events: list[str] = []
    monkeypatch.setattr(
        launcher, "install_exit_cleanup", lambda: events.append("cleanup")
    )
    monkeypatch.setattr(
        launcher, "prepare_terminal", lambda: events.append("prepare")
    )
    monkeypatch.setattr(
        launcher, "reset_terminal", lambda: events.append("reset")
    )

    def failing_popen(command, **kwargs):
        raise OSError("cannot start")

    monkeypatch.setattr(launcher.subprocess, "Popen", failing_popen)

    with pytest.raises(LaunchError):
        launch_opencode(project_dir, binary=str(binary), enable_auditor=False)

    assert events == ["cleanup", "prepare", "reset"]


def _capture_popen(
    monkeypatch: pytest.MonkeyPatch,
    captured: dict[str, object],
) -> None:
    def fake_popen(command: list[str], **kwargs: object) -> _FakeProcess:
        captured["command"] = command
        captured.update(kwargs)
        return _FakeProcess([], code=0)

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    _stub_supported_version(monkeypatch)


def test_launch_passes_safe_cli_config_to_opencode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    captured: dict[str, object] = {}
    _capture_popen(monkeypatch, captured)

    assert (
        launch_opencode(
            project_dir, binary=str(binary), env={}, enable_auditor=False
        )
        == 0
    )

    env = captured["env"]
    assert isinstance(env, dict)
    config = json.loads(env[launcher.OPENCODE_CLI_CONFIG_CONTENT_ENV])
    assert config["keybinds"]["app.exit"] == launcher.SAFE_APP_EXIT


def test_launch_merges_existing_cli_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    captured: dict[str, object] = {}
    _capture_popen(monkeypatch, captured)
    existing = json.dumps({"theme": "dark"})

    launch_opencode(
        project_dir,
        binary=str(binary),
        env={launcher.OPENCODE_CLI_CONFIG_CONTENT_ENV: existing},
        enable_auditor=False,
    )

    env = captured["env"]
    assert isinstance(env, dict)
    config = json.loads(env[launcher.OPENCODE_CLI_CONFIG_CONTENT_ENV])
    assert config["theme"] == "dark"
    assert config["keybinds"]["app.exit"] == launcher.SAFE_APP_EXIT


def test_popen_options_use_new_process_group_on_windows() -> None:
    assert launcher._popen_options("nt") == {
        "creationflags": launcher.WINDOWS_CREATE_NEW_PROCESS_GROUP
    }


def test_popen_options_are_empty_off_windows() -> None:
    assert launcher._popen_options("posix") == {}


def test_spawn_passes_popen_options(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    captured: dict[str, object] = {}
    _capture_popen(monkeypatch, captured)
    monkeypatch.setattr(launcher, "_popen_options", lambda: {"creationflags": 123})

    launch_opencode(
        project_dir, binary=str(binary), env={}, enable_auditor=False
    )

    assert captured["creationflags"] == 123


@pytest.mark.skipif(os.name != "nt", reason="Runs a Windows .cmd stub")
def test_launch_runs_in_project_directory(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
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
        "exit /b 7\r\n",
        encoding="utf-8",
    )

    code = launch_opencode(
        project_dir,
        project_name="Demo",
        binary=str(fake),
        extra_args=("-c", "value"),
        enable_auditor=False,
    )

    assert code == 7
    actual_cwd = Path(cwd_file.read_text(encoding="utf-8").strip())
    assert actual_cwd.resolve() == project_dir.resolve()
    assert "-c value" in args_file.read_text(encoding="utf-8")


def test_launch_rejects_missing_project(tmp_path: Path) -> None:
    with pytest.raises(LaunchError):
        launch_opencode(tmp_path / "missing", binary="opencode")


def test_launch_rejects_missing_binary(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    with pytest.raises(OpencodeNotFoundError):
        launch_opencode(project_dir, binary=str(tmp_path / "missing"))


@pytest.mark.skipif(os.name != "nt", reason="Runs a Windows .cmd stub")
def test_launch_rejects_unsafe_cmd_args(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    fake = tmp_path / "opencode.cmd"
    fake.write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8")

    with pytest.raises(LaunchError):
        launch_opencode(project_dir, binary=str(fake), extra_args=("a&b",))


def test_launch_does_not_forward_openrouter_or_auditor_capabilities(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, binary = _prepare_launch(tmp_path)
    captured: dict[str, object] = {}
    _capture_popen(monkeypatch, captured)
    environment = {
        "OPENROUTER_API_KEY": "must-not-reach-opencode",
        "DOTENV_PRIVATE_KEY": "must-not-reach-opencode",
        "DOTENV_PRIVATE_KEY_OPM": "must-not-reach-opencode",
        "openrouter_api_key": "must-not-reach-opencode",
        "OPM_AUDITOR_PORT": "12345",
        "OPM_AUDITOR_EVENT_TOKEN": "must-not-reach-opencode",
        "OPM_AUDITOR_GUI_TOKEN": "must-not-reach-opencode",
        "OPM_AUDITOR_MODEL_OVERRIDE": "must-not-reach-opencode",
        "OPM_GEMINI_MODELS_OVERRIDE": "must-not-reach-opencode",
        "OPM_GEMINI_PRIMARY_OVERRIDE": "must-not-reach-opencode",
    }

    launch_opencode(
        project_dir,
        binary=str(binary),
        env=environment,
        enable_auditor=False,
    )

    child_env = captured["env"]
    assert isinstance(child_env, dict)
    assert "OPENROUTER_API_KEY" not in child_env
    assert "DOTENV_PRIVATE_KEY" not in child_env
    assert "DOTENV_PRIVATE_KEY_OPM" not in child_env
    assert "openrouter_api_key" not in child_env
    assert not any(name.startswith("OPM_AUDITOR_") for name in child_env)
    assert not any(name.startswith("OPM_GEMINI_") for name in child_env)
