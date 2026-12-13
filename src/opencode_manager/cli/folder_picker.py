"""Standard Windows folder picker for the project form.

The dialog is shown by a short-lived child process running this module, so the
TUI never blocks and never imports Tk into its own event loop. The child
protocol is:

* exit code 0 — a folder was selected, its path is written to stdout;
* exit code 1 — the dialog was cancelled;
* exit code 2 — the dialog could not be shown (stderr holds the reason).
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from ..config.paths import resolve_projects_dir

logger = logging.getLogger(__name__)

PICKER_TITLE = "Выберите папку проекта"

EXIT_SELECTED = 0
EXIT_CANCELLED = 1
EXIT_FAILED = 2

MODULE_NAME = "opencode_manager.cli.folder_picker"
_SOURCE_ROOT = Path(__file__).resolve().parents[2]


class FolderPickerError(RuntimeError):
    """The folder picker could not be opened."""


def _start_directory(value: str | Path | None) -> Path | None:
    """Pick a directory for the dialog to open in, based on the current input."""

    if value is None:
        return None
    text = str(value).strip().strip('"').strip("'")
    if not text:
        return None
    try:
        candidate = Path(os.path.expandvars(text)).expanduser()
    except (OSError, RuntimeError, ValueError):
        return None
    try:
        if candidate.is_dir():
            return candidate
        if candidate.parent.is_dir():
            return candidate.parent
    except OSError:
        return None
    return None


def _default_start_directory() -> Path | None:
    """Preferred folder for a new project, when the input is empty."""

    candidate = resolve_projects_dir()
    try:
        return candidate if candidate.is_dir() else None
    except OSError:
        return None


def _dialog_start_directory(value: str | Path | None) -> Path | None:
    """Folder to open the dialog in, falling back to the projects root."""

    return _start_directory(value) or _default_start_directory()


def _picker_command(start: Path | None) -> list[str]:
    """Command line for the child process that shows the dialog."""

    args = [sys.executable, "-m", MODULE_NAME]
    if start is not None:
        args.append(str(start))
    return args


def _select_folder(initial: str | None) -> str | None:
    """Show the native dialog. Runs in the child process only."""

    import tkinter
    from tkinter import filedialog

    start = _dialog_start_directory(initial) or Path.home()

    root = tkinter.Tk()
    try:
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.askdirectory(
            parent=root,
            title=PICKER_TITLE,
            initialdir=str(start),
            mustexist=True,
        )
    finally:
        root.destroy()
    return selected or None


async def pick_folder(initial: str | Path | None = None) -> Path | None:
    """Open the standard folder dialog and return the selected folder.

    Returns ``None`` when the user cancels. Raises :class:`FolderPickerError`
    when the dialog itself cannot be shown.
    """

    args = _picker_command(_dialog_start_directory(initial))

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        os.pathsep.join((str(_SOURCE_ROOT), pythonpath))
        if pythonpath
        else str(_SOURCE_ROOT)
    )

    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
    except OSError as exc:
        raise FolderPickerError(f"Не удалось открыть проводник: {exc}") from exc

    try:
        stdout, stderr = await process.communicate()
    except asyncio.CancelledError:
        process.terminate()
        raise

    output = stdout.decode("utf-8", errors="replace").strip()
    if process.returncode == EXIT_SELECTED and output:
        selected = Path(output)
        try:
            if selected.is_dir():
                return selected
        except OSError:
            pass
        raise FolderPickerError(f"Папка недоступна: {output}")
    if process.returncode == EXIT_FAILED:
        detail = stderr.decode("utf-8", errors="replace").strip()
        logger.warning("Folder picker failed: %s", detail or "no details")
        message = "Не удалось открыть окно выбора папки"
        if detail:
            message = f"{message}: {detail.splitlines()[-1]}"
        raise FolderPickerError(message)
    return None


def main(argv: Sequence[str] | None = None) -> int:
    """Child process entry point: show the dialog and report the result."""

    args = list(sys.argv[1:] if argv is None else argv)
    try:
        selected = _select_folder(args[0] if args else None)
    except Exception as exc:  # tkinter is optional; any failure means "no dialog"
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_FAILED
    if not selected:
        return EXIT_CANCELLED
    print(selected)
    return EXIT_SELECTED


if __name__ == "__main__":
    raise SystemExit(main())
