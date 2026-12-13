from __future__ import annotations

import asyncio
from contextlib import nullcontext
from pathlib import Path

import pytest
from textual.widgets import Button, DataTable, Input

from opencode_manager.cli import tui as tui_module
from opencode_manager.cli.console import Console
from opencode_manager.cli.tui import (
    ConfirmScreen,
    ErrorScreen,
    ManagerApp,
    ProjectFormScreen,
)
from opencode_manager.services.projects import (
    DEFAULT_DATA,
    ProjectService,
)
from opencode_manager.storage.json_store import JsonStore, StoreError


def _service(tmp_path: Path) -> ProjectService:
    return ProjectService(JsonStore(tmp_path / "state" / "projects.json", DEFAULT_DATA))


def _make_dir(tmp_path: Path, name: str) -> Path:
    path = tmp_path / name
    path.mkdir()
    return path


def test_list_shows_projects_added_by_another_instance(tmp_path: Path) -> None:
    async def scenario() -> list[str]:
        mine = _service(tmp_path)
        other = _service(tmp_path)
        other.add(_make_dir(tmp_path, "shared"), "Shared")
        app = ManagerApp(Console(no_color=True), mine)
        async with app.run_test():
            return [project.name for project in app._visible]

    assert asyncio.run(scenario()) == ["Shared"]


def test_cyrillic_hotkeys_open_form_and_cycle_sort(tmp_path: Path) -> None:
    async def scenario() -> str:
        service = _service(tmp_path)
        service.add(_make_dir(tmp_path, "demo"), "Demo")
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("ф")
            await pilot.pause()
            assert isinstance(app.screen, ProjectFormScreen)
            await pilot.press("escape")
            await pilot.pause()
            await pilot.press("ы")
            await pilot.pause()
            return app.state.sort_mode

    assert asyncio.run(scenario()) == "recent"


def test_arrow_keys_move_selection_by_one_row(tmp_path: Path) -> None:
    async def scenario() -> tuple[int, int]:
        service = _service(tmp_path)
        for name in ("a", "b", "c"):
            service.add(_make_dir(tmp_path, name), name.upper())
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            table = app.query_one(DataTable)
            await pilot.press("down")
            await pilot.pause()
            after_down = table.cursor_row
            await pilot.press("up")
            await pilot.pause()
            after_up = table.cursor_row
        return after_down, after_up

    assert asyncio.run(scenario()) == (1, 0)


def test_delete_confirmation_accepts_cyrillic_yes(tmp_path: Path) -> None:
    async def scenario() -> list[str]:
        service = _service(tmp_path)
        service.add(_make_dir(tmp_path, "demo"), "Demo")
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("в")
            await pilot.pause()
            assert isinstance(app.screen, ConfirmScreen)
            await pilot.press("н")
            await pilot.pause()
        return [project.name for project in service.projects]

    assert asyncio.run(scenario()) == []


def test_delete_confirmation_accepts_cyrillic_no(tmp_path: Path) -> None:
    async def scenario() -> list[str]:
        service = _service(tmp_path)
        service.add(_make_dir(tmp_path, "demo"), "Demo")
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("в")
            await pilot.pause()
            await pilot.press("т")
            await pilot.pause()
        return [project.name for project in service.projects]

    assert asyncio.run(scenario()) == ["Demo"]


def test_confirm_dialog_arrows_select_yes_and_no(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[str | None], list[str]]:
        service = _service(tmp_path)
        service.add(_make_dir(tmp_path, "demo"), "Demo")
        app = ManagerApp(Console(no_color=True), service)
        focus: list[str | None] = []
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("d")
            await pilot.pause()
            screen = app.screen
            focus.append(screen.focused.id)
            await pilot.press("left")
            await pilot.pause()
            focus.append(screen.focused.id)
            await pilot.press("right")
            await pilot.pause()
            focus.append(screen.focused.id)
            await pilot.press("up")
            await pilot.pause()
            focus.append(screen.focused.id)
            await pilot.press("enter")
            await pilot.pause()
        return focus, [project.name for project in service.projects]

    assert asyncio.run(scenario()) == (
        ["no", "yes", "no", "yes"],
        [],
    )


def test_arrow_keys_do_not_steal_focus_from_form_input(tmp_path: Path) -> None:
    async def scenario() -> bool:
        service = _service(tmp_path)
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("a")
            await pilot.pause()
            screen = app.screen
            for key in ("left", "right", "up", "down"):
                await pilot.press(key)
            await pilot.pause()
            return screen.focused is screen.query_one("#path", Input)

    assert asyncio.run(scenario())


def test_form_buttons_are_reachable_with_arrows(tmp_path: Path) -> None:
    async def scenario() -> list[str | None]:
        service = _service(tmp_path)
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("a")
            await pilot.pause()
            screen = app.screen
            screen.query_one("#cancel", Button).focus()
            await pilot.pause()
            focus = [screen.focused.id]
            await pilot.press("left")
            await pilot.pause()
            focus.append(screen.focused.id)
            await pilot.press("right")
            await pilot.pause()
            focus.append(screen.focused.id)
            return focus

    assert asyncio.run(scenario()) == ["cancel", "save", "cancel"]


def test_add_form_saves_project(tmp_path: Path) -> None:
    new_dir = _make_dir(tmp_path, "new-project")

    async def scenario() -> list[str]:
        service = _service(tmp_path)
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("ф")
            await pilot.pause()
            screen = app.screen
            screen.query_one("#path", Input).value = str(new_dir)
            screen.query_one("#name", Input).value = "New"
            await pilot.click("#save")
            await pilot.pause()
        return [project.name for project in service.projects]

    assert asyncio.run(scenario()) == ["New"]


def test_search_filters_by_name(tmp_path: Path) -> None:
    async def scenario() -> list[str]:
        service = _service(tmp_path)
        service.add(_make_dir(tmp_path, "alpha"), "Alpha")
        service.add(_make_dir(tmp_path, "beta"), "Beta")
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("/")
            await pilot.pause()
            await pilot.press("a", "l", "p")
            await pilot.pause()
            assert app.state.search == "alp"
            return [project.name for project in app._visible]

    assert asyncio.run(scenario()) == ["Alpha"]


def test_launch_marks_project_started(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, object]] = []

    def fake_launch(
        path: Path,
        *,
        project_name: str | None = None,
        binary: str | None = None,
        extra_args: object = (),
        on_start: object = None,
    ) -> int:
        calls.append({"path": path, "args": list(extra_args)})  # type: ignore[arg-type]
        if callable(on_start):
            on_start()
        return 0

    async def scenario() -> int:
        service = _service(tmp_path)
        project = service.add(_make_dir(tmp_path, "demo"), "Demo", ["--model", "x/y"])
        monkeypatch.setattr(tui_module, "launch_opencode", fake_launch)
        app = ManagerApp(
            Console(no_color=True),
            service,
            opencode_args=["-c"],
        )
        monkeypatch.setattr(app, "suspend", lambda: nullcontext())
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
            await pilot.pause()
            return service.get(project.id).launch_count

    assert asyncio.run(scenario()) == 1
    assert calls[0]["args"] == ["--model", "x/y", "-c"]


def test_double_click_launches_project(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[Path] = []

    def fake_launch(
        path: Path,
        *,
        project_name: str | None = None,
        binary: str | None = None,
        extra_args: object = (),
        on_start: object = None,
    ) -> int:
        calls.append(path)
        if callable(on_start):
            on_start()
        return 0

    demo_dir = _make_dir(tmp_path, "demo")

    async def scenario() -> int:
        service = _service(tmp_path)
        project = service.add(demo_dir, "Demo")
        monkeypatch.setattr(tui_module, "launch_opencode", fake_launch)
        app = ManagerApp(Console(no_color=True), service)
        monkeypatch.setattr(app, "suspend", lambda: nullcontext())
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await pilot.double_click(DataTable, offset=(3, 1))
            await pilot.pause()
            await pilot.pause()
        return service.get(project.id).launch_count

    assert asyncio.run(scenario()) == 1
    assert calls == [demo_dir]


def test_add_is_offered_with_many_projects(tmp_path: Path) -> None:
    async def scenario() -> bool:
        service = _service(tmp_path)
        for index in range(15):
            service.add(_make_dir(tmp_path, f"project-{index}"), f"Project {index}")
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("a")
            await pilot.pause()
            return isinstance(app.screen, ProjectFormScreen)

    assert asyncio.run(scenario())


def test_list_scrolls_down_to_last_project(tmp_path: Path) -> None:
    async def scenario() -> tuple[int, str | None, str, int]:
        service = _service(tmp_path)
        for index in range(30):
            service.add(_make_dir(tmp_path, f"project-{index}"), f"Project {index}")
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test(size=(80, 20)) as pilot:
            await pilot.pause()
            table = app.query_one(DataTable)
            for _ in range(29):
                await pilot.press("down")
            await pilot.pause()
            return (
                table.cursor_row,
                app.state.selected_id,
                app._visible[-1].id,
                table.scroll_offset.y,
            )

    cursor_row, selected_id, last_id, scroll_y = asyncio.run(scenario())
    assert cursor_row == 29
    assert selected_id == last_id
    assert scroll_y > 0


def test_ctrl_c_does_not_close_manager(tmp_path: Path) -> None:
    async def scenario() -> bool:
        service = _service(tmp_path)
        service.add(_make_dir(tmp_path, "demo"), "Demo")
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("ctrl+c")
            await pilot.pause()
            # Приложение продолжает работать и обрабатывать клавиши.
            await pilot.press("d")
            await pilot.pause()
            return isinstance(app.screen, ConfirmScreen)

    assert asyncio.run(scenario())


def test_text_cursor_is_underlined_instead_of_filled_block(tmp_path: Path) -> None:
    async def scenario() -> tuple[bool, bool]:
        service = _service(tmp_path)
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            search = app.query_one("#search", Input)
            cursor = search.get_component_rich_style("input--cursor")
            return cursor.underline, cursor.bgcolor == search.rich_style.bgcolor

    underlined, same_background = asyncio.run(scenario())
    assert underlined
    assert same_background


def test_store_error_offers_retry_instead_of_stale_data(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(tmp_path)
    service.add(_make_dir(tmp_path, "demo"), "Demo")
    original = service.refresh
    calls = {"count": 0}

    def flaky_refresh() -> bool:
        calls["count"] += 1
        if calls["count"] == 1:
            raise StoreError("lock timeout")
        return original()

    monkeypatch.setattr(service, "refresh", flaky_refresh)

    async def scenario() -> list[str]:
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            assert isinstance(app.screen, ErrorScreen)
            await pilot.press("r")
            await pilot.pause()
            return [project.name for project in app._visible]

    assert asyncio.run(scenario()) == ["Demo"]
    assert calls["count"] >= 2


def test_form_browse_fills_path_from_picker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    picked = tmp_path / "picked"
    picked.mkdir()

    async def fake_pick(initial: str) -> Path:
        return picked

    monkeypatch.setattr(tui_module, "pick_folder", fake_pick)

    async def scenario() -> str:
        service = _service(tmp_path)
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("a")
            await pilot.pause()
            screen = app.screen
            screen.query_one("#path", Input).value = "typed"
            await pilot.click("#browse")
            await pilot.pause()
            await pilot.pause()
            return screen.query_one("#path", Input).value

    assert asyncio.run(scenario()) == str(picked)


def test_form_browse_cancel_keeps_typed_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_pick(initial: str) -> None:
        return None

    monkeypatch.setattr(tui_module, "pick_folder", fake_pick)

    async def scenario() -> str:
        service = _service(tmp_path)
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("a")
            await pilot.pause()
            screen = app.screen
            screen.query_one("#path", Input).value = "keep-this"
            await pilot.click("#browse")
            await pilot.pause()
            await pilot.pause()
            return screen.query_one("#path", Input).value

    assert asyncio.run(scenario()) == "keep-this"


def test_form_browse_error_notifies_and_keeps_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from opencode_manager.cli.folder_picker import FolderPickerError

    async def fake_pick(initial: str) -> Path:
        raise FolderPickerError("нет диалога")

    monkeypatch.setattr(tui_module, "pick_folder", fake_pick)

    async def scenario() -> str:
        service = _service(tmp_path)
        app = ManagerApp(Console(no_color=True), service)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("a")
            await pilot.pause()
            screen = app.screen
            screen.query_one("#path", Input).value = "unchanged"
            await pilot.click("#browse")
            await pilot.pause()
            await pilot.pause()
            return screen.query_one("#path", Input).value

    assert asyncio.run(scenario()) == "unchanged"
