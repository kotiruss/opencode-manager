from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from opencode_manager import auditor
from opencode_manager.auditor_costs import CostLedger


def _wait_for(predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def _entry(cost: float, *, command: str = "git status") -> dict:
    return {
        "recorded_at": time.time(),
        "key": f"session:{command}",
        "session_id": "session-1",
        "action": "shell",
        "model": "test/model",
        "command": command,
        "cost_usd": cost,
        "prompt_tokens": 100,
        "completion_tokens": 20,
        "total_tokens": 120,
    }


def test_cost_ledger_persists_entries_and_cumulative_totals(tmp_path: Path) -> None:
    path = tmp_path / "auditor_costs.json"
    ledger = CostLedger(path)
    ledger.record(_entry(0.001))
    ledger.record(_entry(0.002))

    reopened = CostLedger(path)
    snapshot = reopened.snapshot()

    assert snapshot["revision"] == 2
    assert snapshot["totals"]["analyses"] == 2
    assert snapshot["totals"]["cost_usd"] == pytest.approx(0.003)
    assert snapshot["totals"]["prompt_tokens"] == 200
    assert snapshot["totals"]["total_tokens"] == 240
    assert [item["cost_usd"] for item in snapshot["entries"]] == [
        0.002,
        0.001,
    ]


def test_cost_ledger_trimming_keeps_all_time_totals(tmp_path: Path) -> None:
    path = tmp_path / "auditor_costs.json"
    ledger = CostLedger(path, max_entries=2)
    for index in range(3):
        ledger.record(_entry(0.1 * (index + 1), command=f"command-{index}"))

    snapshot = ledger.snapshot()

    assert len(snapshot["entries"]) == 2
    assert snapshot["entries"][0]["command"] == "command-2"
    assert snapshot["totals"]["analyses"] == 3
    assert snapshot["totals"]["cost_usd"] == pytest.approx(0.6)


def test_cost_ledger_picks_up_entries_written_by_another_process(
    tmp_path: Path,
) -> None:
    path = tmp_path / "auditor_costs.json"
    first = CostLedger(path)
    second = CostLedger(path)
    assert second.snapshot()["totals"]["analyses"] == 0

    first.record(_entry(0.0005))
    snapshot = second.snapshot()

    assert snapshot["totals"]["analyses"] == 1
    assert snapshot["entries"][0]["cost_usd"] == pytest.approx(0.0005)


def test_bridge_records_and_persists_billed_analysis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state_dir = tmp_path / "state"
    monkeypatch.setenv("OPENCODE_MANAGER_STATE_DIR", str(state_dir))

    def fake_analyze(request, settings):
        auditor._remember_openrouter_usage(
            {
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 30,
                    "total_tokens": 150,
                    "cost": 0.000123,
                }
            }
        )
        return "Риск: НИЗКИЙ — только чтение.", ""

    monkeypatch.setattr(auditor, "analyze_with_openrouter", fake_analyze)
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(api_key="sk-or-v1-test"),
        on_request=lambda: None,
    )
    try:
        bridge.add_request(
            {
                "id": "request-1",
                "sessionID": "session-1",
                "action": "shell",
                "resources": ["git status"],
                "directory": str(tmp_path),
            }
        )
        assert _wait_for(
            lambda: bridge.snapshot()["cost"]["totals"]["analyses"] == 1
        )

        snapshot = bridge.snapshot()
        request = snapshot["requests"][0]
        assert request["cost"]["cost_usd"] == pytest.approx(0.000123)
        assert request["analysis_cached"] is False

        totals = snapshot["cost"]["totals"]
        assert totals["cost_usd"] == pytest.approx(0.000123)
        assert totals["prompt_tokens"] == 120
        assert totals["completion_tokens"] == 30
        assert totals["total_tokens"] == 150
        entry = snapshot["cost"]["entries"][0]
        assert entry["session_id"] == "session-1"
        assert entry["command"] == "git status"
    finally:
        bridge.close()

    data = json.loads((state_dir / "auditor_costs.json").read_text("utf-8"))
    assert data["totals"]["cost_usd"] == pytest.approx(0.000123)


def test_bridge_cost_entry_redacts_known_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "OPENCODE_MANAGER_STATE_DIR", str(tmp_path / "state")
    )
    secret = "sk-or-v1-very-secret-value"

    def fake_analyze(request, settings):
        auditor._remember_openrouter_usage(
            {"usage": {"cost": 0.0001, "total_tokens": 10}}
        )
        return "Риск: ВЫСОКИЙ — секрет в команде.", ""

    monkeypatch.setattr(auditor, "analyze_with_openrouter", fake_analyze)
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(
            api_key=secret, auto_allow_low=False, auto_reject_seconds=0
        ),
        on_request=lambda: None,
    )
    try:
        bridge.add_request(
            {
                "id": "request-1",
                "sessionID": "session-1",
                "action": "shell",
                "resources": [f"Write-Output {secret}"],
                "directory": str(tmp_path),
            }
        )
        assert _wait_for(
            lambda: bridge.snapshot()["cost"]["totals"]["analyses"] == 1
        )
        entry = bridge.snapshot()["cost"]["entries"][0]
        assert secret not in entry["command"]
    finally:
        bridge.close()
