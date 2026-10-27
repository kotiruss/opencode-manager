from __future__ import annotations

import os
from pathlib import Path

import pytest

from opencode_manager.services.validator import (
    ValidationError,
    normalize_project_path,
    validate_project_name,
    validate_project_path,
)


def test_validate_project_name_trims() -> None:
    assert validate_project_name("  Demo  ") == "Demo"


@pytest.mark.parametrize("value", ["", "   "])
def test_validate_project_name_rejects_empty(value: str) -> None:
    with pytest.raises(ValidationError):
        validate_project_name(value)


def test_validate_project_name_rejects_long_name() -> None:
    with pytest.raises(ValidationError):
        validate_project_name("a" * 101)


def test_validate_project_name_rejects_control_characters() -> None:
    with pytest.raises(ValidationError):
        validate_project_name("a\nb")


def test_normalize_project_path_strips_quotes(tmp_path: Path) -> None:
    assert normalize_project_path(f'"{tmp_path}"') == tmp_path.resolve()


def test_normalize_project_path_strips_extra_quotes_and_spaces(
    tmp_path: Path,
) -> None:
    assert normalize_project_path(f'  "{tmp_path}" "  ') == tmp_path.resolve()


def test_normalize_project_path_strips_backticks(tmp_path: Path) -> None:
    assert normalize_project_path(f"`{tmp_path}`") == tmp_path.resolve()


def test_normalize_project_path_strips_escaped_outer_quotes(tmp_path: Path) -> None:
    assert normalize_project_path(f'\\"{tmp_path}\\"') == tmp_path.resolve()


def test_normalize_project_path_accepts_forward_slashes(tmp_path: Path) -> None:
    assert (
        normalize_project_path(str(tmp_path).replace("\\", "/")) == tmp_path.resolve()
    )


def test_normalize_project_path_accepts_file_uri(tmp_path: Path) -> None:
    folder = tmp_path / "with space"
    folder.mkdir()
    assert normalize_project_path(folder.as_uri()) == folder.resolve()


def test_normalize_project_path_accepts_file_uri_with_localhost(
    tmp_path: Path,
) -> None:
    uri = tmp_path.as_uri().replace("file:///", "file://localhost/", 1)
    assert normalize_project_path(uri) == tmp_path.resolve()


@pytest.mark.parametrize(
    "template",
    [
        "$OPM_TEST_DIR",
        "${OPM_TEST_DIR}",
        "$env:OPM_TEST_DIR",
        "${env:OPM_TEST_DIR}",
        "%OPM_TEST_DIR%",
    ],
)
def test_normalize_project_path_expands_environment_variables(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    template: str,
) -> None:
    monkeypatch.setenv("OPM_TEST_DIR", str(tmp_path))
    assert normalize_project_path(template) == tmp_path.resolve()


@pytest.mark.parametrize("value", ['""', "''", "` `", '" "'])
def test_normalize_project_path_rejects_only_quotes(value: str) -> None:
    with pytest.raises(ValidationError):
        normalize_project_path(value)


def test_normalize_project_path_rejects_control_characters(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        normalize_project_path(f"{tmp_path}\nchild")


@pytest.mark.skipif(os.name != "nt", reason="Windows path separators")
def test_normalize_project_path_accepts_double_backslashes(tmp_path: Path) -> None:
    raw = str(tmp_path).replace("\\", "\\\\")
    assert normalize_project_path(raw) == tmp_path.resolve()
    assert normalize_project_path(f'"{raw}"') == tmp_path.resolve()


@pytest.mark.skipif(os.name != "nt", reason="Windows path separators")
def test_normalize_project_path_accepts_quoted_trailing_separator(
    tmp_path: Path,
) -> None:
    assert normalize_project_path(f'"{tmp_path}\\" "') == tmp_path.resolve()


@pytest.mark.skipif(os.name != "nt", reason="Windows drive letters")
def test_normalize_project_path_accepts_wsl_path(tmp_path: Path) -> None:
    drive = tmp_path.drive
    if not drive:
        pytest.skip("tmp_path has no drive")
    relative = str(tmp_path)[len(drive) :].replace("\\", "/")
    raw = f"/mnt/{drive[0].lower()}{relative}"
    assert normalize_project_path(raw) == tmp_path.resolve()


@pytest.mark.skipif(os.name != "nt", reason="Windows file URI")
def test_normalize_project_path_accepts_file_uri_with_drive_netloc(
    tmp_path: Path,
) -> None:
    uri = tmp_path.as_uri().replace("file:///", "file://", 1)
    assert normalize_project_path(uri) == tmp_path.resolve()


def test_validate_project_path_accepts_directory(tmp_path: Path) -> None:
    assert validate_project_path(tmp_path) == tmp_path.resolve()


def test_validate_project_path_resolves_relative(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub = tmp_path / "sub"
    sub.mkdir()
    monkeypatch.chdir(tmp_path)
    assert validate_project_path("sub") == sub.resolve()


def test_validate_project_path_rejects_file(tmp_path: Path) -> None:
    file_path = tmp_path / "file.txt"
    file_path.write_text("x", encoding="utf-8")
    with pytest.raises(ValidationError):
        validate_project_path(file_path)


def test_validate_project_path_rejects_missing(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        validate_project_path(tmp_path / "missing")


def test_validate_project_path_rejects_empty() -> None:
    with pytest.raises(ValidationError):
        validate_project_path("   ")
