from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = PACKAGE_DIR.parent.parent
DEFAULT_STATE_DIR = PROJECT_ROOT / "data" / "state"
DEFAULT_LOG_DIR = PROJECT_ROOT / "data" / "logs"
DEFAULT_PROJECTS_DIR = Path(r"D:\projects")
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
