from __future__ import annotations

import logging
import os
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

logger = logging.getLogger(__name__)

OPENCODE_COMMAND = "opencode"
WINDOWS_EXECUTABLE_SUFFIXES = (".exe", ".cmd", ".bat")
NPM_DIR_NAME = "npm"
WINDOWS_SHELL = "cmd.exe"
FALLBACK_SUFFIXES = (".cmd", ".bat")


class OpencodeNotFoundError(Exception):
    pass


class LaunchError(Exception):
    pass


def _expand(raw: str) -> Path:
    cleaned = raw.strip().strip('"').strip("'")
    return Path(os.path.expandvars(os.path.expanduser(cleaned)))


def _candidate_binary(path: Path) -> Path | None:
    if path.is_file():
        return path
    if path.is_dir():
        for suffix in WINDOWS_EXECUTABLE_SUFFIXES:
            candidate = path / f"{OPENCODE_COMMAND}{suffix}"
            if candidate.is_file():
                return candidate
        plain = path / OPENCODE_COMMAND
        if plain.is_file():
            return plain
    return None


def resolve_opencode_binary(
    explicit: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> str:
    environment = os.environ if env is None else env
    for raw in (explicit, environment.get("OPENCODE_BIN")):
        if not raw:
            continue
        path = _expand(raw)
        candidate = _candidate_binary(path)
        if candidate is None:
            raise OpencodeNotFoundError(f"opencode не найден по пути: {path}")
        return str(candidate)

    found = shutil.which(OPENCODE_COMMAND, path=environment.get("PATH") or None)
    if found:
        return found

    appdata = environment.get("APPDATA")
    if appdata:
        candidate = _candidate_binary(Path(appdata) / NPM_DIR_NAME)
        if candidate is not None:
            return str(candidate)

    raise OpencodeNotFoundError(
        "Команда opencode не найдена. Установите opencode и проверьте PATH "
        "или задайте OPENCODE_BIN / --opencode."
    )


def build_command(binary: str, extra_args: Sequence[str] = ()) -> list[str]:
    return [binary, *extra_args]


def _run(
    command: list[str],
    cwd: Path,
    env: Mapping[str, str],
) -> int:
    try:
        return subprocess.run(
            command,
            cwd=str(cwd),
            env=dict(env),
            check=False,
        ).returncode
    except FileNotFoundError as exc:
        raise LaunchError(f"Не удалось запустить opencode: {exc}") from exc
    except OSError as exc:
        suffix = Path(command[0]).suffix.lower()
        if os.name == "nt" and suffix in FALLBACK_SUFFIXES:
            fallback = [WINDOWS_SHELL, "/d", "/c", *command]
            try:
                return subprocess.run(
                    fallback,
                    cwd=str(cwd),
                    env=dict(env),
                    check=False,
                ).returncode
            except OSError as fallback_exc:
                raise LaunchError(
                    f"Не удалось запустить opencode: {fallback_exc}"
                ) from fallback_exc
        raise LaunchError(f"Не удалось запустить opencode: {exc}") from exc


def launch_opencode(
    project_path: Path,
    *,
    project_name: str | None = None,
    binary: str | None = None,
    extra_args: Sequence[str] = (),
    env: Mapping[str, str] | None = None,
) -> int:
    if not project_path.is_dir():
        raise LaunchError(f"Папка проекта не найдена: {project_path}")
    environment = dict(os.environ if env is None else env)
    resolved = resolve_opencode_binary(binary, env=environment)
    command = build_command(resolved, extra_args)
    label = project_name or project_path.name
    print(f"Запуск opencode в проекте «{label}» ({project_path})", flush=True)
    logger.info("Запуск opencode: cwd=%s, extra_args=%d", project_path, len(extra_args))
    return _run(command, project_path, environment)
