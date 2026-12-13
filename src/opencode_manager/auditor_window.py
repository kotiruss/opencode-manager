"""Detached Tkinter window for OPM permission reviews."""

from __future__ import annotations

import hashlib
import json
import os
import tkinter as tk
import urllib.error
import urllib.request
from datetime import datetime
from tkinter import BOTH, END, LEFT, RIGHT, VERTICAL, X, Y, messagebox, ttk

from .auditor import ENV_GUI_TOKEN, ENV_PORT

POLL_INTERVAL_MS = 500


def _status_text(status: str) -> str:
    return {
        "analysing": "Анализируется",
        "waiting": "Ожидает решения",
        "decision_sent": "Решение отправлено",
        "approved_once": "Разрешено один раз",
        "approved_always_in_opencode": "Разрешено в OpenCode",
        "rejected": "Отклонено",
        "resolved": "Завершено",
        "cancelled_on_opm_exit": "OPM завершён",
    }.get(status, status or "Неизвестно")


def _request_status_text(item: dict) -> str:
    text = _status_text(str(item.get("status", "")))
    if item.get("auto_decision") == "low_risk":
        text += " · авто"
    elif item.get("auto_decision") == "non_low_risk_timeout":
        text += " · авто-отказ"
    elif item.get("auto_reject_at") and item.get("status") == "waiting":
        text += " · таймер"
    return text


def _format_time(timestamp: float) -> str:
    try:
        return datetime.fromtimestamp(timestamp).strftime("%H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return "--:--:--"


class AuditorWindow:
    def __init__(self) -> None:
        self.port = int(os.environ.get(ENV_PORT, "0") or 0)
        self.token = os.environ.get(ENV_GUI_TOKEN, "")
        if not (1 <= self.port <= 65535 and self.token):
            raise RuntimeError("Invalid OPM auditor window connection")
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.revision = -1
        self.requests: dict[str, dict] = {}
        self.tree_ids: dict[str, str] = {}
        self._selected_key: str | None = None
        self._ready_sent = False
        self.root = tk.Tk()
        self.root.title("OPM — аудит команд OpenCode")
        self.root.geometry("1220x820")
        self.root.minsize(900, 600)
        # Closing the window hides it instead of abandoning a pending ASK.
        # A new command restores the window automatically.
        self.root.protocol("WM_DELETE_WINDOW", self._minimize)
        self._build_ui()
        self.root.withdraw()
        self.root.after(150, self._poll)

    def _build_ui(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        style.configure("Header.TLabel", font=("Segoe UI", 12, "bold"))
        style.configure("Small.TLabel", foreground="#555555")

        top = ttk.Frame(self.root, padding=(12, 10))
        top.pack(fill=X)
        ttk.Label(
            top,
            text="Проверка команд перед выполнением",
            style="Header.TLabel",
        ).pack(side=LEFT)
        self.connection_label = ttk.Label(
            top, text="Связь с OPM…", style="Small.TLabel"
        )
        self.connection_label.pack(side=RIGHT)

        body = ttk.Panedwindow(self.root, orient=tk.HORIZONTAL)
        body.pack(fill=BOTH, expand=True, padx=10, pady=(0, 10))

        left = ttk.Frame(body, padding=(0, 0, 8, 0))
        right = ttk.Frame(body, padding=(8, 0, 0, 0))
        body.add(left, weight=2)
        body.add(right, weight=5)

        ttk.Label(
            left, text="Запросы разрешений", style="Header.TLabel"
        ).pack(anchor="w", pady=(0, 6))
        columns = ("time", "status", "command")
        self.tree = ttk.Treeview(
            left, columns=columns, show="headings", selectmode="browse"
        )
        self.tree.heading("time", text="Время")
        self.tree.heading("status", text="Состояние")
        self.tree.heading("command", text="Команда")
        self.tree.column("time", width=70, minwidth=65, stretch=False)
        self.tree.column("status", width=145, minwidth=120, stretch=False)
        self.tree.column("command", width=260, minwidth=150, stretch=True)
        yscroll = ttk.Scrollbar(left, orient=VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.pack(side=LEFT, fill=BOTH, expand=True)
        yscroll.pack(side=RIGHT, fill=Y)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        ttk.Label(
            right, text="Выбранный запрос", style="Header.TLabel"
        ).pack(anchor="w", pady=(0, 6))
        meta = ttk.Frame(right)
        meta.pack(fill=X, pady=(0, 6))
        self.action_var = tk.StringVar(value="Действие: —")
        self.directory_var = tk.StringVar(value="Рабочий каталог: —")
        self.status_var = tk.StringVar(value="Состояние: —")
        ttk.Label(meta, textvariable=self.action_var).pack(anchor="w")
        ttk.Label(
            meta, textvariable=self.directory_var, wraplength=760
        ).pack(anchor="w")
        ttk.Label(meta, textvariable=self.status_var).pack(anchor="w")

        notebook = ttk.Notebook(right)
        notebook.pack(fill=BOTH, expand=True)
        command_frame = ttk.Frame(notebook, padding=6)
        analysis_frame = ttk.Frame(notebook, padding=6)
        scripts_frame = ttk.Frame(notebook, padding=6)
        notebook.add(command_frame, text="Команда")
        notebook.add(analysis_frame, text="Анализ аудитора")
        notebook.add(scripts_frame, text="Скрипты и ограничения")
        self.command_text = self._make_text(command_frame)
        self.analysis_text = self._make_text(analysis_frame)
        self.scripts_text = self._make_text(scripts_frame)

        bottom = ttk.Frame(right, padding=(0, 10, 0, 0))
        bottom.pack(fill=X)
        self.allow_button = ttk.Button(
            bottom,
            text="Разрешить один раз",
            command=self._allow_once,
            state="disabled",
        )
        self.reject_button = ttk.Button(
            bottom, text="Отклонить", command=self._reject, state="disabled"
        )
        self.allow_button.pack(side=LEFT)
        self.reject_button.pack(side=LEFT, padx=(8, 0))
        ttk.Label(
            bottom,
            text=(
                "Аудитор не исполняет команды и не принимает решение "
                "вместо пользователя."
            ),
            style="Small.TLabel",
        ).pack(side=RIGHT)

    @staticmethod
    def _make_text(parent: ttk.Frame) -> tk.Text:
        frame = ttk.Frame(parent)
        frame.pack(fill=BOTH, expand=True)
        widget = tk.Text(
            frame, wrap="word", undo=False, font=("Consolas", 10), padx=8, pady=8
        )
        scroll = ttk.Scrollbar(frame, orient=VERTICAL, command=widget.yview)
        widget.configure(yscrollcommand=scroll.set)
        widget.pack(side=LEFT, fill=BOTH, expand=True)
        scroll.pack(side=RIGHT, fill=Y)
        widget.configure(state="disabled")
        return widget

    @staticmethod
    def _set_text(widget: tk.Text, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", END)
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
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
        with opener.open(request, timeout=2.0) as response:
            return json.loads(response.read(2 * 1024 * 1024).decode("utf-8"))

    def _poll(self) -> None:
        try:
            snapshot = self._request("GET", "/gui/requests")
            if not self._ready_sent:
                self._request("POST", "/gui/ready", {"ready": True})
                self._ready_sent = True
            cost = snapshot.get("cost")
            totals = cost.get("totals") if isinstance(cost, dict) else None
            checks = totals.get("analyses") if isinstance(totals, dict) else None
            checks_text = (
                f" · проверок: {checks}" if isinstance(checks, int) else ""
            )
            self.connection_label.configure(
                text=(
                    f"OpenRouter: {snapshot.get('model', '—')}{checks_text}"
                    if snapshot.get("key_available")
                    else f"OpenRouter: ключ недоступен{checks_text}"
                )
            )
            self._apply_snapshot(snapshot)
            if snapshot.get("shutdown"):
                self.root.destroy()
                return
        except (OSError, urllib.error.URLError, json.JSONDecodeError, tk.TclError):
            self.connection_label.configure(text="Связь с OPM потеряна")
            try:
                state = self._request("GET", "/gui/state")
                if state.get("shutdown"):
                    self.root.destroy()
                    return
            except Exception:
                pass
        self.root.after(POLL_INTERVAL_MS, self._poll)

    def _apply_snapshot(self, snapshot: dict) -> None:
        requests = snapshot.get("requests", [])
        previous_keys = set(self.requests)
        self.requests = {
            item["key"]: item
            for item in requests
            if isinstance(item, dict) and item.get("key")
        }
        selected = self._selected_key
        new_pending = [
            item
            for item in requests
            if isinstance(item, dict)
            and item.get("key") not in previous_keys
            and item.get("status") in {"analysing", "waiting"}
        ]
        active_keys = set(self.requests)
        for stale_key in set(self.tree_ids) - active_keys:
            stale_iid = self.tree_ids.pop(stale_key)
            if self.tree.exists(stale_iid):
                self.tree.delete(stale_iid)

        for key, item in self.requests.items():
            iid = self.tree_ids.get(key)
            if iid is None:
                iid = hashlib.sha1(key.encode("utf-8")).hexdigest()
                self.tree_ids[key] = iid
                self.tree.insert("", END, iid=iid, values=(
                    _format_time(float(item.get("created_at", 0))),
                    _request_status_text(item),
                    self._first_resource(item),
                ))
            else:
                if self.tree.exists(iid):
                    self.tree.item(iid, values=(
                        _format_time(float(item.get("created_at", 0))),
                        _request_status_text(item),
                        self._first_resource(item),
                    ))
        # Keep each ASK as a separate row and focus the newest pending command.
        if new_pending:
            self._select_key(new_pending[-1]["key"])
            try:
                self.root.deiconify()
                self.root.lift()
                self.root.attributes("-topmost", True)
                self.root.after(350, lambda: self.root.attributes("-topmost", False))
            except tk.TclError:
                pass
        elif selected and selected in self.requests:
            self._show_request(selected)
        elif self._selected_key is None and requests:
            self._select_key(requests[-1].get("key", ""))
        elif self._selected_key not in self.requests:
            self._selected_key = None

    @staticmethod
    def _first_resource(item: dict) -> str:
        resources = item.get("resources", [])
        text = " | ".join(str(part) for part in resources)
        return text.replace("\r", " ").replace("\n", " ")[:240]

    def _on_select(self, _event: object) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        iid = selection[0]
        for key, mapped_iid in self.tree_ids.items():
            if mapped_iid == iid:
                self._select_key(key)
                return

    def _select_key(self, key: str) -> None:
        if key not in self.requests:
            return
        self._selected_key = key
        iid = self.tree_ids.get(key)
        if iid and self.tree.exists(iid):
            self.tree.selection_set(iid)
            self.tree.see(iid)
        self._show_request(key)

    def _show_request(self, key: str) -> None:
        item = self.requests.get(key)
        if not item:
            return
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
        self.action_var.set(f"Действие: {item.get('action', 'unknown')}")
        self.directory_var.set(f"Рабочий каталог: {item.get('directory', '—')}")
        self.status_var.set(f"Состояние: {status_text}")

        resources = item.get("resources", [])
        command_view = "\n\n".join(str(value) for value in resources)
        if not command_view:
            command_view = "OpenCode не передал текст команды."
        if item.get("error"):
            command_view += "\n\nОшибка передачи: " + str(item["error"])
        self._set_text(self.command_text, command_view)

        analysis = str(item.get("analysis", ""))
        analysis_error = str(item.get("analysis_error", ""))
        if analysis:
            analysis_view = analysis
        elif analysis_error:
            analysis_view = (
                "Анализ не получен. Команда остаётся заблокированной "
                "до решения пользователя.\n\n"
                + analysis_error
                + "\n\nМожно отклонить запрос или явно разрешить его без анализа."
            )
        elif status == "analysing":
            analysis_view = "Аудитор анализирует команду и найденные локальные скрипты…"
        else:
            analysis_view = "Анализ отсутствует."
        self._set_text(self.analysis_text, analysis_view)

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
                "Это не доказывает отсутствие динамического кода или "
                "запуска через псевдонимы."
            )
        self._set_text(self.scripts_text, scripts_view)

        pending = status in {"analysing", "waiting"}
        self.reject_button.configure(state="normal" if pending else "disabled")
        # A failed/missing AI review must not silently approve anything, but
        # the user may deliberately override it after an explicit warning.
        allow_ready = status == "waiting"
        self.allow_button.configure(state="normal" if allow_ready else "disabled")

    def _send_decision(self, decision: str) -> None:
        key = self._selected_key
        if not key:
            return
        try:
            result = self._request(
                "POST", "/gui/decision", {"key": key, "decision": decision}
            )
            if not result.get("accepted"):
                messagebox.showwarning(
                    "OPM",
                    "Этот запрос уже обработан или больше не ожидает решения.",
                )
                return
            self._poll_once()
        except Exception:
            messagebox.showerror(
                "OPM",
                "Не удалось передать решение OPM. "
                "Запрос остаётся ожидающим в OpenCode.",
            )

    def _poll_once(self) -> None:
        try:
            snapshot = self._request("GET", "/gui/requests")
            self._apply_snapshot(snapshot)
        except Exception:
            pass

    def _allow_once(self) -> None:
        key = self._selected_key
        item = self.requests.get(key or "")
        if not item:
            return
        if item.get("analysis_error") or not item.get("analysis"):
            if not messagebox.askyesno(
                "Анализ отсутствует",
                "Независимый анализатор не завершил проверку. "
                "Разрешить команду без анализа?",
                icon="warning",
            ):
                return
        self._send_decision("once")

    def _reject(self) -> None:
        self._send_decision("reject")

    def _minimize(self) -> None:
        self.root.iconify()

    def run(self) -> None:
        self.root.mainloop()


def main() -> int:
    try:
        AuditorWindow().run()
        return 0
    except Exception:
        # Do not log request data, tokens, or the OpenRouter credential.
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
