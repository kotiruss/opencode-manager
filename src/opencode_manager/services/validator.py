from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname

MAX_PROJECT_NAME_LENGTH = 100

_QUOTE_CHARS = "\"'`"
_QUOTE_OR_SPACE = set(" \t\r\n\"'`")
_ENV_BRACED_RE = re.compile(r"\$\{(?:env:)?([A-Za-z_][A-Za-z0-9_]*)\}", re.IGNORECASE)
_ENV_RE = re.compile(r"\$(?:env:)?([A-Za-z_][A-Za-z0-9_]*)", re.IGNORECASE)
_PERCENT_ENV_RE = re.compile(r"%([^%]+)%")
_WSL_PATH_RE = re.compile(r"^/mnt/([a-zA-Z])(?:/(.*))?$")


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


def _strip_wrapping_quotes(value: str) -> str:
    raw = value.strip()
    if not raw:
        return raw
    for quote in ('"', "'"):
        escaped = "\\" + quote
        if raw.startswith(escaped) and raw.endswith(escaped) and len(raw) >= 4:
            raw = raw[2:-2].strip()
            break
    while raw and raw[0] in _QUOTE_CHARS:
        quote = raw[0]
        closing = raw.find(quote, 1)
        if closing == -1:
            raw = raw[1:].lstrip()
            continue
        rest = raw[closing + 1 :].strip()
        if (
            rest == ""
            or rest in ("\\", "/")
            or all(char in _QUOTE_OR_SPACE for char in rest)
        ):
            raw = (raw[1:closing] + rest).strip()
            continue
        break
    raw = raw.strip('"').strip()
    for quote in ("'", "`"):
        if len(raw) >= 2 and raw[0] == quote and raw[-1] == quote:
            raw = raw[1:-1].strip()
    return raw


def _expand_environment(raw: str) -> str:
    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        return os.environ.get(name, match.group(0))

    raw = _PERCENT_ENV_RE.sub(replace, raw)
    raw = _ENV_BRACED_RE.sub(replace, raw)
    raw = _ENV_RE.sub(replace, raw)
    try:
        return os.path.expandvars(os.path.expanduser(raw))
    except (OSError, RuntimeError) as exc:
        raise ValidationError(f"Некорректный путь: {exc}") from exc


def _file_uri_to_path(raw: str) -> str:
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "file":
        return raw
    path = url2pathname(parsed.path)
    if parsed.netloc and parsed.netloc.lower() != "localhost":
        if re.fullmatch(r"[A-Za-z]:", parsed.netloc):
            return parsed.netloc + path
        return "\\\\" + parsed.netloc + path
    return path


def _wsl_to_windows(raw: str) -> str | None:
    if os.name != "nt":
        return None
    match = _WSL_PATH_RE.match(raw)
    if match is None:
        return None
    drive = match.group(1).upper()
    rest = match.group(2) or ""
    return f"{drive}:\\" + rest.replace("/", "\\")


def _normalize_path_text(raw: str) -> str:
    if os.name != "nt":
        return raw
    try:
        return os.path.normpath(raw)
    except (OSError, ValueError) as exc:
        raise ValidationError(f"Некорректный путь: {exc}") from exc


def normalize_project_path(value: str | Path) -> Path:
    raw = _strip_wrapping_quotes(str(value))
    if not raw:
        raise ValidationError("Путь не может быть пустым")
    if any(ord(char) < 32 for char in raw):
        raise ValidationError("Путь не должен содержать управляющие символы")
    try:
        if raw.lower().startswith("file:"):
            raw = _file_uri_to_path(raw)
        raw = _expand_environment(raw)
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValidationError(f"Некорректный путь: {exc}") from exc
    if not raw:
        raise ValidationError("Путь не может быть пустым")
    wsl_path = _wsl_to_windows(raw)
    if wsl_path is not None:
        raw = wsl_path
    raw = _normalize_path_text(raw)
    try:
        path = Path(raw)
    except (OSError, ValueError) as exc:
        raise ValidationError(f"Некорректный путь: {exc}") from exc
    if not path.is_absolute():
        try:
            path = Path(os.path.abspath(raw))
        except (OSError, ValueError) as exc:
            raise ValidationError(f"Некорректный путь: {exc}") from exc
    try:
        return Path(os.path.abspath(path))
    except (OSError, RuntimeError, ValueError) as exc:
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
