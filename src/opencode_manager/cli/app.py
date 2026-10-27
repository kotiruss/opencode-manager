from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from ..launcher import LaunchError, OpencodeNotFoundError, launch_opencode
from ..services.projects import Project, ProjectService
from .console import Console
from .menus import (
    show_add_form,
    show_delete_confirm,
    show_edit_form,
    show_main_menu,
    show_pick_project,
)


def _pause() -> None:
    try:
        input("Нажмите Enter...")
    except EOFError:
        pass


class App:
    def __init__(
        self,
        console: Console,
        projects: ProjectService,
        *,
        opencode_binary: str | None = None,
        opencode_args: Sequence[str] = (),
    ) -> None:
        self.console = console
        self.projects = projects
        self.opencode_binary = opencode_binary
        self.opencode_args = tuple(opencode_args)

    def run(self) -> int:
        while True:
            action, project = show_main_menu(
                self.console,
                self.projects.projects,
                self.projects.last_selected_id,
            )
            if action == "quit":
                return 0
            try:
                if action == "add":
                    self._handle_add()
                elif action == "edit":
                    self._handle_edit()
                elif action == "delete":
                    self._handle_delete()
                elif action == "launch" and project is not None:
                    self._handle_launch(project)
            except KeyboardInterrupt:
                print()

    def _handle_add(self) -> None:
        result = show_add_form(self.console)
        if result is None:
            return
        path, name = result
        if self.projects.find_by_path(path):
            self.console.warning(f"Проект с таким путём уже есть: {path}")
            _pause()
            return
        self.projects.add(path, name)
        self.console.success(f"Добавлено: {name}")
        _pause()

    def _handle_edit(self) -> None:
        chosen = show_pick_project(self.console, self.projects.projects, "Изменение")
        if chosen is None:
            return
        result = show_edit_form(self.console, chosen)
        if result is None:
            return
        name, path = result
        duplicate = self.projects.find_by_path(path)
        if duplicate is not None and duplicate.id != chosen.id:
            self.console.warning(f"Проект с таким путём уже есть: {path}")
            _pause()
            return
        self.projects.update(chosen.id, name=name, path=path)
        self.console.success("Сохранено.")
        _pause()

    def _handle_delete(self) -> None:
        chosen = show_pick_project(self.console, self.projects.projects, "Удаление")
        if chosen is None:
            return
        if show_delete_confirm(self.console, chosen):
            self.projects.delete(chosen.id)
            self.console.success("Удалено.")
        _pause()

    def _handle_launch(self, project: Project) -> None:
        path = Path(project.path)
        if not path.is_dir():
            self.console.error(f"Папка проекта не найдена: {path}")
            _pause()
            return
        try:
            code = launch_opencode(
                path,
                project_name=project.name,
                binary=self.opencode_binary,
                extra_args=self.opencode_args,
            )
        except OpencodeNotFoundError as exc:
            self.console.error(str(exc))
            _pause()
            return
        except LaunchError as exc:
            self.console.error(str(exc))
            _pause()
            return
        except KeyboardInterrupt:
            print()
            return
        finally:
            self.console.reset_terminal()

        self.projects.mark_launched(project.id)
        if code != 0:
            self.console.warning(f"opencode завершился с кодом {code}")
            _pause()
