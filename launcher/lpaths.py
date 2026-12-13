"""Directory layout of an installed launcher and the self-update isolation guards.

One project that uses the launcher looks like this on disk:

    <project>/                 <- git working tree of the project (updated code)
        launcher/              <- THIS code, never touched by updates
        config/launcher.json   <- settings, never touched by updates
        versions/              <- extracted versions + archives + state
        current/ACTIVE         <- pointer to the active version id
        logs/launcher.log      <- operation log

Everything below is written with one rule: a path is writable only when it lives in
versions/ or logs/. The launcher code and its config are unreachable for the update
machinery, so a bad release can never replace the running launcher with a broken one.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Top level names inside a version archive that the updater must never write: they are
# the launcher itself or runtime state of the checkout. Such members are skipped, not
# unpacked - the launcher keeps running its own code whatever a release contains.
PROTECTED_TOP = ('launcher', 'versions', 'current', 'logs', '.git')

# Exact paths that belong to the launcher rather than to the project. Only these are
# skipped: a project may legitimately ship its own `config/` with code inside it
# (ybed10 does), so the whole directory is not protected - only the launcher settings.
PROTECTED_FILES = ('config/launcher.json',)


class IsolationError(RuntimeError):
    """Raised when an operation would write outside the allowed directories."""


def _inside(child: Path, parent: Path) -> bool:
    """True when `child` is `parent` or lives below it (case-insensitive on Windows)."""
    try:
        child_s = os.path.normcase(str(child))
        parent_s = os.path.normcase(str(parent))
        return os.path.commonpath([child_s, parent_s]) == parent_s
    except ValueError:  # different drives
        return False


ROOT_ENV = 'LAUNCHER_PROJECT_ROOT'


class Layout:
    """Filesystem layout of one configured project.

    Nothing here is absolute or tied to a machine: the project root is discovered every
    time, so the same launcher copy works on the VM, on the host, on another drive and in
    a folder with spaces or Cyrillic in its name. Discovery order:

    1. an explicit project root (`--root`, `Layout(root)`);
    2. the `LAUNCHER_PROJECT_ROOT` environment variable;
    3. the parent of this `launcher/` directory (the normal per-project install).

    A shared single copy of the launcher therefore drives any project by path, while an
    installed copy needs no configuration at all to find itself.
    """

    def __init__(self, launcher_dir: Path | str | None = None,
                 root: Path | str | None = None) -> None:
        self.launcher_dir = Path(launcher_dir).resolve() if launcher_dir else Path(__file__).resolve().parent
        explicit = root if root is not None else os.environ.get(ROOT_ENV) or None
        self.root = Path(explicit).resolve() if explicit else self.launcher_dir.parent
        if not self.root.is_dir():
            raise IsolationError(f'каталог проекта не найден: {self.root}')

        self.config_dir = self.root / 'config'
        self.config_file = self.config_dir / 'launcher.json'

        self.versions_dir = self.root / 'versions'
        self.downloads_dir = self.versions_dir / 'downloads'
        self.archives_dir = self.versions_dir / 'archives'
        self.state_file = self.versions_dir / 'state.json'

        self.current_dir = self.root / 'current'
        self.active_file = self.current_dir / 'ACTIVE'

        self.logs_dir = self.root / 'logs'
        self.log_file = self.logs_dir / 'launcher.log'

        self.staging_prefix = '.staging-'

    # ------------------------------------------------------------------ creation
    def ensure(self) -> None:
        for directory in (self.versions_dir, self.downloads_dir, self.archives_dir,
                          self.current_dir, self.logs_dir):
            directory.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ names
    def version_dir(self, version_id: str) -> Path:
        return self.versions_dir / version_id

    def archive(self, version_id: str) -> Path:
        return self.archives_dir / f'{version_id}.zip'

    def download(self, version_id: str) -> Path:
        return self.downloads_dir / f'{version_id}.zip'

    # ------------------------------------------------------------------ guards
    def assert_mutable(self, path: Path | str) -> Path:
        """Resolve `path` and fail when it is not a legal write target.

        Legal targets are versions/ and logs/ only. The launcher directory, the config
        directory and `current/` (with the single exception of the ACTIVE pointer, which
        is written through `write_active`) are refused - that is the self-update
        isolation: the launcher can never overwrite itself.
        """
        candidate = Path(path)
        if not candidate.is_absolute():
            candidate = self.root / candidate
        try:
            resolved = candidate.resolve()
        except OSError:  # pragma: no cover - resolve is lenient, kept for exotic FS
            resolved = candidate.absolute()

        for protected in (self.launcher_dir, self.config_dir):
            if resolved == protected or _inside(resolved, protected):
                raise IsolationError(f'отказано: путь внутри кода/конфига лаунчера: {resolved}')
        if resolved == self.current_dir or _inside(resolved, self.current_dir):
            if os.path.normcase(str(resolved)) != os.path.normcase(str(self.active_file.resolve())):
                raise IsolationError(f'отказано: каталог current/ защищён (кроме ACTIVE): {resolved}')

        allowed = (self.versions_dir, self.logs_dir, self.active_file.resolve())
        if not any(resolved == item or _inside(resolved, item) for item in allowed):
            raise IsolationError(f'отказано: путь вне versions/ и logs/: {resolved}')
        return resolved

    # ------------------------------------------------------------------ ACTIVE
    def read_active(self) -> str | None:
        try:
            text = self.active_file.read_text(encoding='utf-8').strip()
        except FileNotFoundError:
            return None
        return text or None

    def write_active(self, version_id: str) -> None:
        """Atomically point `current/ACTIVE` to `version_id` (write temp + replace)."""
        target = self.assert_mutable(self.active_file)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix='.ACTIVE-', suffix='.tmp', dir=str(target.parent))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as handle:
                handle.write(version_id + '\n')
            os.replace(tmp_name, target)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
