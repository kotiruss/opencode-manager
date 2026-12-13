"""Operation log: every check, download, backup, switch, rollback and rotation lands in
`<project>/logs/launcher.log` with a timestamp, and the same line is echoed to the
console so the user sees what the launcher is doing.
"""

from __future__ import annotations

import datetime as _dt
import os
import sys
from pathlib import Path

LEVELS = {'debug': 10, 'info': 20, 'warn': 30, 'error': 40}
MAX_LOG_BYTES = 1_000_000


def _now() -> str:
    return _dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


class Log:
    def __init__(self, path: Path, console: bool = True, color: bool = True, level: str = 'info') -> None:
        self.path = Path(path)
        self.console = console
        self.color = color and sys.stdout.isatty()
        self.threshold = LEVELS.get(str(level).lower(), LEVELS['info'])
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._rotate_if_needed()

    # ------------------------------------------------------------------ internals
    def _rotate_if_needed(self) -> None:
        try:
            if self.path.exists() and self.path.stat().st_size > MAX_LOG_BYTES:
                previous = self.path.with_suffix(self.path.suffix + '.1')
                os.replace(self.path, previous)
        except OSError:  # a log problem must never break the launcher
            pass

    def _paint(self, level: str, text: str) -> str:
        if not self.color:
            return text
        codes = {'ok': '\033[32m', 'warn': '\033[33m', 'error': '\033[31m',
                 'step': '\033[36m', 'info': '\033[0m'}
        return f"{codes.get(level, '')}{text}\033[0m"

    def _emit(self, level: str, message: str) -> None:
        numeric = LEVELS.get(level, LEVELS['info'])
        if numeric < self.threshold:
            return
        line = f'{_now()} {level.upper():5} {message}'
        try:
            with self.path.open('a', encoding='utf-8', newline='\n') as handle:
                handle.write(line + '\n')
        except OSError:
            pass
        if not self.console:
            return
        if level == 'step':
            print(self._paint('step', message))
        else:
            print(self._paint(level, f'  {message}'))

    # ------------------------------------------------------------------ levels
    def debug(self, message: str) -> None:
        self._emit('debug', message)

    def info(self, message: str) -> None:
        self._emit('info', message)

    def ok(self, message: str) -> None:
        self._emit('ok', message)

    def warn(self, message: str) -> None:
        self._emit('warn', message)

    def error(self, message: str) -> None:
        self._emit('error', message)

    def step(self, message: str) -> None:
        self._emit('step', message)
