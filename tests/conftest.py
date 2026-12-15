"""Keep tests away from the real shared projects/.env fallback."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_projects_env(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from opencode_manager import auditor

    monkeypatch.setattr(auditor, "PROJECTS_ENV_PATH", tmp_path / "no_projects.env")
