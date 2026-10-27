from __future__ import annotations

import os
from pathlib import Path

MAX_PROJECT_NAME_LENGTH = 100


class ValidationError(Exception):
    pass


def validate_project_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise ValidationError("Имя проекта не может быть пустым")
    if len(cleaned) > MAX_PROJECT_NAME_LENGTH:
        raise ValidationError(
            f"Имя проекта слишком длинное (макс. {MAX_PROJECT_NAME_LENGTH} символов)"
        )
    if any(ord(char) < 32 for char in cleaned):
        raise ValidationError("Имя проекта не должно содержать управляющие символы")
    return cleaned


def normalize_project_path(value: str | Path) -> Path:
    raw = str(value).strip().strip('"').strip("'")
    if not raw:
        raise ValidationError("Путь не может быть пустым")
    expanded = os.path.expandvars(os.path.expanduser(raw))
    try:
        path = Path(expanded)
    except (OSError, ValueError) as exc:
        raise ValidationError(f"Некорректный путь: {exc}") from exc
    if not path.is_absolute():
        path = Path.cwd() / path
    try:
        return path.resolve()
    except OSError as exc:
        raise ValidationError(f"Некорректный путь: {exc}") from exc


def validate_project_path(value: str | Path) -> Path:
    path = normalize_project_path(value)
    if not path.exists():
        raise ValidationError(f"Путь не существует: {path}")
    if not path.is_dir():
        raise ValidationError(f"Это не директория: {path}")
    try:
        next(iter(path.iterdir()), None)
    except PermissionError as exc:
        raise ValidationError(f"Нет прав на чтение: {path}") from exc
    except OSError as exc:
        raise ValidationError(f"Ошибка доступа: {exc}") from exc
    return path
