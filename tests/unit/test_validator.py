from __future__ import annotations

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
