from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = PACKAGE_DIR.parent.parent
DEFAULT_STATE_DIR = PROJECT_ROOT / "data" / "state"
DEFAULT_LOG_DIR = PROJECT_ROOT / "data" / "logs"


def _default_projects_dir() -> Path:
    """Корень проектов: существующий C:\\projects или D:\\projects.

    Один и тот же код работает в ВМ (C:\\projects) и на хосте (D:\\projects),
    поэтому путь не зашит: берётся тот диск, где проекты реально лежат. Если ни
    одного нет — папка выше проекта, то есть каталог, в котором он установлен.
    """

    for candidate in (Path(r"C:\projects"), Path(r"D:\projects")):
        try:
            if candidate.is_dir():
                return candidate
        except OSError:
            continue
    return PROJECT_ROOT.parent


DEFAULT_PROJECTS_DIR = _default_projects_dir()
PROJECTS_FILE_NAME = "projects.json"
STATE_DIR_ENV = "OPENCODE_MANAGER_STATE_DIR"
LOG_DIR_ENV = "OPENCODE_MANAGER_LOG_DIR"
PROJECTS_DIR_ENV = "OPENCODE_MANAGER_PROJECTS_DIR"


def _resolve_override(value: str | None, env_name: str) -> Path | None:
    raw = value or os.environ.get(env_name)
    if not raw:
        return None
    return Path(raw).expanduser().resolve()


def resolve_state_dir(override: str | None = None) -> Path:
    custom = _resolve_override(override, STATE_DIR_ENV)
    return custom or DEFAULT_STATE_DIR


def resolve_log_dir(override: str | None = None) -> Path:
    custom = _resolve_override(override, LOG_DIR_ENV)
    return custom or DEFAULT_LOG_DIR


def resolve_projects_dir(override: str | None = None) -> Path:
    """Папка, которую проводник открывает при добавлении нового проекта."""

    custom = _resolve_override(override, PROJECTS_DIR_ENV)
    return custom or DEFAULT_PROJECTS_DIR
