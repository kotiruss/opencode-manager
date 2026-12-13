from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest
from textual.app import App, ComposeResult
from textual.widgets import Input, Static

from opencode_manager import auditor, auditor_cli


def test_read_handoff_returns_capability_and_removes_file(tmp_path: Path) -> None:
    path = tmp_path / "handoff.json"
    path.write_text(
        json.dumps({"port": 32123, "token": "gui-capability"}),
        encoding="utf-8",
    )

    port, token = auditor_cli._read_handoff(path)

    assert port == 32123
    assert token == "gui-capability"
    assert not path.exists()


def test_read_handoff_rejects_incomplete_data_and_still_removes_file(
    tmp_path: Path,
) -> None:
    path = tmp_path / "handoff.json"
    path.write_text(json.dumps({"port": 0, "token": ""}), encoding="utf-8")

    with pytest.raises(ValueError):
        auditor_cli._read_handoff(path)

    assert not path.exists()


def test_connection_settings_use_handoff_and_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import argparse

    handoff = tmp_path / "handoff.json"
    handoff.write_text(
        json.dumps({"port": 40001, "token": "file-token"}),
        encoding="utf-8",
    )
    args = argparse.Namespace(
        handoff=str(handoff), port=None, token=None
    )
    assert auditor_cli._connection_settings(args) == (40001, "file-token")

    monkeypatch.setenv(auditor_cli.ENV_PORT, "40002")
    monkeypatch.setenv(auditor_cli.ENV_GUI_TOKEN, "env-token")
    args = argparse.Namespace(handoff=None, port=None, token=None)
    assert auditor_cli._connection_settings(args) == (40002, "env-token")


def test_client_uses_loopback_bridge_and_reports_stopped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        auditor.AuditorBridge,
        "_analyse_request",
        lambda self, key, generation: None,
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(), on_request=lambda: None
    )
    client = auditor_cli.AuditorClient(bridge.port, bridge.gui_token)
    try:
        assert client.ready() == {"ready": True}
        snapshot = client.snapshot()
        assert snapshot["requests"] == []
        assert client.stopped() == {"stopped": True}

        bridge.add_request(
            {
                "id": "request-1",
                "sessionID": "session-1",
                "action": "shell",
                "resources": ["git status"],
                "directory": str(Path.cwd()),
            }
        )
        snapshot = client.snapshot()
        key = snapshot["requests"][0]["key"]
        response = client.context(
            key,
            "extra",
            [
                {
                    "path": "a.txt",
                    "content": "hello",
                    "format": "utf-8",
                    "binary": False,
                }
            ],
        )
        assert response["accepted"] is True
        snapshot = client.snapshot()
        assert snapshot["requests"][0]["context"]["note"] == "extra"
        assert client.decision(key, "reject") == {"accepted": True}
        assert bridge.get_plugin_decision(key)["decision"] == "reject"
    finally:
        bridge.close()


def test_cli_status_labels_cover_bridge_states() -> None:
    assert auditor_cli._status_text("waiting") == "Ожидает решения"
    assert auditor_cli._status_text("approved_once") == "Разрешено один раз"
    assert auditor_cli._status_text("rejected") == "Отклонено"
    assert auditor_cli._status_text("custom") == "custom"


def test_cli_marks_automatic_low_risk_approval() -> None:
    assert (
        auditor_cli._request_status_text({"status": "decision_sent"})
        == "Решение отправлено"
    )
    assert (
        auditor_cli._request_status_text(
            {"status": "decision_sent", "auto_decision": "low_risk"}
        )
        == "Решение отправлено · авто"
    )
    assert (
        auditor_cli._request_status_text(
            {"status": "decision_sent", "auto_decision": "non_low_risk_timeout"}
        )
        == "Решение отправлено · авто-отказ"
    )
    assert (
        auditor_cli._request_status_text(
            {"status": "waiting", "auto_reject_at": 0}
        )
        == "Ожидает решения"
    )
    assert (
        auditor_cli._request_status_text(
            {"status": "waiting", "auto_reject_at": 1900000000}
        )
        == "Ожидает решения · таймер"
    )


def test_cli_script_loads_context_module_without_package() -> None:
    script = Path(auditor_cli.__file__)
    result = subprocess.run(
        [sys.executable, "-X", "utf8", str(script), "--help"],
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    assert "OPM auditor terminal UI" in result.stdout


def _run_context_dialog(
    base: Path, paths: list[str], note: str = ""
) -> tuple[list[dict | None], str, int]:
    class Host(App[None]):
        def __init__(self) -> None:
            super().__init__()
            self.results: list[dict | None] = []
            self.error = ""
            self.rows = 0

        def compose(self) -> ComposeResult:
            yield Static("host", markup=False)

        def on_mount(self) -> None:
            self.push_screen(
                auditor_cli.ContextScreen(base), callback=self.results.append
            )

    async def scenario() -> tuple[list[dict | None], str, int]:
        app = Host()
        async with app.run_test() as pilot:
            await pilot.pause()
            for value in paths:
                field = app.screen.query_one("#context-path", Input)
                field.value = value
                field.focus()
                await pilot.press("enter")
                await pilot.pause()
            if note:
                app.screen.query_one("#context-note").text = note
            app.error = str(app.screen.query_one("#context-error", Static).render())
            app.rows = app.screen.query_one("#context-files").row_count
            await pilot.press("ctrl+s")
            await pilot.pause()
        return app.results, app.error, app.rows

    return asyncio.run(scenario())


def test_context_dialog_attaches_any_format_and_submits(tmp_path: Path) -> None:
    (tmp_path / "spec.md").write_text("# hello", encoding="utf-8")
    (tmp_path / "blob.bin").write_bytes(b"\x00\x01\x02hello\x00")

    results, error, rows = _run_context_dialog(
        tmp_path, ["spec.md", "blob.bin"], note="please check"
    )

    assert error == ""
    assert rows == 2
    assert results and results[0] is not None
    payload = results[0]
    assert payload["note"] == "please check"
    files = {item["path"]: item for item in payload["files"]}
    assert len(files) == 2
    assert any(item["format"] == "utf-8" for item in files.values())
    assert any(item["binary"] is True for item in files.values())
    assert all(item["content"] for item in files.values())


def test_context_dialog_refuses_secret_store_without_submitting(
    tmp_path: Path,
) -> None:
    (tmp_path / ".env").write_text("SECRET=leak", encoding="utf-8")

    results, error, rows = _run_context_dialog(tmp_path, [".env"])

    assert "запрещено" in error
    assert rows == 0
    assert results == []


def test_details_render_referenced_files_and_user_context() -> None:
    item = {
        "action": "shell",
        "directory": r"C:\project",
        "resources": ["cat notes.txt"],
        "scripts": [],
        "referenced_files": [
            {
                "path": "notes.txt",
                "status": "inspected",
                "format": "utf-8",
                "binary": False,
                "size_bytes": 10,
                "preview": "hello",
            }
        ],
        "context": {
            "note": "please check",
            "files": [
                {
                    "path": "spec.md",
                    "format": "utf-8",
                    "binary": False,
                    "size_bytes": 4,
                    "preview": "spec",
                }
            ],
        },
    }

    text = auditor_cli.AuditorApp._format_details(item, "waiting")

    assert "АВТОМАТИЧЕСКИ ПРОЧИТАННЫЕ ФАЙЛЫ" in text
    assert "notes.txt" in text
    assert "hello" in text
    assert "ДОПОЛНИТЕЛЬНЫЙ КОНТЕКСТ" in text
    assert "please check" in text
    assert "spec.md" in text
