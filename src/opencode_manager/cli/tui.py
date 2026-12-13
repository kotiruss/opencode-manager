"""Textual TUI for the opencode project manager."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from rich.text import Text
from textual import events
from textual.app import App as TextualApp
from textual.app import ComposeResult, SuspendNotSupported
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    Header,
    Input,
    Label,
    Static,
    TextArea,
)

from ..launcher import LaunchError, OpencodeNotFoundError, launch_opencode
from ..services.projects import (
    Project,
    ProjectExistsError,
    ProjectService,
    format_last_used,
)
from ..services.validator import (
    ValidationError,
    validate_project_name,
    validate_project_path,
)
from ..storage.json_store import StoreError
from .console import Console
from .folder_picker import FolderPickerError, pick_folder
from .keys import normalize_hotkey
from .model import (
    SORT_LABELS,
    MenuState,
    next_sort_mode,
    parse_opencode_args,
    visible_projects,
)

HOTKEY_ADD = "a"
HOTKEY_EDIT = "e"
HOTKEY_DELETE = "d"
HOTKEY_SORT = "s"
HOTKEY_SEARCH = "slash"
HOTKEY_QUIT = "0"
HOTKEY_RESET = "escape"

HELP_TEXT = (
    "A добавить  E изменить  D удалить  / поиск  S сортировка  "
    "Enter / двойной клик запуск  1-9 запуск  0 выход"
)

DIALOG_NEXT_KEYS = frozenset({"right", "down"})
DIALOG_PREVIOUS_KEYS = frozenset({"left", "up"})


class _ArrowButtonDialog:
    """Mixin: arrow keys move focus between the buttons of a dialog."""

    async def on_key(self, event: events.Key) -> None:
        if event.key in DIALOG_NEXT_KEYS:
            step = 1
        elif event.key in DIALOG_PREVIOUS_KEYS:
            step = -1
        else:
            return
        if not isinstance(self.focused, Button):
            return
        buttons = list(self.query("#buttons Button"))
        if len(buttons) < 2 or self.focused not in buttons:
            return
        index = (buttons.index(self.focused) + step) % len(buttons)
        buttons[index].focus()
        event.prevent_default()
        event.stop()


def _default_name(path: Path) -> str:
    return path.name or str(path).rstrip("\\/") or "project"


def _cell(value: str) -> Text:
    """Plain text cell: project names may contain markup-like characters."""

    return Text(value, no_wrap=True)


class ProjectTable(DataTable):
    """Project list that also activates a project on double click."""

    class RowActivated(Message):
        """Posted when the user double-clicks a project row."""

        def __init__(self, row_key: str) -> None:
            super().__init__()
            self.row_key = row_key

    async def _on_click(self, event: events.Click) -> None:
        # Textual 8.2.8 stops click events inside ``DataTable._on_click``, so
        # the double click is detected here, after the table updates its cursor.
        await super()._on_click(event)
        if event.chain != 2:
            return
        row_index = event.style.meta.get("row")
        if not isinstance(row_index, int) or not 0 <= row_index < self.row_count:
            return
        row_key = self.ordered_rows[row_index].key
        self.post_message(self.RowActivated(str(row_key.value)))


class ProjectFormScreen(
    _ArrowButtonDialog,
    ModalScreen[tuple[Path, str, list[str]] | None],
):
    """Add or edit a project."""

    BINDINGS = [
        Binding("escape", "cancel", "Отмена"),
        Binding("f2", "browse", "Обзор"),
    ]

    def __init__(
        self,
        title: str,
        *,
        path: str = "",
        name: str = "",
        args: Sequence[str] = (),
    ) -> None:
        super().__init__()
        self._title = title
        self._path = path
        self._name = name
        self._args = " ".join(args)

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self._title, id="dialog-title")
            yield Label("Путь к проекту")
            with Horizontal(id="path-row"):
                yield Input(value=self._path, id="path")
                yield Button("Обзор…", id="browse")
            yield Label("Имя проекта")
            yield Input(value=self._name, id="name")
            yield Label("Аргументы opencode")
            yield Input(value=self._args, id="args")
            yield Static("", id="error", markup=False)
            with Horizontal(id="buttons"):
                yield Button("Сохранить", variant="primary", id="save")
                yield Button("Отмена", variant="default", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#path", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._save()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save":
            self._save()
        elif event.button.id == "browse":
            self.action_browse()
        else:
            self.action_cancel()

    def action_browse(self) -> None:
        if self.is_attached:
            self.run_worker(
                self._browse(),
                group="folder-picker",
                exclusive=True,
                exit_on_error=False,
            )

    async def _browse(self) -> None:
        path_input = self.query_one("#path", Input)
        button = self.query_one("#browse", Button)
        button.disabled = True
        try:
            try:
                selected = await pick_folder(path_input.value)
            except FolderPickerError as exc:
                if self.is_attached:
                    self.notify(str(exc), severity="error")
                return
        finally:
            if self.is_attached:
                button.disabled = False
        if selected is None or not self.is_attached:
            return
        path_input.value = str(selected)
        path_input.focus()
        path_input.cursor_position = len(path_input.value)

    def action_cancel(self) -> None:
        self.dismiss(None)

    def _save(self) -> None:
        raw_path = self.query_one("#path", Input).value
        raw_name = self.query_one("#name", Input).value
        raw_args = self.query_one("#args", Input).value
        try:
            path = validate_project_path(raw_path)
            name = (
                validate_project_name(raw_name)
                if raw_name.strip()
                else _default_name(path)
            )
            args = parse_opencode_args(raw_args)
        except ValidationError as exc:
            self.query_one("#error", Static).update(str(exc))
            return
        self.dismiss((path, name, args))


class ConfirmScreen(_ArrowButtonDialog, ModalScreen[bool]):
    """Yes/no confirmation that accepts y/n and arrow keys in both layouts."""

    BINDINGS = [
        Binding("y", "confirm", "Да"),
        Binding("n", "cancel", "Нет"),
        Binding("escape", "cancel", "", show=False),
    ]

    def __init__(self, message: str) -> None:
        super().__init__()
        self._message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self._message, id="dialog-title", markup=False)
            yield Label(
                "←/→ выбрать, Enter подтвердить · Y / Н — да, N / Т — нет",
                markup=False,
            )
            with Horizontal(id="buttons"):
                yield Button("Да", variant="error", id="yes")
                yield Button("Нет", variant="default", id="no")

    def on_mount(self) -> None:
        self.query_one("#no", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


class ErrorScreen(_ArrowButtonDialog, ModalScreen[bool]):
    """Store error with retry/quit choice."""

    BINDINGS = [
        Binding("r", "retry", "Повторить"),
        Binding("0", "quit", "Выход"),
        Binding("escape", "quit", "", show=False),
    ]

    def __init__(self, message: str) -> None:
        super().__init__()
        self._message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Не удалось прочитать данные", id="dialog-title")
            yield Static(self._message, id="error", markup=False)
            with Horizontal(id="buttons"):
                yield Button("Повторить", variant="primary", id="retry")
                yield Button("Выход", variant="default", id="quit")

    def on_mount(self) -> None:
        self.query_one("#retry", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "retry")

    def action_retry(self) -> None:
        self.dismiss(True)

    def action_quit(self) -> None:
        self.dismiss(False)


class ManagerApp(TextualApp[int]):
    """Project browser and launcher."""

    TITLE = "Менеджер проектов opencode"
    CSS = """
    Screen {
        layout: vertical;
    }

    #status {
        height: auto;
        padding: 0 1;
    }

    #search {
        margin: 0 1;
    }

    Input > .input--cursor {
        background: transparent;
        color: $accent;
        text-style: underline;
    }


    #projects {
        height: 1fr;
        margin: 1 1 0 1;
    }

    #hint {
        height: auto;
        padding: 0 1;
    }

    #help {
        height: auto;
        padding: 0 1;
        background: $panel;
        color: $text;
    }

    ProjectFormScreen, ConfirmScreen, ErrorScreen {
        align: center middle;
    }

    #dialog {
        width: 90;
        height: auto;
        padding: 1 2;
        background: $surface;
        border: thick $accent;
    }

    #dialog-title {
        text-style: bold;
        padding-bottom: 1;
    }

    #error {
        color: $error;
        height: auto;
    }

    #buttons {
        height: auto;
        align: right middle;
        padding-top: 1;
    }

    #buttons Button {
        margin-left: 1;
    }

    #path-row {
        height: auto;
        align: left middle;
    }

    #path-row Input {
        width: 1fr;
    }

    #path-row Button {
        margin-left: 1;
        min-width: 12;
    }
    """

    def __init__(
        self,
        console: Console,
        projects: ProjectService,
        *,
        opencode_binary: str | None = None,
        opencode_args: Sequence[str] = (),
        state: MenuState | None = None,
    ) -> None:
        super().__init__()
        self.opm_console = console
        self.projects = projects
        self.opencode_binary = opencode_binary
        self.opencode_args = tuple(opencode_args)
        self.state = state or MenuState(selected_id=projects.last_selected_id)
        self._visible: list[Project] = []
        self._rendering = False
        self._launching = False

    # ------------------------------------------------------------------ mount
    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("", id="status")
        yield Input(placeholder="Поиск по имени и пути (/)", id="search")
        yield ProjectTable(
            id="projects",
            cursor_type="row",
            zebra_stripes=True,
        )
        yield Static("", id="hint")
        yield Static(HELP_TEXT, id="help")

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("Имя", "Путь", "Запусков", "Последний", "Аргументы")
        self._refresh()
        table.focus()

    # ------------------------------------------------------------------ store
    def _refresh(self) -> bool:
        """Reload shared state and redraw the list. Returns False on store error."""

        try:
            self.projects.refresh()
        except StoreError as exc:
            self._show_store_error(str(exc))
            return False
        self._render()
        return True

    def _show_store_error(self, message: str) -> None:
        def retry(again: bool | None) -> None:
            if again:
                self._refresh()
            else:
                self.exit(1)

        self.push_screen(ErrorScreen(message), retry)

    # --------------------------------------------------------------- rendering
    def _render(self) -> None:
        self._rendering = True
        try:
            table = self.query_one(DataTable)
            self._visible = visible_projects(self.projects.projects, self.state)
            selected_index = self._index_of(self.state.selected_id)
            table.clear(columns=False)
            for project in self._visible:
                missing = "" if Path(project.path).is_dir() else "  [нет папки]"
                marker = "★ " if project.id == self.projects.last_selected_id else ""
                table.add_row(
                    _cell(f"{marker}{project.name}{missing}"),
                    _cell(project.path),
                    _cell(str(project.launch_count)),
                    _cell(format_last_used(project.last_used_at)),
                    _cell(" ".join(project.args)),
                    key=project.id,
                )
            if self._visible:
                selected_index = max(0, min(selected_index, len(self._visible) - 1))
                self.state.selected_id = self._visible[selected_index].id
                table.move_cursor(row=selected_index)
            self._update_status()
        finally:
            self._rendering = False

    def _index_of(self, project_id: str | None) -> int:
        if project_id is not None:
            for index, project in enumerate(self._visible):
                if project.id == project_id:
                    return index
        return 0

    def _update_status(self) -> None:
        sort_label = SORT_LABELS[self.state.sort_mode]
        if self.state.search:
            status = (
                f"Сортировка: {sort_label}   Фильтр: {self.state.search}   "
                f"Найдено: {len(self._visible)}"
            )
        else:
            status = f"Сортировка: {sort_label}   Проектов: {len(self._visible)}"
        self.query_one("#status", Static).update(status)

        if self._visible:
            hint = ""
        elif self.projects.projects:
            hint = "Ничего не найдено. / — изменить фильтр, Esc — сбросить."
        else:
            hint = "Проектов пока нет. Нажмите A, чтобы добавить."
        self.query_one("#hint", Static).update(hint)

        self.query_one("#help", Static).update(HELP_TEXT)

    # -------------------------------------------------------------------- keys
    def _text_focused(self) -> bool:
        return isinstance(self.focused, (Input, TextArea))

    def _main_screen_active(self) -> bool:
        return len(self.screen_stack) == 1

    async def on_key(self, event: events.Key) -> None:
        # Textual dispatches both ``on_key`` and the private ``_on_key`` of
        # every base class.  This public handler normalises keys and consumes
        # hotkeys; anything it does not handle falls through to the default
        # ``App._on_key`` exactly once, so bindings (including arrow keys) are
        # not executed twice.
        if not self._text_focused():
            key = normalize_hotkey(event.key)
            if key != event.key:
                event.key = key
                if event.character is not None:
                    event.character = key if len(key) == 1 else event.character

        if self._main_screen_active() and await self._handle_hotkey(event.key):
            event.prevent_default()
            event.stop()

    async def _handle_hotkey(self, key: str) -> bool:
        if key == HOTKEY_RESET:
            self.action_reset_search()
            return True
        if self._text_focused():
            return False
        if key == HOTKEY_ADD:
            self.action_add()
            return True
        if key == HOTKEY_EDIT:
            self.action_edit()
            return True
        if key == HOTKEY_DELETE:
            self.action_delete()
            return True
        if key == HOTKEY_SORT:
            self.action_cycle_sort()
            return True
        if key == HOTKEY_SEARCH:
            self.action_focus_search()
            return True
        if key == HOTKEY_QUIT:
            self.exit(0)
            return True
        if key == "enter":
            project = self._current_project()
            if project is not None:
                await self._launch(project)
            return True
        if len(key) == 1 and key.isdigit():
            await self._launch_number(int(key))
            return True
        return False

    def action_help_quit(self) -> None:
        """Ctrl+C отключён: он не закрывает менеджер."""
        self.notify(
            "Ctrl+C отключён. Для выхода нажмите 0.",
            title="Выход",
            severity="warning",
            timeout=5,
        )

    # ----------------------------------------------------------------- actions
    def action_focus_search(self) -> None:
        search = self.query_one("#search", Input)
        search.focus()
        search.select_all()

    def action_reset_search(self) -> None:
        search = self.query_one("#search", Input)
        if search.value:
            search.value = ""
        self.query_one(DataTable).focus()

    def action_cycle_sort(self) -> None:
        self.state.sort_mode = next_sort_mode(self.state.sort_mode)
        self._render()

    def action_add(self) -> None:
        if not self._refresh():
            return
        self.push_screen(
            ProjectFormScreen("Добавление проекта"),
            self._added,
        )

    def action_edit(self) -> None:
        project = self._current_project()
        if project is None:
            self.notify("Нет проекта для изменения", severity="warning")
            return
        self.refresh_for_action()
        self.push_screen(
            ProjectFormScreen(
                f"Изменение проекта «{project.name}»",
                path=project.path,
                name=project.name,
                args=project.args,
            ),
            lambda result: self._edited(project.id, result),
        )

    def action_delete(self) -> None:
        project = self._current_project()
        if project is None:
            self.notify("Нет проекта для удаления", severity="warning")
            return
        self.push_screen(
            ConfirmScreen(f"Удалить «{project.name}»?"),
            lambda confirmed: self._deleted(project, confirmed),
        )

    def refresh_for_action(self) -> None:
        self._refresh()

    # ---------------------------------------------------------------- callbacks
    def _added(self, result: tuple[Path, str, list[str]] | None) -> None:
        if result is None:
            return
        path, name, args = result
        if self.projects.find_by_path(path):
            self.notify(f"Проект с таким путём уже есть: {path}", severity="warning")
            return
        try:
            self.projects.add(path, name, args)
        except (ProjectExistsError, StoreError) as exc:
            self.notify(str(exc), severity="error")
            return
        self.state.selected_id = None
        self._refresh()
        self.notify(f"Добавлено: {name}", severity="information")

    def _edited(
        self,
        project_id: str,
        result: tuple[Path, str, list[str]] | None,
    ) -> None:
        if result is None:
            return
        name, path, args = result
        current = self.projects.get(project_id)
        if current is None:
            self.notify("Проект уже удалён другим экземпляром.", severity="warning")
            self._refresh()
            return
        duplicate = self.projects.find_by_path(path)
        if duplicate is not None and duplicate.id != project_id:
            self.notify(f"Проект с таким путём уже есть: {path}", severity="warning")
            return
        try:
            updated = self.projects.update(
                project_id,
                name=name if name != current.name else None,
                path=path if str(path) != current.path else None,
                args=args if args != current.args else None,
            )
        except (ProjectExistsError, StoreError) as exc:
            self.notify(str(exc), severity="error")
            return
        if updated is None:
            self.notify("Проект уже удалён другим экземпляром.", severity="warning")
        else:
            self.notify("Сохранено.", severity="information")
        self._refresh()

    def _deleted(self, project: Project, confirmed: bool | None) -> None:
        if not confirmed:
            return
        try:
            deleted = self.projects.delete(project.id)
        except StoreError as exc:
            self.notify(str(exc), severity="error")
            return
        if deleted:
            self.notify("Удалено.", severity="information")
        else:
            self.notify("Проект уже удалён другим экземпляром.", severity="warning")
        self._refresh()

    # ----------------------------------------------------------------- messages
    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != "search" or self._rendering:
            return
        self.state.search = event.value
        self._render()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if self._rendering:
            return
        if 0 <= event.cursor_row < len(self._visible):
            self.state.selected_id = self._visible[event.cursor_row].id

    async def on_project_table_row_activated(
        self, event: ProjectTable.RowActivated
    ) -> None:
        project = next(
            (item for item in self._visible if item.id == event.row_key),
            None,
        )
        if project is not None:
            await self._launch(project)

    # ------------------------------------------------------------------ launch
    def _current_project(self) -> Project | None:
        if not self._visible:
            return None
        table = self.query_one(DataTable)
        row = table.cursor_row
        if 0 <= row < len(self._visible):
            return self._visible[row]
        return self._visible[0]

    async def _launch_number(self, number: int) -> None:
        index = number - 1
        if 0 <= index < len(self._visible):
            await self._launch(self._visible[index])

    async def _launch(self, project: Project) -> None:
        if self._launching:
            return
        self._launching = True
        try:
            await self._launch_locked(project)
        finally:
            self._launching = False

    async def _launch_locked(self, project: Project) -> None:
        path = Path(project.path)
        if not path.is_dir():
            self.notify(f"Папка проекта не найдена: {path}", severity="error")
            self._refresh()
            return

        self.state.selected_id = project.id
        extra_args = [*project.args, *self.opencode_args]
        stats_errors: list[str] = []

        def mark_started() -> None:
            try:
                self.projects.mark_launched(project.id)
            except StoreError as exc:
                stats_errors.append(str(exc))

        try:
            try:
                with self.suspend():
                    try:
                        code = launch_opencode(
                            path,
                            project_name=project.name,
                            binary=self.opencode_binary,
                            extra_args=extra_args,
                            on_start=mark_started,
                        )
                    finally:
                        self.opm_console.ensure_codepage()
            except SuspendNotSupported:
                try:
                    code = launch_opencode(
                        path,
                        project_name=project.name,
                        binary=self.opencode_binary,
                        extra_args=extra_args,
                        on_start=mark_started,
                    )
                finally:
                    self.opm_console.ensure_codepage()
        except (OpencodeNotFoundError, LaunchError) as exc:
            self.notify(str(exc), severity="error")
            return

        self._refresh()
        if stats_errors:
            self.notify(
                "opencode был запущен, но статистику сохранить не удалось: "
                f"{stats_errors[0]}",
                severity="warning",
            )
        if code != 0:
            self.notify(f"opencode завершился с кодом {code}", severity="warning")
