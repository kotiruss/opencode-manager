"""Persistent model benchmark history for the OPM command auditor.

Every configured number of real analyses the bridge asks the same prompt to a
small group of free models. The store keeps:

* the model that answered fastest and is used first for the next analyses;
* per-model win/sample/failure counters and latency totals;
* a bounded history of comparisons with the redacted command, each model's
  latency, verdict, token usage and full redacted analysis text.

The history is intentionally separate from the spend ledger: it is meant for
later quality and safety review, not only for cost accounting.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .storage.json_store import JsonStore, StoreError

logger = logging.getLogger(__name__)

BENCHMARK_FILE_NAME = "auditor_benchmarks.json"
BENCHMARK_VERSION = 1
MAX_BENCHMARK_ENTRIES = 200
MODEL_NAME_LIMIT = 200


def _as_float(value: object, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return default
    return default


def _as_int(value: object) -> int:
    number = _as_float(value, 0.0)
    return max(0, int(number))


def empty_model_stats() -> dict[str, Any]:
    return {
        "wins": 0,
        "samples": 0,
        "failures": 0,
        "latency_total_seconds": 0.0,
        "last_latency_seconds": 0.0,
        "last_risk": "",
        "last_error": False,
        "last_seen": 0.0,
    }


def empty_benchmark_state() -> dict[str, Any]:
    return {
        "version": BENCHMARK_VERSION,
        "revision": 0,
        "updated_at": 0.0,
        "benchmarks_total": 0,
        "preferred_model": "",
        "models": {},
        "entries": [],
    }


def _normalise_stats(value: object) -> dict[str, Any]:
    source = value if isinstance(value, Mapping) else {}
    stats = empty_model_stats()
    stats["wins"] = _as_int(source.get("wins"))
    stats["samples"] = _as_int(source.get("samples"))
    stats["failures"] = _as_int(source.get("failures"))
    stats["latency_total_seconds"] = max(
        0.0, _as_float(source.get("latency_total_seconds"))
    )
    stats["last_latency_seconds"] = max(
        0.0, _as_float(source.get("last_latency_seconds"))
    )
    stats["last_risk"] = str(source.get("last_risk", ""))[:32]
    stats["last_error"] = bool(source.get("last_error"))
    stats["last_seen"] = max(0.0, _as_float(source.get("last_seen")))
    return stats


def _normalise_state(
    value: object, *, max_entries: int = MAX_BENCHMARK_ENTRIES
) -> dict[str, Any]:
    data = empty_benchmark_state()
    if not isinstance(value, Mapping):
        return data
    data["revision"] = _as_int(value.get("revision"))
    data["updated_at"] = max(0.0, _as_float(value.get("updated_at")))
    data["benchmarks_total"] = _as_int(value.get("benchmarks_total"))
    data["preferred_model"] = str(value.get("preferred_model", ""))[
        :MODEL_NAME_LIMIT
    ]

    raw_models = value.get("models")
    if isinstance(raw_models, Mapping):
        models: dict[str, dict[str, Any]] = {}
        for name, stats in raw_models.items():
            if not isinstance(name, str) or not name.strip():
                continue
            models[name[:MODEL_NAME_LIMIT]] = _normalise_stats(stats)
        data["models"] = models

    raw_entries = value.get("entries")
    if isinstance(raw_entries, list):
        entries = [
            dict(item) for item in raw_entries if isinstance(item, Mapping)
        ]
        data["entries"] = entries[-max(1, int(max_entries)):]
    return data


class BenchmarkStore:
    """Thread-safe JSON store for model preference and comparison history."""

    def __init__(
        self,
        path: Path,
        *,
        max_entries: int = MAX_BENCHMARK_ENTRIES,
    ) -> None:
        self.path = Path(path)
        self.max_entries = max(1, int(max_entries))
        self._store = JsonStore(
            self.path, empty_benchmark_state(), backup_count=0
        )
        self._lock = threading.RLock()
        self._data = self._safe_load()
        self._signature = self._store.signature()
        self._analyses_since_benchmark = 0

    # ------------------------------------------------------------- persistence
    def _safe_load(self) -> dict[str, Any]:
        try:
            data = self._store.load()
        except StoreError as exc:
            logger.warning(
                "Не удалось прочитать историю бенчмарков аудитора %s: %s",
                self.path,
                exc,
            )
            return empty_benchmark_state()
        return _normalise_state(data, max_entries=self.max_entries)

    def _refresh(self) -> None:
        signature = self._store.signature()
        if signature == self._signature:
            return
        self._data = self._safe_load()
        self._signature = signature

    # -------------------------------------------------------------- scheduling
    def note_analysis(self, every: int) -> bool:
        """Count one real analysis; return True when a benchmark is due."""

        interval = max(0, int(every))
        if interval <= 0:
            return False
        with self._lock:
            self._analyses_since_benchmark += 1
            if self._analyses_since_benchmark < interval:
                return False
            self._analyses_since_benchmark = 0
            return True

    # -------------------------------------------------------------- preference
    def preferred_model(self, allowed: Sequence[str] = ()) -> str:
        with self._lock:
            self._refresh()
            value = str(self._data.get("preferred_model", ""))[
                :MODEL_NAME_LIMIT
            ]
        if not value:
            return ""
        if allowed and value not in set(allowed):
            return ""
        return value

    def benchmarks_total(self) -> int:
        with self._lock:
            self._refresh()
            return _as_int(self._data.get("benchmarks_total"))

    # ------------------------------------------------------------------ record
    def record_benchmark(self, entry: Mapping[str, Any]) -> dict[str, Any]:
        """Append one comparison and update the preferred model."""

        stored = dict(entry)
        stored.setdefault("recorded_at", time.time())
        winner = str(stored.get("winner", ""))[:MODEL_NAME_LIMIT]
        now = _as_float(stored.get("recorded_at"), time.time())
        with self._lock:
            data = self._data
            try:
                with self._store.locked():
                    data = self._safe_load()
                    data["benchmarks_total"] = _as_int(
                        data.get("benchmarks_total")
                    ) + 1
                    models = data.setdefault("models", {})
                    for result in stored.get("results", []):
                        if not isinstance(result, Mapping):
                            continue
                        model = str(result.get("model", ""))[:MODEL_NAME_LIMIT]
                        if not model:
                            continue
                        stats = _normalise_stats(models.get(model))
                        stats["samples"] += 1
                        latency = result.get("latency_seconds")
                        if latency is not None:
                            seconds = max(0.0, _as_float(latency))
                            stats["latency_total_seconds"] += seconds
                            stats["last_latency_seconds"] = seconds
                        risk = str(result.get("risk", ""))[:32]
                        if risk:
                            stats["last_risk"] = risk
                        error = bool(result.get("error")) or not risk
                        stats["last_error"] = error
                        if error:
                            stats["failures"] += 1
                        if model == winner:
                            stats["wins"] += 1
                        stats["last_seen"] = now
                        models[model] = stats
                    if winner:
                        data["preferred_model"] = winner
                    entries = data.setdefault("entries", [])
                    entries.append(stored)
                    if len(entries) > self.max_entries:
                        del entries[: len(entries) - self.max_entries]
                    data["revision"] = _as_int(data.get("revision")) + 1
                    data["updated_at"] = now
                    self._store.save(data, backup=False)
                    self._data = data
                    self._signature = self._store.signature()
            except (OSError, StoreError, TypeError, ValueError) as exc:
                logger.warning(
                    "Не удалось сохранить историю бенчмарков аудитора: %s",
                    exc,
                )
                self._data = data
        return stored

    # --------------------------------------------------------------- reporting
    def snapshot(self, limit: int = 20) -> dict[str, Any]:
        size = max(1, int(limit))
        with self._lock:
            self._refresh()
            entries = [
                dict(item)
                for item in self._data.get("entries", [])[-size:]
                if isinstance(item, Mapping)
            ]
            entries.reverse()
            models = {
                str(name): dict(stats)
                for name, stats in (self._data.get("models") or {}).items()
                if isinstance(stats, Mapping)
            }
            return {
                "revision": _as_int(self._data.get("revision")),
                "updated_at": max(
                    0.0, _as_float(self._data.get("updated_at"))
                ),
                "benchmarks_total": _as_int(
                    self._data.get("benchmarks_total")
                ),
                "preferred_model": str(
                    self._data.get("preferred_model", "")
                ),
                "models": models,
                "entries": entries,
            }
