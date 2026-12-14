"""GitHub side of the launcher: what is the newest version and how to fetch it.

Two sources are supported, in this order:

1. a GitHub Release (that is what `release.ps1` publishes: a tag plus a project zip);
2. the head commit of the configured branch (`zipball`), used only when the repository
   has no releases at all - so a fresh repository without a release yet still updates.

Nothing is written here: `download` fills a file that the caller has already placed
inside `versions/downloads/`, and the caller verifies the checksum again.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

API = 'https://api.github.com'
UA = 'project-launcher/1.0'
SAFE_ID = re.compile(r'[^A-Za-z0-9._-]+')


class GitHubError(RuntimeError):
    """Network, authorization or API error - the caller reports it and keeps going."""


@dataclass
class Candidate:
    """A version that can be installed."""

    id: str
    kind: str                 # 'release' | 'commit'
    title: str = ''
    asset_name: str = ''
    url: str = ''
    sha256: str = ''
    size: int = 0
    published_at: str = ''
    extra: dict = field(default_factory=dict)

    @property
    def is_archive(self) -> bool:
        return self.kind == 'release'


def normalize_id(value: str) -> str:
    """Make a tag/branch name usable as a directory name."""
    clean = SAFE_ID.sub('-', str(value)).strip('-')
    return clean or 'unknown'


def token_from_env() -> str | None:
    """Token for private repositories, taken from the environment only.

    The launcher never reads git credential stores or `gh` auth files: a secret on disk
    is not a configuration value.
    """
    for name in ('GITHUB_TOKEN', 'GH_TOKEN'):
        value = os.environ.get(name)
        if value:
            return value.strip()
    return None


class GitHub:
    def __init__(self, repo: str, token: str | None = None, api_base: str = API,
                 timeout: int = 30, log=None) -> None:
        self.repo = repo
        self.token = token if token is not None else token_from_env()
        self.api_base = api_base.rstrip('/')
        self.timeout = timeout
        self.log = log

    # ------------------------------------------------------------------ transport
    def _headers(self, accept: str) -> dict[str, str]:
        headers = {'User-Agent': UA, 'Accept': accept, 'X-GitHub-Api-Version': '2022-11-28'}
        if self.token:
            headers['Authorization'] = f'Bearer {self.token}'
        return headers

    def _fetch(self, url: str, accept: str = 'application/vnd.github+json') -> bytes:
        request = urllib.request.Request(url, headers=self._headers(accept))
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise GitHubError(f'404: не найдено на GitHub - {url}') from exc
            if exc.code in (401, 403):
                hint = '' if self.token else ' (приватный репозиторий? задайте GITHUB_TOKEN)'
                raise GitHubError(f'{exc.code}: доступ запрещён{hint} - {url}') from exc
            raise GitHubError(f'HTTP {exc.code} - {url}') from exc
        except urllib.error.URLError as exc:
            raise GitHubError(f'сеть недоступна: {exc.reason} - {url}') from exc

    def _json(self, url: str):
        raw = self._fetch(url)
        try:
            return json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GitHubError(f'ответ GitHub не JSON: {url}: {exc}') from exc

    # ------------------------------------------------------------------ queries
    def releases(self, limit: int = 10) -> list[dict]:
        return list(self._json(f'{self.api_base}/repos/{self.repo}/releases?per_page={limit}') or [])

    def latest(self, branch: str = 'main') -> Candidate | None:
        """Newest installable version, or None when the repository really has nothing.

        A repository that cannot be read at all (private without a token) is an error,
        not "nothing to update": telling the user "новых версий нет" would hide the
        missing access behind a green message.
        """
        release_error: GitHubError | None = None
        try:
            entries = self.releases()
        except GitHubError as exc:
            if self.log:
                self.log.warn(f'список релизов недоступен: {exc}')
            entries = []
            release_error = exc

        drafts: list[str] = []
        prereleases: list[str] = []
        for entry in entries:
            tag = str(entry.get('tag_name') or entry.get('name') or '?')
            if entry.get('draft'):
                drafts.append(tag)
                continue
            if entry.get('prerelease'):
                prereleases.append(tag)
                continue
            return self._from_release(entry)

        # A draft is not a release: it has no asset and cannot be installed. Silently
        # skipping it made the launcher claim "актуальная версия" while the repository
        # page showed a newer version, so the skipped entries are named here.
        if self.log:
            for tag in drafts:
                self.log.warn(
                    f'черновик релиза {tag} не опубликован - установить нельзя '
                    '(завершите выпуск через release.ps1)'
                )
            for tag in prereleases:
                self.log.warn(f'предварительный релиз {tag} пропущен - он не считается выпуском')

        try:
            return self._from_commit(branch)
        except GitHubError as exc:
            if self.log:
                self.log.warn(f'коммит ветки {branch} недоступен: {exc}')
            if not self.token:
                raise GitHubError(
                    f'репозиторий {self.repo} недоступен: не найден или приватный. '
                    'Для приватного задайте GITHUB_TOKEN (или GH_TOKEN) в окружении'
                ) from exc
            if release_error is not None:
                raise release_error
            return None

    def _from_release(self, entry: dict) -> Candidate:
        tag = str(entry.get('tag_name') or entry.get('name') or '')
        assets = [a for a in (entry.get('assets') or []) if str(a.get('name', '')).lower().endswith('.zip')]
        asset = assets[0] if assets else None
        digest = str((asset or {}).get('digest') or '')
        if digest.startswith('sha256:'):
            digest = digest.split(':', 1)[1]
        url = ''
        if asset:
            # the API asset URL works with the token; the browser URL needs a session cookie
            url = str(asset.get('url') or asset.get('browser_download_url') or '')
        return Candidate(
            id=normalize_id(tag),
            kind='release',
            title=str(entry.get('name') or tag),
            asset_name=str((asset or {}).get('name') or ''),
            url=url,
            sha256=digest,
            size=int((asset or {}).get('size') or 0),
            published_at=str(entry.get('published_at') or entry.get('created_at') or ''),
            extra={'tag': tag},
        )

    def _from_commit(self, branch: str) -> Candidate | None:
        payload = self._json(f'{self.api_base}/repos/{self.repo}/commits/{branch}')
        sha = str(payload.get('sha') or '')
        if not sha:
            return None
        commit = payload.get('commit') or {}
        message = str(commit.get('message') or '').splitlines()[0] if commit.get('message') else ''
        date = ''
        for key in ('committer', 'author'):
            if isinstance(commit.get(key), dict) and commit[key].get('date'):
                date = str(commit[key]['date'])
                break
        return Candidate(
            id=normalize_id(sha[:7]),
            kind='commit',
            title=message or sha[:7],
            asset_name=f'zipball-{sha[:7]}.zip',
            url=f'{self.api_base}/repos/{self.repo}/zipball/{sha}',
            published_at=date,
            extra={'sha': sha, 'branch': branch},
        )

    # ------------------------------------------------------------------ download
    def download(self, candidate: Candidate, destination: Path, log=None) -> Path:
        """Stream the archive to `destination` and return its sha256.

        The checksum from the API (release assets carry one) is verified here, so a
        half-downloaded or truncated asset never reaches the extractor.
        """
        if not candidate.url:
            raise GitHubError(f'у версии {candidate.id} нет файла для скачивания')
        destination.parent.mkdir(parents=True, exist_ok=True)
        accept = 'application/octet-stream' if '/releases/assets/' in candidate.url else 'application/vnd.github+json'
        request = urllib.request.Request(candidate.url, headers=self._headers(accept))
        digest = hashlib.sha256()
        total = 0
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response, \
                    destination.open('wb') as handle:
                while True:
                    chunk = response.read(262144)
                    if not chunk:
                        break
                    handle.write(chunk)
                    digest.update(chunk)
                    total += len(chunk)
        except urllib.error.HTTPError as exc:
            raise GitHubError(f'HTTP {exc.code} при скачивании {candidate.id}') from exc
        except urllib.error.URLError as exc:
            raise GitHubError(f'сеть недоступна: {exc.reason}') from exc

        if total == 0:
            raise GitHubError(f'скачан пустой файл для версии {candidate.id}')
        actual = digest.hexdigest()
        if candidate.sha256 and actual.lower() != candidate.sha256.lower():
            raise GitHubError(
                f'контрольная сумма не совпала для {candidate.id}: '
                f'ожидалось {candidate.sha256[:12]}…, получено {actual[:12]}…'
            )
        if log:
            log.debug(f'sha256 {candidate.id}: {actual}')
        candidate.sha256 = actual
        candidate.size = total
        return destination
