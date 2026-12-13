"""Terminal auditor for OPM permission reviews.

OPM opens this module in a new Windows Terminal tab next to the OpenCode tab.
The loopback port and GUI capability arrive through a short-lived handoff file,
so they do not appear in the process command line.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import queue
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    Input,
    Label,
    RichLog,
    Static,
    TextArea,
)

ENV_PORT = "OPM_AUDITOR_PORT"
ENV_GUI_TOKEN = "OPM_AUDITOR_GUI_TOKEN"

POLL_INTERVAL_SECONDS = 0.5
MAX_HANDOFF_BYTES = 8192
MAX_CONSECUTIVE_FAILURES = 8
EXIT_AFTER_DECISION_DELAY = 0.7
HELP_TEXT = (
    "↑/↓ выбор   A разрешить один раз   R отклонить   "
    "C добавить контекст   Q закрыть"
)


def _load_context_module() -> Any:
    """Import the sibling module even when OPM runs this file as a script."""

    try:
        from . import auditor_context as module
    except ImportError:
        path = Path(__file__).with_name("auditor_context.py")
        spec = importlib.util.spec_from_file_location("opm_auditor_context", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load {path}") from None
        module = importlib.util.module_from_spec(spec)
        # dataclasses resolve type hints through sys.modules[__module__], so a
        # module loaded by path must be registered before it is executed.
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(spec.name, None)
            raise
    return module


auditor_context = _load_context_module()
STATUS_TEXT = {
    "analysing": "Анализируется",
    "waiting": "Ожидает решения",
    "decision_sent": "Решение отправлено",
    "approved_once": "Разрешено один раз",
    "approved_always_in_opencode": "Разрешено в OpenCode",
    "rejected": "Отклонено",
    "resolved": "Завершено",
    "cancelled_on_opm_exit": "OPM завершён",
}
PENDING_STATUSES = frozenset({"analysing", "waiting"})


def _status_text(status: str) -> str:
    return STATUS_TEXT.get(status, status or "Неизвестно")


def _request_status_text(item: dict) -> str:
    text = _status_text(str(item.get("status", "")))
    if item.get("auto_decision") == "low_risk":
        text += " · авто"
    elif item.get("auto_decision") == "non_low_risk_timeout":
        text += " · авто-отказ"
    elif item.get("auto_reject_at") and item.get("status") == "waiting":
        text += " · таймер"
    return text


def _format_time(timestamp: object) -> str:
    try:
        return datetime.fromtimestamp(float(timestamp)).strftime("%H:%M:%S")
    except (OSError, OverflowError, TypeError, ValueError):
        return "--:--:--"


def _first_resource(item: dict) -> str:
    resources = item.get("resources", [])
    text = " | ".join(str(part) for part in resources)
    return text.replace("\r", " ").replace("\n", " ")[:240]


class AuditorClient:
    """Small authenticated client for the OPM loopback bridge."""

    def __init__(self, port: int, token: str, timeout: float = 2.0) -> None:
        self.base_url = f"http://127.0.0.1:{port}"
        self.token = token
        self.timeout = timeout

    def _request(
        self, method: str, path: str, payload: dict | None = None
    ) -> dict:
        data = (
            None
            if payload is None
            else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        )
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            headers={
                "X-OPM-GUI-Token": self.token,
                "Content-Type": "application/json",
                "Cache-Control": "no-store",
            },
            method=method,
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=self.timeout) as response:
            return json.loads(response.read(2 * 1024 * 1024).decode("utf-8"))

    def snapshot(self) -> dict:
        return self._request("GET", "/gui/requests")

    def ready(self) -> dict:
        return self._request("POST", "/gui/ready", {"ready": True})

    def stopped(self) -> dict:
        return self._request("POST", "/gui/stopped", {"stopped": True})

    def decision(self, key: str, decision: str) -> dict:
        return self._request(
            "POST", "/gui/decision", {"key": key, "decision": decision}
        )

    def context(
        self, key: str, note: str, files: list[dict[str, object]]
    ) -> dict:
        return self._request(
            "POST", "/gui/context", {"key": key, "note": note, "files": files}
        )


class ConfirmScreen(ModalScreen[bool]):
    """Explicit confirmation for approving a command without an analysis."""

    BINDINGS = [
        Binding("y", "yes", "Да"),
        Binding("n", "no", "Нет"),
        Binding("escape", "no", "", show=False),
    ]

    def __init__(self, message: str) -> None:
        super().__init__()
        self._message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Требуется подтверждение", id="dialog-title")
            yield Static(self._message, id="dialog-message", markup=False)
            yield Label(
                "Y / N или выберите кнопку. По умолчанию выбран отказ.",
                markup=False,
            )
            with Horizontal(id="buttons"):
                yield Button("Разрешить", variant="error", id="yes")
                yield Button("Отмена", variant="primary", id="no")

    def on_mount(self) -> None:
        self.query_one("#no", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


class ContextScreen(ModalScreen[dict | None]):
    """Attach files/notes and ask the auditor to analyse them again."""

    BINDINGS = [
        Binding("escape", "cancel", "Отмена", show=False),
        Binding("ctrl+s", "submit", "Повторить анализ", show=False),
    ]

    def __init__(self, base_directory: Path) -> None:
        super().__init__()
        self._base = base_directory
        self._files: list[Any] = []
        self._seen: set[str] = set()

    def compose(self) -> ComposeResult:
        with Vertical(id="context-dialog"):
            yield Label(
                "Дополнительный контекст для анализа", id="context-title"
            )
            yield Static(
                "Любой формат: текст, PDF, Office/ZIP, архивы, изображения "
                "(метаданные) и бинарники (hex + строки). Содержимое уходит "
                "в OpenRouter; известные секреты вырезаются автоматически. "
                f"Лимит: {auditor_context.MAX_CONTEXT_FILES} файлов, "
                f"{auditor_context.MAX_CONTEXT_TOTAL_BYTES // 1024} КиБ.",
                id="context-help",
                markup=False,
            )
            with Horizontal(id="context-add-row"):
                yield Input(
                    placeholder=r"Путь к файлу, например docs\spec.pdf",
                    id="context-path",
                )
                yield Button("Добавить", variant="primary", id="context-add")
            yield DataTable(
                id="context-files", cursor_type="row", zebra_stripes=True
            )
            yield RichLog(
                id="context-preview",
                markup=False,
                wrap=True,
                highlight=False,
            )
            yield Label(
                "Примечание или вставленный текст (необязательно):",
                id="context-note-label",
            )
            yield TextArea(id="context-note")
            yield Static("", id="context-error", markup=False)
            with Horizontal(id="context-buttons"):
                yield Button(
                    "Повторить анализ", variant="success", id="context-submit"
                )
                yield Button("Отмена", variant="primary", id="context-cancel")

    def on_mount(self) -> None:
        table = self.query_one("#context-files", DataTable)
        table.add_columns("Файл", "Размер", "Формат")
        self.query_one("#context-path", Input).focus()
        self._show_preview(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "context-path":
            event.stop()
            self._add_file()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "context-add":
            self._add_file()
        elif event.button.id == "context-submit":
            self._submit()
        elif event.button.id == "context-cancel":
            self.dismiss(None)

    def on_data_table_row_highlighted(
        self, event: DataTable.RowHighlighted
    ) -> None:
        if event.row_key is None:
            return
        index = event.cursor_row
        if 0 <= index < len(self._files):
            self._show_preview(self._files[index])

    def _set_error(self, message: str) -> None:
        self.query_one("#context-error", Static).update(message)

    def _add_file(self) -> None:
        field = self.query_one("#context-path", Input)
        raw = field.value.strip()
        if not raw:
            self._set_error("Укажите путь к файлу.")
            return
        if len(self._files) >= auditor_context.MAX_CONTEXT_FILES:
            self._set_error(
                f"Можно приложить не более "
                f"{auditor_context.MAX_CONTEXT_FILES} файлов."
            )
            return
        remaining = auditor_context.fit_remaining_bytes(self._files)
        if remaining <= 0:
            self._set_error("Достигнут общий лимит контекста.")
            return
        try:
            item = auditor_context.read_context_file(
                raw,
                base=self._base,
                byte_limit=min(
                    auditor_context.MAX_CONTEXT_FILE_BYTES, remaining
                ),
            )
        except auditor_context.ContextFileError as exc:
            self._set_error(str(exc))
            return
        identity = item.path.lower()
        if identity in self._seen:
            self._set_error("Этот файл уже добавлен.")
            return
        self._seen.add(identity)
        self._files.append(item)
        field.value = ""
        self._set_error("")
        self._rebuild_files()

    def _rebuild_files(self) -> None:
        table = self.query_one("#context-files", DataTable)
        table.clear(columns=False)
        for item in self._files:
            kind = item.format
            if item.binary:
                kind += ", бинарный"
            if item.truncated:
                kind += ", обрезан"
            table.add_row(item.path, f"{item.size_bytes} Б", kind)
        if self._files:
            table.move_cursor(row=len(self._files) - 1)
            self._show_preview(self._files[-1])

    def _show_preview(self, item: Any | None) -> None:
        log = self.query_one("#context-preview", RichLog)
        log.clear()
        if item is None:
            log.write(
                "Добавьте файл, чтобы увидеть, что именно получит аудитор."
            )
            return
        log.write(f"{item.path}  [{item.format}]")
        log.write(item.content or "(пустое содержимое)")

    def _submit(self) -> None:
        note = self.query_one("#context-note", TextArea).text.strip()
        if not self._files and not note:
            self._set_error("Добавьте файл или примечание.")
            return
        payload = {
            "note": note,
            "files": [item.to_payload() for item in self._files],
        }
        self.dismiss(payload)

    def action_submit(self) -> None:
        self._submit()

    def action_cancel(self) -> None:
        self.dismiss(None)


class AuditorApp(App[None]):
    """Live permission queue and analysis viewer running inside a terminal."""

    TITLE = "OPM — аудит команд"
    CSS = """
    Screen {
        layout: vertical;
    }

    #connection {
        height: 1;
        padding: 0 1;
        background: $panel;
    }

    #body {
        height: 1fr;
    }

    #requests {
        width: 38%;
        border: round $accent;
    }

    #details-pane {
        width: 62%;
        padding-left: 1;
    }

    #meta {
        height: auto;
        padding: 0 1;
    }

    #details {
        height: 1fr;
        border: round $accent;
        padding: 0 1;
    }

    #help {
        height: 1;
        padding: 0 1;
        background: $panel;
    }

    ConfirmScreen {
        align: center middle;
    }

    ContextScreen {
        align: center middle;
    }

    #dialog {
        width: 74;
        height: auto;
        padding: 1 2;
        background: $surface;
        border: thick $warning;
    }

    #dialog-title {
        text-style: bold;
        padding-bottom: 1;
    }

    #dialog-message {
        height: auto;
        padding-bottom: 1;
    }

    #buttons {
        height: auto;
        align: right middle;
        padding-top: 1;
    }

    #buttons Button {
        margin-left: 1;
    }

    #context-dialog {
        width: 100;
        height: 90%;
        padding: 1 2;
        background: $surface;
        border: thick $warning;
    }

    #context-title {
        text-style: bold;
        padding-bottom: 1;
    }

    #context-help {
        height: auto;
        padding-bottom: 1;
    }

    #context-add-row {
        height: 3;
    }

    #context-add-row Input {
        width: 1fr;
    }

    #context-files {
        height: 1fr;
        border: round $accent;
    }

    #context-preview {
        height: 8;
        border: round $accent;
        padding: 0 1;
    }

    #context-note-label {
        padding-top: 1;
    }

    #context-note {
        height: 6;
    }

    #context-error {
        color: $error;
        height: auto;
    }

    #context-buttons {
        height: 3;
        align: right middle;
    }

    #context-buttons Button {
        margin-left: 1;
    }
    """

    BINDINGS = [
        Binding("a", "allow", "Разрешить"),
        Binding("r", "reject", "Отклонить"),
        Binding("c", "context", "Контекст"),
        Binding("q", "quit", "Закрыть"),
    ]

    def __init__(self, client: AuditorClient) -> None:
        super().__init__()
        self._client = client
        self._items: dict[str, dict] = {}
        self._row_keys: list[str] = []
        self._selected_key: str | None = None
        self._shown_key: str | None = None
        self._shown_revision = -1
        self._revision = -1
        self._rendering = False
        self._exiting = False
        self._queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None

    # ------------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        yield Static("Связь с OPM…", id="connection", markup=False)
        with Horizontal(id="body"):
            yield DataTable(id="requests", cursor_type="row", zebra_stripes=True)
            with Vertical(id="details-pane"):
                yield Static("", id="meta", markup=False)
                yield RichLog(
                    id="details", markup=False, wrap=True, highlight=False
                )
        yield Static(HELP_TEXT, id="help", markup=False)

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("Время", "Состояние", "Команда")
        table.focus()
        self._worker = threading.Thread(
            target=self._poll_loop,
            name="opm-auditor-cli-poll",
            daemon=True,
        )
        self._worker.start()
        self.set_interval(0.25, self._drain_queue)

    def on_unmount(self) -> None:
        self._stop.set()
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=1)

    # ----------------------------------------------------------------- polling
    def _poll_loop(self) -> None:
        failures = 0
        try:
            self._client.ready()
        except Exception:
            pass
        while not self._stop.is_set():
            try:
                snapshot = self._client.snapshot()
            except Exception:
                failures += 1
                self._queue.put(("lost", failures))
                if failures >= MAX_CONSECUTIVE_FAILURES:
                    self._queue.put(("exit", None))
                    return
            else:
                failures = 0
                self._queue.put(("snapshot", snapshot))
                if snapshot.get("shutdown"):
                    try:
                        self._client.stopped()
                    except Exception:
                        pass
                    self._queue.put(("exit", None))
                    return
            self._stop.wait(POLL_INTERVAL_SECONDS)

    def _drain_queue(self) -> None:
        while True:
            try:
                kind, payload = self._queue.get_nowait()
            except queue.Empty:
                return
            if kind == "snapshot" and isinstance(payload, dict):
                self._apply_snapshot(payload)
            elif kind == "lost" and isinstance(payload, int):
                self._show_connection_lost(payload)
            elif kind == "context_result" and isinstance(payload, tuple):
                accepted, message = payload
                self.notify(
                    str(message),
                    severity="information" if accepted else "error",
                    timeout=4,
                )
            elif kind == "exit":
                self._finish()

    def _show_connection_lost(self, failures: int) -> None:
        self.query_one("#connection", Static).update(
            "Связь с OPM потеряна. Вкладка закроется, если OPM не вернётся "
            f"(попытка {failures}/{MAX_CONSECUTIVE_FAILURES})."
        )

    # --------------------------------------------------------------- rendering
    def _apply_snapshot(self, snapshot: dict) -> None:
        key_available = bool(snapshot.get("key_available"))
        model = str(snapshot.get("model", "—"))
        reasoning = str(snapshot.get("reasoning", "") or "")
        suffix = f" [reasoning: {reasoning}]" if reasoning else ""
        cost = snapshot.get("cost")
        totals = cost.get("totals") if isinstance(cost, dict) else None
        checks = totals.get("analyses") if isinstance(totals, dict) else None
        checks_text = f" · проверок: {checks}" if isinstance(checks, int) else ""
        if key_available:
            connection = (
                f"OpenRouter: {model}{suffix}{checks_text}   OPM: подключено"
            )
        else:
            connection = (
                f"OpenRouter: ключ недоступен{checks_text}   OPM: подключено"
            )
        self.query_one("#connection", Static).update(connection)

        previous_items = self._items
        items = [
            item
            for item in snapshot.get("requests", [])
            if isinstance(item, dict) and item.get("key")
        ]
        new_pending = [
            item
            for item in items
            if item["key"] not in previous_items
            and item.get("status") in PENDING_STATUSES
        ]
        self._items = {str(item["key"]): item for item in items}

        revision = int(snapshot.get("revision", 0) or 0)
        if revision != self._revision:
            self._revision = revision
            self._rebuild_table()

        if new_pending:
            self._select_key(str(new_pending[-1]["key"]))
        elif self._selected_key not in self._items:
            if self._row_keys:
                self._select_key(self._row_keys[-1])
            else:
                self._selected_key = None
                self._show_empty()
        else:
            self._show_item(self._selected_key)

    def _rebuild_table(self) -> None:
        table = self.query_one(DataTable)
        selected = self._selected_key
        self._rendering = True
        try:
            table.clear(columns=False)
            self._row_keys = []
            for key, item in self._items.items():
                table.add_row(
                    _format_time(item.get("created_at", 0)),
                    _request_status_text(item),
                    _first_resource(item),
                    key=key,
                )
                self._row_keys.append(key)
            if selected in self._row_keys:
                table.move_cursor(row=self._row_keys.index(selected))
            elif self._row_keys:
                table.move_cursor(row=len(self._row_keys) - 1)
        finally:
            self._rendering = False

    def on_data_table_row_highlighted(
        self, event: DataTable.RowHighlighted
    ) -> None:
        if self._rendering or event.row_key is None:
            return
        key = str(event.row_key.value)
        if key in self._items:
            self._selected_key = key
            self._show_item(key)

    def _select_key(self, key: str) -> None:
        if key not in self._items:
            return
        self._selected_key = key
        if key in self._row_keys:
            self.query_one(DataTable).move_cursor(row=self._row_keys.index(key))
        self._show_item(key)

    def _show_item(self, key: str) -> None:
        if key == self._shown_key and self._revision == self._shown_revision:
            return
        item = self._items.get(key)
        if item is None:
            self._show_empty()
            return
        self._shown_key = key
        self._shown_revision = self._revision
        status = str(item.get("status", ""))
        status_text = _status_text(status)
        if item.get("auto_decision") == "low_risk":
            status_text += " (авто: низкий риск)"
        elif item.get("auto_decision") == "non_low_risk_timeout":
            status_text += " (авто: отказ по таймеру)"
        elif item.get("auto_reject_at") and status == "waiting":
            status_text += (
                f" (авто-отказ в {_format_time(item.get('auto_reject_at'))})"
            )
        meta = "\n".join(
            (
                f"Действие: {item.get('action', 'unknown')}",
                f"Рабочий каталог: {item.get('directory', '—')}",
                f"Состояние: {status_text}",
            )
        )
        self.query_one("#meta", Static).update(meta)
        details = self.query_one(RichLog)
        details.clear()
        details.write(self._format_details(item, status))

    def _show_empty(self) -> None:
        self._shown_key = None
        self._shown_revision = self._revision
        self.query_one("#meta", Static).update(
            "Запросов на разрешение нет."
        )
        details = self.query_one(RichLog)
        details.clear()
        details.write(
            "Аудитор ждёт запрос от OpenCode.\n\n"
            "Когда OpenCode попросит разрешение на shell-команду, она появится "
            "здесь вместе с независимым анализом OpenRouter."
        )

    @staticmethod
    def _format_details(item: dict, status: str) -> str:
        resources = item.get("resources", [])
        command = "\n\n".join(str(value) for value in resources)
        if not command:
            command = "OpenCode не передал текст команды."
        if item.get("error"):
            command += "\n\nОшибка передачи: " + str(item["error"])

        analysis = str(item.get("analysis", ""))
        analysis_error = str(item.get("analysis_error", ""))
        if analysis:
            analysis_view = analysis
        elif analysis_error:
            analysis_view = (
                "Анализ не получен. Команда остаётся заблокированной до решения "
                "пользователя.\n\n"
                + analysis_error
                + "\n\nМожно отклонить запрос или явно разрешить его без анализа."
            )
        elif status == "analysing":
            analysis_view = "Аудитор анализирует команду и найденные скрипты…"
        else:
            analysis_view = "Анализ отсутствует."

        scripts = item.get("scripts", [])
        if scripts:
            script_lines = []
            for script in scripts:
                script_lines.append(
                    f"Файл: {script.get('path', '—')}\n"
                    f"Статус: {script.get('status', '—')}\n"
                    f"Размер: {script.get('size_bytes', 0)} байт\n"
                    f"SHA-256 (redacted text): {script.get('sha256') or '—'}"
                )
            scripts_view = "\n\n".join(script_lines)
        else:
            scripts_view = (
                "В команде не обнаружены явные пути к локальным скриптам.\n"
                "Это не доказывает отсутствие динамического кода или запуска "
                "через псевдонимы."
            )

        referenced = item.get("referenced_files", [])
        if referenced:
            referenced_lines = []
            for file in referenced:
                kind = str(file.get("format", "unknown"))
                if file.get("binary"):
                    kind += ", бинарный"
                referenced_lines.append(
                    f"Файл: {file.get('path', '—')}\n"
                    f"Формат: {kind}\n"
                    f"Статус: {file.get('status', '—')}\n"
                    f"Размер: {file.get('size_bytes', 0)} байт"
                )
                preview = str(file.get("preview") or "")
                if preview:
                    referenced_lines.append(
                        "--- начало содержимого ---\n" + preview[:900]
                    )
            referenced_view = "\n\n".join(referenced_lines)
        else:
            referenced_view = (
                "Команда не ссылается на существующие файлы внутри проекта "
                "или они не были прочитаны."
            )

        context = item.get("context") or {}
        note = str(context.get("note", "")).strip()
        context_files = context.get("files", [])
        if note or context_files:
            context_lines = []
            if note:
                context_lines.append("Примечание:\n" + note)
            for file in context_files:
                kind = str(file.get("format", "unknown"))
                if file.get("binary"):
                    kind += ", бинарный"
                context_lines.append(
                    f"Файл: {file.get('path', '—')}\n"
                    f"Формат: {kind}\n"
                    f"Размер: {file.get('size_bytes', 0)} байт"
                )
                preview = str(file.get("preview") or "")
                if preview:
                    context_lines.append(
                        "--- начало содержимого ---\n" + preview[:900]
                    )
            context_view = "\n\n".join(context_lines)
        else:
            context_view = (
                "Пользовательский контекст не добавлен. Нажмите C, чтобы "
                "приложить файлы или примечание."
            )

        return (
            "=== КОМАНДА ===\n"
            + command
            + "\n\n=== АНАЛИЗ АУДИТОРА ===\n"
            + analysis_view
            + "\n\n=== АВТОМАТИЧЕСКИ ПРОЧИТАННЫЕ ФАЙЛЫ ===\n"
            + referenced_view
            + "\n\n=== ДОПОЛНИТЕЛЬНЫЙ КОНТЕКСТ ===\n"
            + context_view
            + "\n\n=== СКРИПТЫ И ОГРАНИЧЕНИЯ ===\n"
            + scripts_view
            + "\n\nАудитор не исполняет команды и не принимает решение вместо "
            "пользователя."
        )

    # ----------------------------------------------------------------- actions
    def _current_item(self) -> tuple[str, dict] | None:
        if self._selected_key is None:
            return None
        item = self._items.get(self._selected_key)
        if item is None:
            return None
        return self._selected_key, item

    def action_context(self) -> None:
        current = self._current_item()
        if current is None:
            self.notify("Нет выбранного запроса.", severity="warning")
            return
        key, item = current
        if item.get("status") not in PENDING_STATUSES:
            self.notify(
                "Этот запрос уже не ожидает решения.", severity="warning"
            )
            return
        base = Path(str(item.get("directory") or ""))
        if not base.is_dir():
            base = Path.cwd()
        self.push_screen(
            ContextScreen(base),
            callback=lambda result: self._context_result(key, result),
        )

    def _context_result(self, key: str, result: dict | None) -> None:
        if not isinstance(result, dict):
            return
        thread = threading.Thread(
            target=self._send_context,
            args=(key, result),
            name="opm-auditor-context-send",
            daemon=True,
        )
        thread.start()

    def _send_context(self, key: str, payload: dict) -> None:
        try:
            response = self._client.context(
                key,
                str(payload.get("note", "")),
                payload.get("files", []),
            )
        except (OSError, urllib.error.URLError, json.JSONDecodeError):
            self._queue.put(
                (
                    "context_result",
                    (False, "Не удалось отправить контекст OPM."),
                )
            )
            return
        if response.get("accepted"):
            self._queue.put(
                (
                    "context_result",
                    (True, "Контекст отправлен. Анализ обновляется…"),
                )
            )
        else:
            self._queue.put(
                (
                    "context_result",
                    (False, "Запрос уже не ожидает решения."),
                )
            )

    def action_allow(self) -> None:
        current = self._current_item()
        if current is None:
            self.notify("Нет выбранного запроса.", severity="warning")
            return
        key, item = current
        status = str(item.get("status", ""))
        if status == "analysing":
            self.notify(
                "Анализ ещё идёт. Дождитесь его завершения или отклоните запрос.",
                severity="warning",
            )
            return
        if status != "waiting":
            self.notify("Этот запрос уже не ожидает решения.", severity="warning")
            return
        if not item.get("analysis") or item.get("analysis_error"):
            self.push_screen(
                ConfirmScreen(
                    "Независимый анализатор не завершил проверку. "
                    "Разрешить команду без анализа?"
                ),
                lambda confirmed: self._confirmed(confirmed, key),
            )
            return
        self._send_decision(key, "once")

    def _confirmed(self, confirmed: bool | None, key: str) -> None:
        if confirmed:
            self._send_decision(key, "once")

    def action_reject(self) -> None:
        current = self._current_item()
        if current is None:
            self.notify("Нет выбранного запроса.", severity="warning")
            return
        key, item = current
        if item.get("status") not in PENDING_STATUSES:
            self.notify("Этот запрос уже не ожидает решения.", severity="warning")
            return
        self._send_decision(key, "reject")

    def _send_decision(self, key: str, decision: str) -> None:
        try:
            result = self._client.decision(key, decision)
        except (OSError, urllib.error.URLError, json.JSONDecodeError):
            self.notify(
                "Не удалось передать решение OPM. Запрос остаётся ожидающим "
                "в OpenCode.",
                severity="error",
            )
            return
        if not result.get("accepted"):
            self.notify(
                "Этот запрос уже обработан или больше не ожидает решения.",
                severity="warning",
            )
            return
        text = "Разрешено один раз." if decision == "once" else "Отклонено."
        self.notify(text, severity="information", timeout=3)
        others_pending = any(
            other_key != key and item.get("status") in PENDING_STATUSES
            for other_key, item in self._items.items()
        )
        if not others_pending:
            self.set_timer(EXIT_AFTER_DECISION_DELAY, self._finish)

    def action_quit(self) -> None:
        self._finish()

    def _finish(self) -> None:
        if self._exiting:
            return
        self._exiting = True
        self._stop.set()
        try:
            self._client.stopped()
        except Exception:
            pass
        self.exit()


def _configure_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        kernel32.SetConsoleOutputCP(65001)
        kernel32.SetConsoleCP(65001)
    except Exception:
        pass


def _read_handoff(path: Path) -> tuple[int, str]:
    try:
        if path.stat().st_size > MAX_HANDOFF_BYTES:
            raise ValueError("handoff file is too large")
        data = json.loads(path.read_text(encoding="utf-8"))
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    if not isinstance(data, dict):
        raise ValueError("handoff data is not an object")
    port = int(data.get("port", 0))
    token = str(data.get("token", ""))
    if not 1 <= port <= 65535 or not token:
        raise ValueError("handoff data is incomplete")
    return port, token


def _connection_settings(args: argparse.Namespace) -> tuple[int, str]:
    if args.handoff:
        return _read_handoff(Path(args.handoff))
    port = int(args.port or os.environ.get(ENV_PORT, "0") or 0)
    token = str(args.token or os.environ.get(ENV_GUI_TOKEN, ""))
    if not 1 <= port <= 65535 or not token:
        raise ValueError("missing auditor connection settings")
    return port, token


def main(argv: Sequence[str] | None = None) -> int:
    _configure_utf8()
    parser = argparse.ArgumentParser(
        description="OPM auditor terminal UI (opened by OPM)."
    )
    parser.add_argument("--handoff", metavar="PATH")
    parser.add_argument("--port", type=int)
    parser.add_argument("--token")
    args = parser.parse_args(argv)
    try:
        port, token = _connection_settings(args)
    except (OSError, ValueError):
        print(
            "OPM: не удалось получить параметры подключения аудитора.",
            file=sys.stderr,
        )
        return 2
    client = AuditorClient(port, token)
    try:
        AuditorApp(client).run()
    finally:
        try:
            client.stopped()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
