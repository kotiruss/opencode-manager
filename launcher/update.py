"""The update flow: check, confirm, apply.

For a git working tree the update runs ``git pull --ff-only origin <branch>`` in the
project directory itself and records the new version in the launcher state. No zip
archives or unpacked version copies are kept, so the project does not grow with every
update. Git tags and commits remain the version history; restore switches the working
tree to an older tag/commit.

Projects that are not a git repository keep the legacy archive flow.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from github import Candidate, GitHub, GitHubError
import gitrepo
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

    if gitrepo.is_repo(layout.root):
        return _check_git(layout, config, log)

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


def _check_git(layout, config, log) -> tuple[Candidate | None, str]:
    """Compare the working tree with origin/<branch>; no archive download."""
    root = layout.root
    branch = config.branch
    try:
        gitrepo.fetch(root, branch)
        remote = gitrepo.remote_sha(root, branch)
        head = gitrepo.head_sha(root)
        remote_id = gitrepo.version_id_at(root, f'origin/{branch}')
        head_id = gitrepo.version_id_at(root, 'HEAD')
    except gitrepo.GitError as exc:
        raise GitHubError(f'git fetch: {exc}') from exc

    active = layout.read_active()
    if remote == head and active == head_id:
        log.ok(f'установлена актуальная версия: {active}')
        return None, 'actual'
    if (
        remote != head
        and not gitrepo.is_ancestor(root, head, remote)
        and not gitrepo.is_ancestor(root, remote, head)
    ):
        raise GitHubError(
            f'локальная ветка разошлась с origin/{branch}: '
            'возможен только git pull --ff-only'
        )
    if remote != head and gitrepo.is_ancestor(root, remote, head):
        candidate_id = head_id
        ref = 'HEAD'
    else:
        candidate_id = remote_id
        ref = f'origin/{branch}'
    if candidate_id == active and remote == head:
        log.ok(f'установлена актуальная версия: {active}')
        return None, 'actual'
    exact = gitrepo.exact_tag(root, ref)
    try:
        title = gitrepo.commit_title(root, ref)
        published = gitrepo.commit_date(root, ref)
    except gitrepo.GitError:
        title = candidate_id
        published = ''
    log.info(f'доступна версия {candidate_id}: {title or candidate_id}')
    return Candidate(
        id=candidate_id,
        kind='release' if exact else 'commit',
        title=title or candidate_id,
        published_at=published,
        extra={'branch': branch, 'sha': remote, 'mode': 'git'},
    ), 'new'


def _apply_git(layout, config, candidate: Candidate, log) -> str:
    """Update the working directory with git pull --ff-only and record the state."""
    root = layout.root
    branch = config.branch
    previous = layout.read_active()
    log.step(f'обновление: {previous or "нет версии"} -> {candidate.id} (git pull)')
    try:
        if not gitrepo.is_clean(root):
            raise UpdateError(
                'рабочая копия содержит локальные изменения; git pull отменён'
            )
        if gitrepo.current_branch(root) != branch:
            log.info(f'переключение на ветку {branch} перед обновлением')
            gitrepo.switch_branch(root, branch)
        gitrepo.fetch(root, branch)
        output = gitrepo.pull_ff_only(root, branch)
        if output:
            last = output.splitlines()[-1]
            log.info(f'git pull --ff-only origin {branch}: {last}')
        new_id = gitrepo.version_id_at(root, 'HEAD')
        head = gitrepo.head_sha(root)
        exact = gitrepo.exact_tag(root, 'HEAD')
        state = versions.load_state(layout)
        layout.write_active(new_id)
        state['active'] = new_id
        meta = state.setdefault('installed', {}).setdefault(new_id, {})
        meta.update({
            'kind': 'release' if exact else 'commit',
            'installed_at': versions.now(),
            'source': 'git pull --ff-only',
            'commit': head,
            'title': candidate.title or gitrepo.commit_title(root, 'HEAD'),
            'published_at': candidate.published_at or gitrepo.commit_date(root, 'HEAD'),
            'size': 0,
        })
        versions.save_state(layout, state)
        versions.trim_state(
            layout, state, config.max_versions_to_keep,
            protected={new_id, config.pinned_version},
        )
        versions.cleanup_legacy(layout, log)
        log.ok(f'обновление применено: версия {new_id}')
        if previous and previous != new_id:
            log.ok(f'активная версия: {previous} -> {new_id}')
        else:
            log.ok(f'активная версия: {new_id}')
        return new_id
    except (gitrepo.GitError, OSError) as exc:
        log.error(f'обновление отклонено: {exc}')
        raise UpdateError(str(exc)) from exc


def apply(layout, config, candidate: Candidate, log, client: GitHub | None = None) -> str:
    """Install `candidate` and switch to it. Returns the new version id."""
    if gitrepo.is_repo(layout.root):
        return _apply_git(layout, config, candidate, log)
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
    """Switch to an older version (git tag/commit) without downloading anything."""
    if gitrepo.is_repo(layout.root):
        previous = layout.read_active()
        if previous == version_id:
            log.info(f'версия {version_id} уже активна')
            return version_id
        if not gitrepo.is_clean(layout.root):
            raise UpdateError(
                'рабочая копия содержит локальные изменения; переключение отменено'
            )
        if not gitrepo.ref_exists(layout.root, version_id):
            raise UpdateError(f'версии {version_id} нет в git-истории проекта')
        try:
            gitrepo.checkout_ref(layout.root, version_id)
        except gitrepo.GitError as exc:
            raise UpdateError(str(exc)) from exc
        state = versions.load_state(layout)
        layout.write_active(version_id)
        state['active'] = version_id
        versions.save_state(layout, state)
        log.ok(f'активная версия: {previous or "-"} -> {version_id}')
        return version_id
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
