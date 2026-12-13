from __future__ import annotations

from pathlib import Path

import pytest

from opencode_manager.cli import app as app_module
from opencode_manager.cli.app import App
from opencode_manager.cli.console import Console
from opencode_manager.services.projects import DEFAULT_DATA, ProjectService
from opencode_manager.storage.json_store import JsonStore


def _service(tmp_path: Path) -> ProjectService:
    return ProjectService(JsonStore(tmp_path / "state" / "projects.json", DEFAULT_DATA))


def test_app_delegates_to_manager_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeManagerApp:
        def __init__(
            self, console: Console, projects: ProjectService, **kwargs: object
        ) -> None:
            captured["console"] = console
            captured["projects"] = projects
            captured.update(kwargs)

        def run(self) -> int:
            return 7

    cleanup_calls: list[bool] = []
    monkeypatch.setattr(app_module, "ManagerApp", FakeManagerApp)
    monkeypatch.setattr(
        app_module,
        "terminate_opencode_processes",
        lambda: cleanup_calls.append(True),
    )
    service = _service(tmp_path)
    app = App(
        Console(no_color=True),
        service,
        opencode_binary="C:/opencode.exe",
        opencode_args=["-c"],
    )

    assert app.run() == 7
    assert captured["projects"] is service
    assert captured["opencode_binary"] == "C:/opencode.exe"
    assert captured["opencode_args"] == ("-c",)
    assert captured["state"] is app.menu_state
    assert cleanup_calls == [True]
