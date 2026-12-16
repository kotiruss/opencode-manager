"""Git operations for updating the project working directory in place.

The working tree itself is the active copy. Updates move it with
``git pull --ff-only origin <branch>``; old releases stay in git history/tags,
so no unpacked copies or backup archives are stored inside the project.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from github import normalize_id


class GitError(RuntimeError):
    """A git command failed or git is unavailable."""


def _run(root: Path | str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    command = ["git", "-C", str(root), *args]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise GitError("git не найден в PATH") from exc
    except OSError as exc:
        raise GitError(f"не удалось запустить git: {exc}") from exc
    if check and completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise GitError(detail or f"git {' '.join(args)}: код {completed.returncode}")
    return completed


def _text(root: Path | str, *args: str) -> str:
    return (_run(root, *args).stdout or "").strip()


def is_repo(root: Path | str) -> bool:
    return (Path(root) / ".git").exists()


def head_sha(root: Path | str) -> str:
    return _text(root, "rev-parse", "HEAD")


def current_branch(root: Path | str) -> str:
    completed = _run(root, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
    return (completed.stdout or "").strip() if completed.returncode == 0 else ""


def is_clean(root: Path | str) -> bool:
    completed = _run(root, "status", "--porcelain", "--untracked-files=no")
    return not (completed.stdout or "").strip()


def fetch(root: Path | str, branch: str) -> None:
    """Refresh remote tags and the configured remote branch."""
    _run(root, "fetch", "--tags", "origin")
    _run(root, "fetch", "origin", f"refs/heads/{branch}:refs/remotes/origin/{branch}")


def remote_sha(root: Path | str, branch: str) -> str:
    return _text(root, "rev-parse", f"refs/remotes/origin/{branch}")


def pull_ff_only(root: Path | str, branch: str) -> str:
    return (_run(root, "pull", "--ff-only", "origin", branch).stdout or "").strip()


def is_ancestor(root: Path | str, ancestor: str, descendant: str) -> bool:
    completed = _run(
        root, "merge-base", "--is-ancestor", ancestor, descendant, check=False
    )
    return completed.returncode == 0


def exact_tag(root: Path | str, ref: str) -> str:
    completed = _run(root, "describe", "--tags", "--exact-match", ref, check=False)
    if completed.returncode != 0:
        return ""
    return (completed.stdout or "").strip()


def short_sha(root: Path | str, ref: str = "HEAD") -> str:
    return _text(root, "rev-parse", "--short=7", ref)


def version_id_at(root: Path | str, ref: str = "HEAD") -> str:
    """Version label: exact git tag if present, otherwise short commit hash."""
    tag = exact_tag(root, ref)
    if tag:
        return normalize_id(tag)
    return normalize_id(short_sha(root, ref))


def commit_title(root: Path | str, ref: str = "HEAD") -> str:
    return _text(root, "log", "-1", "--format=%s", ref)


def commit_date(root: Path | str, ref: str = "HEAD") -> str:
    return _text(root, "log", "-1", "--format=%cI", ref)


def ref_exists(root: Path | str, ref: str) -> bool:
    completed = _run(
        root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False
    )
    return completed.returncode == 0


def switch_branch(root: Path | str, branch: str) -> None:
    _run(root, "switch", branch)


def checkout_ref(root: Path | str, ref: str) -> None:
    _run(root, "switch", "--detach", ref)
