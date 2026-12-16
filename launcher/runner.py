"""Starting a project version.

The command comes from `run` in the config, the working directory is the version
directory - the code that runs is always exactly the version the launcher reports, and
the launcher itself is not part of that directory.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import gitrepo
from lpaths import Layout


class RunError(RuntimeError):
    """The version cannot be started with the configured command."""


def command_for(config, version_id: str) -> list[str]:
    command = config.run_command
    if not command:
        raise RunError(
            'в настройках не задан "run" - укажите команду запуска, например "python main.py" '
            f'в {config.path}'
        )
    return command


def python_executable(layout: Layout, version_id: str | None = None) -> str:
    """Interpreter for a `python` token in `run`: project venv, current one, then PATH.

    On any Windows `python` may be missing from PATH while only the `py` launcher exists,
    and a project may carry its own virtual environment. Never rely on a literal name.
    """
    bases: list[Path] = []
    if version_id:
        bases.append(layout.version_dir(version_id))
    bases.append(layout.root)
    for base in bases:
        for name in ('.venv', 'venv'):
            exe = base / name / ('Scripts' if os.name == 'nt' else 'bin') / (
                'python.exe' if os.name == 'nt' else 'python'
            )
            if exe.is_file():
                return str(exe)
    if sys.executable:
        return str(sys.executable)
    for name in ('python', 'python3', 'py'):
        found = shutil.which(name)
        if found:
            return found
    return 'python'


def resolve_command(command: list[str], layout: Layout, version_id: str) -> list[str]:
    """Replace a bare `python`/`python3` token with a real interpreter path."""
    if not command:
        return command
    resolved = list(command)
    if resolved[0].strip().lower() in ('python', 'python3'):
        resolved[0] = python_executable(layout, version_id)
    return resolved


def run(layout: Layout, config, version_id: str, log, extra_args: list[str] | None = None) -> int:
    if gitrepo.is_repo(layout.root):
        active = layout.read_active()
        if active and version_id != active:
            raise RunError(
                f'версия {version_id} не активна: сначала выполните restore {version_id}'
            )
        directory = layout.root
    else:
        directory = layout.version_dir(version_id)
        if not directory.is_dir():
            raise RunError(f'нет каталога версии: {directory}')
    command = resolve_command(command_for(config, version_id), layout, version_id) + list(extra_args or [])

    environment = dict(os.environ)
    environment['LAUNCHER_VERSION'] = version_id
    environment['LAUNCHER_PROJECT_ROOT'] = str(layout.root)

    log.info(f'запуск {version_id}: {" ".join(command)}  (cwd={directory})')
    try:
        completed = subprocess.run(command, cwd=str(directory), env=environment)
    except FileNotFoundError as exc:
        raise RunError(f'команда не найдена: {command[0]} ({exc})') from exc
    except KeyboardInterrupt:
        log.warn('запуск прерван пользователем')
        return 130
    log.info(f'процесс завершился с кодом {completed.returncode}')
    return completed.returncode


def version_exists(layout: Layout, version_id: str) -> bool:
    if not version_id:
        return False
    if gitrepo.is_repo(layout.root):
        try:
            if gitrepo.ref_exists(layout.root, version_id):
                return True
        except gitrepo.GitError:
            return False
        return layout.read_active() == version_id
    return layout.version_dir(version_id).is_dir()


def which_python() -> str:
    return sys.executable or 'python'
