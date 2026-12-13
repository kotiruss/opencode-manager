from __future__ import annotations

from collections.abc import Sequence

from ..processes import terminate_opencode_processes
from ..services.projects import ProjectService
from .console import Console
from .model import MenuState
from .tui import ManagerApp


class App:
    """Entry point for the interactive mode.

    The UI itself lives in :mod:`opencode_manager.cli.tui`; this wrapper keeps
    the public constructor used by the CLI and by tests.
    """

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
        self.menu_state = MenuState(selected_id=projects.last_selected_id)

    def run(self) -> int:
        app = ManagerApp(
            self.console,
            self.projects,
            opencode_binary=self.opencode_binary,
            opencode_args=self.opencode_args,
            state=self.menu_state,
        )
        try:
            return app.run()
        finally:
            # Любой выход из менеджера (0, Esc, ошибка) не должен
            # оставлять висящие процессы opencode/Bun.
            terminate_opencode_processes()
