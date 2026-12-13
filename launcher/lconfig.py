"""Launcher settings: one JSON file that an update never touches.

The file lives in `<project>/config/launcher.json`, outside every directory the updater
is allowed to write. Unknown keys are preserved on save, so a hand-edited config never
loses settings a newer launcher does not know about yet.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    'repo': '',                     # owner/name on GitHub
    'branch': 'main',               # branch used for the commit fallback
    'run': None,                    # command to start the project, e.g. "python main.py"
    'check_updates': True,          # master switch for the update check
    'auto_check_on_start': True,    # check right away when the launcher starts
    'pinned_version': None,         # version id that is always launched, no checks
    'max_versions_to_keep': 5,      # rotation limit for local versions
    'request_timeout': 30,          # seconds for GitHub requests
    'title': '',                    # display name, defaults to the folder name
}


class ConfigError(RuntimeError):
    """Raised when the config file is missing, unreadable or invalid."""


@dataclass
class Config:
    layout_root: Path
    path: Path
    values: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------ access
    def get(self, key: str) -> Any:
        if key in self.values:
            return self.values[key]
        return DEFAULTS.get(key)

    def __getattr__(self, item: str) -> Any:  # config.repo, config.max_versions_to_keep
        if item.startswith('__'):
            raise AttributeError(item)
        if item in DEFAULTS:
            return self.get(item)
        raise AttributeError(f'unknown config key: {item}')

    @property
    def repo(self) -> str:
        return str(self.get('repo') or '').strip()

    @property
    def title(self) -> str:
        return str(self.get('title') or self.layout_root.name)

    @property
    def pinned_version(self) -> str | None:
        value = self.get('pinned_version')
        if value in (None, '', 'null', 'none', 'None'):
            return None
        return str(value).strip()

    @property
    def max_versions_to_keep(self) -> int:
        try:
            value = int(self.get('max_versions_to_keep'))
        except (TypeError, ValueError):
            return int(DEFAULTS['max_versions_to_keep'])
        return max(1, value)

    @property
    def timeout(self) -> int:
        try:
            return max(5, int(self.get('request_timeout')))
        except (TypeError, ValueError):
            return int(DEFAULTS['request_timeout'])

    @property
    def run_command(self) -> list[str] | None:
        raw = self.get('run')
        if raw in (None, '', []):
            return None
        if isinstance(raw, str):
            return split_command(raw)
        if isinstance(raw, (list, tuple)):
            return [str(part) for part in raw]
        return None

    # ------------------------------------------------------------------ write
    def set(self, key: str, value: Any) -> None:
        if key not in DEFAULTS:
            raise ConfigError(f'неизвестная настройка: {key}')
        self.values[key] = value

    def save(self) -> None:
        merged = dict(DEFAULTS)
        merged.update({k: v for k, v in self.values.items() if v is not None or k == 'pinned_version'})
        write_json(self.path, merged)


def split_command(text: str) -> list[str]:
    """Split a command line into argv without breaking quoted paths."""
    parts: list[str] = []
    current = ''
    quote = ''
    for char in text:
        if quote:
            if char == quote:
                quote = ''
            else:
                current += char
        elif char in ('"', "'"):
            quote = char
        elif char.isspace():
            if current:
                parts.append(current)
                current = ''
        else:
            current += char
    if current:
        parts.append(current)
    return parts


def write_json(path: Path, payload: dict[str, Any]) -> None:
    """Atomic JSON write: temp file in the same directory, then os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix='.' + path.name + '.', suffix='.tmp', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write('\n')
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load(layout) -> Config:
    path: Path = layout.config_file
    if not path.exists():
        raise ConfigError(
            f'нет файла настроек: {path}\n'
            'Создайте его (см. INSTALL.md) или запустите installer из репозитория project-launcher.'
        )
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as exc:
        raise ConfigError(f'файл настроек не является валидным JSON: {path}: {exc}') from exc
    if not isinstance(payload, dict):
        raise ConfigError(f'файл настроек должен содержать JSON-объект: {path}')

    config = Config(layout_root=layout.root, path=path, values=payload)
    if not config.repo:
        raise ConfigError(f'в {path} не задан "repo" (owner/name репозитория на GitHub)')
    if config.repo.count('/') != 1:
        raise ConfigError(f'"repo" должен быть в виде owner/name, получено: {config.repo!r}')
    run_raw = config.get('run')
    if run_raw is not None and not isinstance(run_raw, (str, list, tuple)):
        raise ConfigError(f'"run" должен быть строкой, списком или null, получено: {type(run_raw).__name__}')
    return config
