"""Persistent spend ledger for the OPM command auditor.

Every billed OpenRouter analysis that the auditor (the "judge") performs for an
OpenCode agent is appended here. The review UI reads the same data through the
loopback bridge, so the spend list refreshes automatically and survives OPM
restarts. Only the billed amount and token counters are stored; command text is
redacted and truncated before it reaches the file.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .storage.json_store import JsonStore, StoreError

logger = logging.getLogger(__name__)

COST_LEDGER_FILE_NAME = "auditor_costs.json"
LEDGER_VERSION = 1
MAX_COST_LEDGER_ENTRIES = 500
MAX_SNAPSHOT_COST_ENTRIES = 100
_ENTRY_NUMBER_KEYS = ("prompt_tokens", "completion_tokens", "total_tokens")


def empty_cost_ledger() -> dict[str, Any]:
    return {
        "version": LEDGER_VERSION,
        "revision": 0,
        "updated_at": 0.0,
        "totals": {
            "cost_usd": 0.0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "analyses": 0,
        },
        "entries": [],
    }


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
    number = _as_float(value, -1.0)
    if number < 0:
        return 0
    return int(number)


def _normalise_totals(value: object) -> dict[str, Any]:
    source = value if isinstance(value, Mapping) else {}
    totals = empty_cost_ledger()["totals"]
    totals["cost_usd"] = max(0.0, _as_float(source.get("cost_usd")))
    for key in _ENTRY_NUMBER_KEYS:
        totals[key] = _as_int(source.get(key))
    totals["analyses"] = _as_int(source.get("analyses"))
    return totals


def _normalise_ledger(value: object) -> dict[str, Any]:
    data = empty_cost_ledger()
    if not isinstance(value, Mapping):
        return data
    version = _as_int(value.get("version"))
    if version > 0:
        data["version"] = max(LEDGER_VERSION, version)
    data["revision"] = _as_int(value.get("revision"))
    data["updated_at"] = max(0.0, _as_float(value.get("updated_at")))
    data["totals"] = _normalise_totals(value.get("totals"))
    entries = value.get("entries")
    if isinstance(entries, list):
        data["entries"] = [dict(item) for item in entries if isinstance(item, Mapping)]
    return data


class CostLedger:
    """Append-only JSON ledger shared by the bridge and its review UIs."""

    def __init__(
        self,
        path: Path,
        *,
        max_entries: int = MAX_COST_LEDGER_ENTRIES,
    ) -> None:
        self.path = Path(path)
        self.max_entries = max(1, int(max_entries))
        # The ledger is history, not a backup target: one atomic file is enough.
        self._store = JsonStore(
            self.path, empty_cost_ledger(), backup_count=0
        )
        self._lock = threading.RLock()
        self._data = self._safe_load()
        self._signature = self._store.signature()

    # ------------------------------------------------------------- persistence
    def _safe_load(self) -> dict[str, Any]:
        try:
            data = self._store.load()
        except StoreError as exc:
            logger.warning(
                "Не удалось прочитать журнал расходов аудитора %s: %s",
                self.path,
                exc,
            )
            return empty_cost_ledger()
        return _normalise_ledger(data)

    def _refresh(self) -> None:
        signature = self._store.signature()
        if signature == self._signature:
            return
        self._data = self._safe_load()
        self._signature = signature

    @staticmethod
    def _append(data: dict[str, Any], entry: Mapping[str, Any]) -> None:
        entries = data.setdefault("entries", [])
        entries.append(dict(entry))
        totals = data.setdefault("totals", _normalise_totals({}))
        totals["analyses"] = _as_int(totals.get("analyses")) + 1
        cost = entry.get("cost_usd")
        if cost is not None:
            totals["cost_usd"] = round(
                _as_float(totals.get("cost_usd")) + _as_float(cost), 9
            )
        for key in _ENTRY_NUMBER_KEYS:
            if entry.get(key) is not None:
                totals[key] = _as_int(totals.get(key)) + _as_int(entry.get(key))
        data["revision"] = _as_int(data.get("revision")) + 1
        recorded_at = _as_float(entry.get("recorded_at"), time.time())
        data["updated_at"] = recorded_at

    def _trim(self, data: dict[str, Any]) -> None:
        entries = data.get("entries")
        if not isinstance(entries, list):
            data["entries"] = []
        elif len(entries) > self.max_entries:
            del entries[: len(entries) - self.max_entries]

    def record(self, entry: Mapping[str, Any]) -> dict[str, Any]:
        """Append one analysis entry and persist it atomically."""

        stored = dict(entry)
        stored.setdefault("recorded_at", time.time())
        with self._lock:
            try:
                with self._store.locked():
                    data = self._safe_load()
                    self._append(data, stored)
                    self._trim(data)
                    self._store.save(data, backup=False)
                    self._data = data
                    self._signature = self._store.signature()
            except (OSError, StoreError, ValueError) as exc:
                # Keep the UI useful even when the data directory is read-only.
                logger.warning(
                    "Не удалось сохранить расходы аудитора: %s", exc
                )
                self._append(self._data, stored)
                self._trim(self._data)
        return stored

    # --------------------------------------------------------------- reporting
    def snapshot(
        self, limit: int = MAX_SNAPSHOT_COST_ENTRIES
    ) -> dict[str, Any]:
        size = max(1, int(limit))
        with self._lock:
            self._refresh()
            entries = self._data.get("entries", [])
            recent = [
                dict(item)
                for item in entries[-size:]
                if isinstance(item, Mapping)
            ]
            recent.reverse()
            return {
                "revision": _as_int(self._data.get("revision")),
                "updated_at": max(
                    0.0, _as_float(self._data.get("updated_at"))
                ),
                "totals": dict(
                    self._data.get("totals")
                    or _normalise_totals(None)
                ),
                "entries": recent,
            }

    def totals(self) -> dict[str, Any]:
        with self._lock:
            self._refresh()
            return dict(self._data.get("totals") or _normalise_totals(None))
