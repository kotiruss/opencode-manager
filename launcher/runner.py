"""Starting a project version.

The command comes from `run` in the config, the working directory is the version
directory - the code that runs is always exactly the version the launcher reports, and
the launcher itself is not part of that directory.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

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


def run(layout: Layout, config, version_id: str, log, extra_args: list[str] | None = None) -> int:
    directory = layout.version_dir(version_id)
    if not directory.is_dir():
        raise RunError(f'нет каталога версии: {directory}')
    command = command_for(config, version_id) + list(extra_args or [])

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


def which_python() -> str:
    return sys.executable or 'python'
