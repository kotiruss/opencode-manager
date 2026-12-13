"""The update flow: check, confirm, download, verify, back up, switch, roll back.

Order matters. The archive is downloaded and unpacked in isolation, the current version
is packed into a backup before anything is switched, and the switch itself is a single
atomic write of `current/ACTIVE`. Any exception in the middle rolls the pointer back to
the version that was running before the attempt.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from github import Candidate, GitHub, GitHubError
import versions


class UpdateError(RuntimeError):
    """An update could not be applied; the active version was left as it was."""


def client_for(config, log) -> GitHub:
    return GitHub(config.repo, timeout=config.timeout, log=log)


def check(layout, config, log, client: GitHub | None = None) -> tuple[Candidate | None, str]:
    """Look for a newer version.

    Returns `(candidate, reason)` where reason is one of:
    'pinned', 'disabled', 'actual', 'new'. A network problem is raised as GitHubError -
    the caller decides whether that is fatal (an explicit check) or a warning (startup).
    """
    if config.pinned_version:
        log.info(f'режим «закреплено»: версия {config.pinned_version}, проверка обновлений не выполняется')
        return None, 'pinned'
    if not config.check_updates:
        log.info('проверка обновлений отключена в настройках (check_updates: false)')
        return None, 'disabled'

    github_client = client or client_for(config, log)
    candidate = github_client.latest(config.branch)
    if candidate is None:
        log.info('на GitHub нет релизов и коммитов для проверки')
        return None, 'empty'

    active = layout.read_active()
    if active and candidate.id == active:
        log.ok(f'установлена актуальная версия: {active}')
        return None, 'actual'
    log.info(f'доступна версия {candidate.id} ({candidate.kind}): {candidate.title}')
    return candidate, 'new'


def apply(layout, config, candidate: Candidate, log, client: GitHub | None = None) -> str:
    """Install `candidate` and switch to it. Returns the new version id."""
    previous = layout.read_active()
    state = versions.load_state(layout)
    downloaded: Path | None = None
    new_dir: Path | None = None
    activated = False

    log.step(f'обновление: {previous or "нет версии"} -> {candidate.id} ({candidate.kind})')
    try:
        github_client = client or client_for(config, log)
        downloaded = layout.assert_mutable(layout.download(candidate.id))
        if downloaded.exists() and downloaded.stat().st_size > 0 and not candidate.sha256:
            log.info(f'файл уже скачан: {downloaded.name}')
        else:
            log.info(f'скачивание: {candidate.asset_name or candidate.url}')
            github_client.download(candidate, downloaded, log=log)
            log.ok(f'скачано: {downloaded.name} ({downloaded.stat().st_size // 1024} КБ, sha256 {candidate.sha256[:12]}…)')

        if previous:
            versions.backup(layout, previous, log)

        new_dir = versions.extract(layout, downloaded, candidate.id, log,
                                   strip_root=True if candidate.kind == 'commit' else False)

        if versions.count_files(new_dir) == 0:
            raise UpdateError('новая версия не содержит файлов')

        meta = state.setdefault('installed', {}).setdefault(candidate.id, {})
        meta.update({
            'kind': candidate.kind,
            'installed_at': versions.now(),
            'source': candidate.asset_name or candidate.url,
            'sha256': candidate.sha256,
            'size': candidate.size,
            'title': candidate.title,
            'published_at': candidate.published_at,
        })
        versions.activate(layout, candidate.id, state, log)
        activated = True

        if layout.read_active() != candidate.id:
            raise UpdateError('после переключения active указывает не на новую версию')

        protected = {candidate.id}
        if config.pinned_version:
            protected.add(config.pinned_version)
        versions.rotate(layout, state, config.max_versions_to_keep, log, protected=protected)
        log.ok(f'обновление применено: версия {candidate.id}')
        return candidate.id

    except (GitHubError, versions.ExtractError, UpdateError, OSError) as exc:
        log.error(f'обновление отклонено: {exc}')
        if activated:
            versions.rollback(layout, previous, state, log)
        if new_dir is not None and new_dir.is_dir() and layout.read_active() != candidate.id:
            try:
                shutil.rmtree(layout.assert_mutable(new_dir), ignore_errors=True)
                log.info(f'удалена неполная версия {candidate.id}')
            except Exception:  # pragma: no cover - cleanup must not mask the reason
                pass
        raise UpdateError(str(exc)) from exc


def restore(layout, version_id: str, log) -> str:
    """Switch to a version that is already unpacked locally (no download, no network)."""
    state = versions.load_state(layout)
    directory = layout.version_dir(version_id)
    if not directory.is_dir():
        raise UpdateError(f'версии {version_id} нет локально')
    previous = layout.read_active()
    if previous == version_id:
        log.info(f'версия {version_id} уже активна')
        return version_id
    if previous:
        versions.backup(layout, previous, log)
    try:
        versions.activate(layout, version_id, state, log)
    except Exception as exc:
        versions.rollback(layout, previous, state, log)
        raise UpdateError(str(exc)) from exc
    return version_id
