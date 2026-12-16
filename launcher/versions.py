"""Local version store: state file, backup, safe extraction, atomic switch, rotation.

Rules that make an update survivable:

* the new version is unpacked into `versions/.staging-*` and only after passing the
  checks (no writes outside the version directory, at least one real file, project
  files present) it is renamed into `versions/<id>` - a rename on one volume is atomic;
* before switching, the currently active version is packed into `versions/archives/`
  as a zip, so the previous state is recoverable even if its directory is removed later;
* the switch is one atomic replace of `current/ACTIVE`;
* rotation never removes the active version and never removes a version pinned by the
  user - `max_versions_to_keep` counts only unprotected versions.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

import gitrepo
from lpaths import Layout, PROTECTED_FILES, PROTECTED_TOP, IsolationError

STATE_VERSION = 1


# ---------------------------------------------------------------------- state
def now() -> str:
    return _dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def load_state(layout: Layout) -> dict:
    if not layout.state_file.exists():
        return {'state_version': STATE_VERSION, 'active': None, 'installed': {}}
    try:
        payload = json.loads(layout.state_file.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return {'state_version': STATE_VERSION, 'active': None, 'installed': {}}
    if not isinstance(payload, dict):
        return {'state_version': STATE_VERSION, 'active': None, 'installed': {}}
    payload.setdefault('active', None)
    payload.setdefault('installed', {})
    if not isinstance(payload['installed'], dict):
        payload['installed'] = {}
    return payload


def save_state(layout: Layout, state: dict) -> None:
    target = layout.assert_mutable(layout.state_file)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix='.state-', suffix='.json', dir=str(target.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write('\n')
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def installed(layout: Layout, state: dict | None = None) -> list[dict]:
    """Installed versions, newest first, as dicts with `id` and metadata."""
    state = state if state is not None else load_state(layout)
    if gitrepo.is_repo(layout.root):
        rows: list[dict] = []
        for version_id, raw in (state.get('installed') or {}).items():
            meta = dict(raw or {})
            meta['id'] = version_id
            meta.setdefault('installed_at', '')
            meta['files'] = 0
            meta['size'] = 0
            rows.append(meta)
        active = layout.read_active()
        if active and active not in (state.get('installed') or {}):
            rows.append({
                'id': active,
                'installed_at': '',
                'files': 0,
                'size': 0,
                'kind': 'git',
            })
        rows.sort(key=lambda item: str(item.get('installed_at') or ''), reverse=True)
        return rows
    rows = []
    for version_id in sorted(os.listdir(layout.versions_dir)) if layout.versions_dir.exists() else []:
        if version_id.startswith('.') or version_id in ('downloads', 'archives', 'state.json'):
            continue
        directory = layout.version_dir(version_id)
        if not directory.is_dir():
            continue
        meta = dict(state['installed'].get(version_id) or {})
        meta['id'] = version_id
        meta.setdefault('installed_at', _dt.datetime.fromtimestamp(
            directory.stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S'))
        meta['files'] = _count_files(directory)
        meta['size'] = _dir_size(directory)
        rows.append(meta)
    rows.sort(key=lambda item: str(item.get('installed_at') or ''), reverse=True)
    return rows


def _count_files(directory: Path) -> int:
    total = 0
    for _root, _dirs, files in os.walk(directory):
        total += len(files)
    return total


def _dir_size(directory: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(directory):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def version_exists(layout: Layout, version_id: str) -> bool:
    identifier = str(version_id or '').strip()
    if not identifier:
        return False
    if gitrepo.is_repo(layout.root):
        state = load_state(layout)
        if identifier in (state.get('installed') or {}):
            return True
        try:
            return gitrepo.ref_exists(layout.root, identifier)
        except gitrepo.GitError:
            return False
    return layout.version_dir(identifier).is_dir()


def trim_state(layout: Layout, state: dict, keep: int, protected: set[str] | None = None) -> list[str]:
    """Keep metadata for the newest versions without any unpacked copies."""
    installed_map = state.get('installed')
    if not isinstance(installed_map, dict):
        return []
    protected_ids = {item for item in (protected or set()) if item}
    active = layout.read_active()
    if active:
        protected_ids.add(active)
    rows = sorted(
        installed_map.items(),
        key=lambda item: str((item[1] or {}).get('installed_at') or ''),
        reverse=True,
    )
    unprotected = [version_id for version_id, _meta in rows if version_id not in protected_ids]
    removed: list[str] = []
    for version_id in unprotected[max(0, int(keep)):]:
        installed_map.pop(version_id, None)
        removed.append(version_id)
    if removed:
        save_state(layout, state)
    return removed


def cleanup_legacy(layout: Layout, log) -> None:
    """Remove unpacked version copies and zip backups from the old update flow."""
    versions_dir = layout.versions_dir
    if not versions_dir.is_dir():
        return
    try:
        cwd = Path.cwd().resolve()
    except OSError:
        cwd = None
    removed = 0
    freed = 0
    for child in list(versions_dir.iterdir()):
        if child.name == 'state.json':
            continue
        try:
            resolved = child.resolve()
        except OSError:
            resolved = child
        if cwd is not None and (cwd == resolved or resolved in cwd.parents):
            log.warn(f'пропущен каталог запущенной версии: {child.name}')
            continue
        try:
            size = _dir_size(child) if child.is_dir() else child.stat().st_size
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
            removed += 1
            freed += size
        except OSError as exc:
            log.warn(f'не удалось удалить старые файлы версий {child.name}: {exc}')
    if removed:
        log.ok(
            f'очищены старые копии версий: {removed} объект(ов), '
            f'освобождено {freed // 1024} КБ'
        )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------------- backup
def backup(layout: Layout, version_id: str, log) -> Path | None:
    """Zip a version directory into versions/archives/<id>.zip (legacy flow)."""
    if gitrepo.is_repo(layout.root):
        log.info(f'бэкап {version_id} не нужен: история версий хранится в git')
        return None
    source = layout.version_dir(version_id)
    if not source.is_dir():
        log.warn(f'бэкап невозможен: нет каталога версии {version_id}')
        return None
    target = layout.assert_mutable(layout.archive(version_id))
    if target.exists():
        log.info(f'бэкап уже есть: {target.name}')
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix='.' + target.stem + '.', suffix='.zip', dir=str(target.parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp_name, 'w', compression=zipfile.ZIP_DEFLATED,
                             compresslevel=6, allowZip64=True) as archive:
            for root, _dirs, files in os.walk(source):
                for name in files:
                    full = Path(root) / name
                    try:
                        relative = full.relative_to(source).as_posix()
                    except ValueError:  # pragma: no cover
                        continue
                    archive.write(full, relative)
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    log.ok(f'бэкап {version_id}: {target.name} ({target.stat().st_size // 1024} КБ)')
    return target


# ---------------------------------------------------------------------- extract
class ExtractError(RuntimeError):
    """The archive is unusable; nothing was installed."""


def _check_member(name: str) -> str:
    normalized = name.replace('\\', '/').strip()
    if not normalized or normalized in ('.', './'):
        raise ExtractError('пустое имя файла в архиве')
    if normalized.startswith('/') or (len(normalized) > 1 and normalized[1] == ':'):
        raise ExtractError(f'абсолютный путь в архиве: {name}')
    parts = [part for part in normalized.split('/') if part not in ('', '.')]
    if '..' in parts:
        raise ExtractError(f'выход за пределы каталога в архиве: {name}')
    return '/'.join(parts)


def _is_protected(relative: str) -> bool:
    """Members that belong to the launcher or to the checkout, never to an update."""
    first = relative.split('/', 1)[0].lower()
    if first in PROTECTED_TOP:
        return True
    return relative.lower() in PROTECTED_FILES


def extract(layout: Layout, archive_path: Path, version_id: str, log,
            strip_root: bool | None = None) -> Path:
    """Unpack `archive_path` into versions/<version_id> after full validation.

    GitHub zipballs wrap everything in `<owner>-<repo>-<sha>/`; a release asset built by
    `release.ps1` does not. `strip_root=True` (used for zipballs) removes that wrapper,
    `False` never does, and the default `None` strips it only when the archive really
    contains that directory entry and no file next to it - so a release that happens to
    consist of one folder keeps its folder.
    """
    if version_id in PROTECTED_TOP:
        raise ExtractError(f'недопустимый идентификатор версии: {version_id}')
    destination = layout.assert_mutable(layout.version_dir(version_id))
    if destination.exists():
        log.info(f'версия {version_id} уже распакована')
        return destination

    if not archive_path.exists():
        raise ExtractError(f'нет файла архива: {archive_path}')
    try:
        with zipfile.ZipFile(archive_path) as archive:
            entries: list[tuple[zipfile.ZipInfo, str, bool]] = []
            for info in archive.infolist():
                relative = _check_member(info.filename)
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise ExtractError(f'символическая ссылка в архиве: {info.filename}')
                entries.append((info, relative, info.is_dir()))
            if not entries:
                raise ExtractError('архив пуст')
            if strip_root is not False:
                entries = _strip_single_root(entries, force=(strip_root is True))
                if not entries:
                    raise ExtractError('после снятия корневого каталога архив пуст')
            files = [entry for entry in entries if not entry[2]]
            if not files:
                raise ExtractError('в архиве нет файлов')
            skipped = [entry for entry in entries if _is_protected(entry[1])]
            entries = [entry for entry in entries if not _is_protected(entry[1])]
            files = [entry for entry in entries if not entry[2]]
            if not files:
                raise ExtractError(
                    'архив состоит только из файлов лаунчера и служебных каталогов - '
                    'устанавливать нечего'
                )
            if skipped:
                tops = sorted({entry[1].split('/', 1)[0] for entry in skipped})
                joined = ', '.join(tops)
                log.warn(
                    f'пропущено {len(skipped)} служебных файлов ({joined}) - '
                    'код лаунчера и состояние не перезаписываются'
                )
            bad = archive.testzip()
            if bad:
                raise ExtractError(f'повреждённый файл в архиве: {bad}')

            layout.versions_dir.mkdir(parents=True, exist_ok=True)
            staging = Path(tempfile.mkdtemp(prefix=f'{layout.staging_prefix}{version_id}-',
                                            dir=str(layout.versions_dir)))
            try:
                for info, relative, is_dir in entries:
                    target = staging / Path(relative)
                    if is_dir:
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(info) as source, target.open('wb') as handle:
                        shutil.copyfileobj(source, handle, 1 << 20)
                if count_files(staging) == 0:
                    raise ExtractError('после распаковки не осталось файлов')
                os.replace(staging, destination)
            except BaseException:
                shutil.rmtree(staging, ignore_errors=True)
                raise
    except zipfile.BadZipFile as exc:
        raise ExtractError(f'файл не является zip-архивом: {archive_path.name}: {exc}') from exc

    log.ok(f'распаковано: versions/{version_id} ({len(files)} файлов)')
    return destination


def _strip_single_root(entries: list[tuple[zipfile.ZipInfo, str, bool]],
                      force: bool = False) -> list[tuple[zipfile.ZipInfo, str, bool]]:
    """Drop a single wrapping directory (the shape of a GitHub zipball)."""
    tops = {relative.split('/', 1)[0] for _info, relative, _is_dir in entries}
    if len(tops) != 1:
        return entries
    only = next(iter(tops))
    if any(relative == only and not is_dir for _info, relative, is_dir in entries):
        return entries
    if not force and not any(relative == only and is_dir for _info, relative, is_dir in entries):
        return entries
    prefix = only + '/'
    stripped = []
    for info, relative, is_dir in entries:
        if not relative.startswith(prefix):
            continue
        inner = relative[len(prefix):]
        if not inner:
            continue
        stripped.append((info, inner, is_dir))
    return stripped


def count_files(directory: Path) -> int:
    return _count_files(directory)


# ---------------------------------------------------------------------- switch
def activate(layout: Layout, version_id: str, state: dict, log) -> None:
    directory = layout.version_dir(version_id)
    if not directory.is_dir():
        raise ExtractError(f'нет каталога версии {version_id} - переключение отменено')
    previous = layout.read_active()
    layout.write_active(version_id)
    state['active'] = version_id
    state.setdefault('installed', {}).setdefault(version_id, {}).setdefault('installed_at', now())
    save_state(layout, state)
    if previous and previous != version_id:
        log.ok(f'активная версия: {previous} -> {version_id}')
    else:
        log.ok(f'активная версия: {version_id}')


def rollback(layout: Layout, previous: str | None, state: dict, log) -> None:
    if previous:
        layout.write_active(previous)
        state['active'] = previous
        save_state(layout, state)
        log.warn(f'ОТКАТ: активная версия возвращена на {previous}')
    else:
        log.warn('ОТКАТ: предыдущей версии нет, active не менялся')


# ---------------------------------------------------------------------- rotation
def rotate(layout: Layout, state: dict, keep: int, log, protected: set[str] | None = None) -> list[str]:
    """Delete old versions and their archives, keeping `keep` unprotected ones."""
    if gitrepo.is_repo(layout.root):
        protected_ids = {item for item in (protected or set()) if item}
        removed = trim_state(layout, state, keep, protected_ids)
        cleanup_legacy(layout, log)
        if removed:
            log.ok(f'ротация: удалены старые записи версий: {", ".join(removed)}')
        else:
            log.info(f'ротация: нечего удалять (лимит {keep})')
        return removed
    protected_ids = {item for item in (protected or set()) if item}
    active = layout.read_active()
    removed: list[str] = []
    rows = installed(layout, state)
    unprotected = [row['id'] for row in rows if row['id'] not in protected_ids and row['id'] != active]
    for version_id in unprotected[keep:]:
        directory = layout.version_dir(version_id)
        try:
            target = layout.assert_mutable(directory)
            shutil.rmtree(target)
        except (OSError, IsolationError) as exc:
            log.warn(f'не удалось удалить версию {version_id}: {exc}')
            continue
        archive = layout.archive(version_id)
        if archive.exists():
            try:
                layout.assert_mutable(archive).unlink()
            except (OSError, IsolationError):
                pass
        state.get('installed', {}).pop(version_id, None)
        removed.append(version_id)
        log.info(f'ротация: удалена версия {version_id}')
    if removed:
        save_state(layout, state)
        log.ok(f'ротация: удалено {len(removed)} из {len(rows)}, оставлено {keep} незакреплённых + защищённые')
    else:
        log.info(f'ротация: нечего удалять (лимит {keep}, версий {len(rows)})')
    return removed
