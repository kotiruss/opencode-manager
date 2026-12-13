from __future__ import annotations

from pathlib import Path

from opencode_manager.auditor_benchmarks import BenchmarkStore


def test_note_analysis_triggers_every_interval() -> None:
    store = BenchmarkStore(Path("unused.json"))

    assert store.note_analysis(0) is False
    assert store.note_analysis(2) is False
    assert store.note_analysis(2) is True
    assert store.note_analysis(2) is False
    assert store.note_analysis(2) is True


def test_record_benchmark_updates_preference_and_model_stats(
    tmp_path: Path,
) -> None:
    path = tmp_path / "benchmarks.json"
    store = BenchmarkStore(path)
    store.record_benchmark(
        {
            "winner": "fast:free",
            "results": [
                {
                    "model": "fast:free",
                    "latency_seconds": 1.2,
                    "risk": "low",
                },
                {
                    "model": "slow:free",
                    "latency_seconds": 8.0,
                    "risk": "medium",
                },
                {
                    "model": "broken:free",
                    "latency_seconds": 0.4,
                    "risk": "",
                    "error": "HTTP 500",
                },
            ],
        }
    )

    reloaded = BenchmarkStore(path)
    assert reloaded.preferred_model() == "fast:free"
    assert reloaded.preferred_model(["slow:free"]) == ""
    assert reloaded.benchmarks_total() == 1

    snapshot = reloaded.snapshot()
    fast = snapshot["models"]["fast:free"]
    slow = snapshot["models"]["slow:free"]
    broken = snapshot["models"]["broken:free"]
    assert fast["wins"] == 1
    assert fast["samples"] == 1
    assert fast["last_latency_seconds"] == 1.2
    assert slow["wins"] == 0
    assert slow["last_risk"] == "medium"
    assert broken["failures"] == 1
    assert snapshot["entries"][0]["winner"] == "fast:free"


def test_snapshot_returns_newest_entries_and_respects_the_limit(
    tmp_path: Path,
) -> None:
    store = BenchmarkStore(tmp_path / "benchmarks.json", max_entries=3)
    for index in range(5):
        store.record_benchmark(
            {
                "winner": f"m{index}:free",
                "results": [
                    {
                        "model": f"m{index}:free",
                        "latency_seconds": float(index),
                        "risk": "low",
                    }
                ],
            }
        )

    snapshot = store.snapshot(limit=2)
    assert [item["winner"] for item in snapshot["entries"]] == [
        "m4:free",
        "m3:free",
    ]
    assert snapshot["benchmarks_total"] == 5
