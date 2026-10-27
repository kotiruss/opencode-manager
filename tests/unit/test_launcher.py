from __future__ import annotations

import os
from pathlib import Path

import pytest

from opencode_manager.launcher import (
    LaunchError,
    OpencodeNotFoundError,
    build_command,
    launch_opencode,
    resolve_opencode_binary,
)


def test_build_command() -> None:
    assert build_command("opencode") == ["opencode"]
    assert build_command("opencode", ("-c", "--model", "x")) == [
        "opencode",
        "-c",
        "--model",
        "x",
    ]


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


@pytest.mark.skipif(os.name != "nt", reason="Runs a Windows .cmd stub")
def test_launch_runs_in_project_directory(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    cwd_file = tmp_path / "cwd.txt"
    args_file = tmp_path / "args.txt"
    fake = tmp_path / "opencode.cmd"
    fake.write_text(
        "@echo off\r\n"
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
