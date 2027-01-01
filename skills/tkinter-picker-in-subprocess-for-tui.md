---
name: tkinter-picker-in-subprocess-for-tui
description: Use when a terminal or TUI application (Textual, urwid, curses, asyncio CLI) needs a native Windows folder picker without blocking its event loop or importing Tk into the main process. Run a short-lived Python child that shows tkinter filedialog and reports a selected path, cancel, or failure through exit codes.
---
# Tkinter Folder Picker in a Subprocess for TUI

## When to use
- A full-screen terminal app needs "Browse..." for a directory path.
- Importing `tkinter` or creating `tk.Tk()` in the main process would hang, flash, or conflict with the active terminal event loop.
- The native Windows `filedialog.askdirectory` is preferred over a hand-built path browser.

## Why it is universally useful
Every terminal UI faces the same problem: the OS folder dialog is a GUI blocking call, and Tk is not safe to mix with an active TUI loop. Isolating the dialog in a short-lived child with a tiny exit-code protocol keeps the UI responsive, works without installing the parent package, and is reusable in any Python TUI on Windows, macOS, or Linux.

## Procedure
1. Define a child module (reference `cli/folder_picker.py`, module name `opencode_manager.cli.folder_picker`) with exit codes: `0` selected path on stdout, `1` cancelled, `2` dialog failed with reason on stderr.
2. Child entry point `main(argv)`:
   - Compute the start directory from the optional argument: strip quotes, expand variables and `~`; use it if it is a directory, else its parent if that exists; fall back to the app's projects root, then `Path.home()`.
   - Import `tkinter` and `filedialog` inside the function so the parent process never imports Tk.
   - Create `root = tkinter.Tk()`, and inside `try/finally: root.destroy()` call `root.withdraw()`, `root.attributes("-topmost", True)`, and `filedialog.askdirectory(parent=root, title=..., initialdir=str(start), mustexist=True)`.
   - Catch any `Exception` in `main`: print `f"{type(exc).__name__}: {exc}"` to stderr and return `2`. If nothing was selected return `1`; otherwise `print(selected)` and return `0`. Finish with `raise SystemExit(main())`.
3. Parent async function `pick_folder(initial=None)`:
   - Build the command `[sys.executable, "-m", MODULE_NAME]` plus the start directory argument when one exists.
   - Copy `os.environ`; set `PYTHONIOENCODING=utf-8` and `PYTHONUTF8=1`; prepend the source root (`Path(__file__).resolve().parents[2]`) to `PYTHONPATH` using `os.pathsep`, because a package run from a source checkout may not be installed in the environment.
   - Start `await asyncio.create_subprocess_exec(*args, stdin=DEVNULL, stdout=PIPE, stderr=PIPE, env=env)`; convert spawn `OSError` into a dedicated picker error.
   - Await `process.communicate()`. On `asyncio.CancelledError`, call `process.terminate()` and re-raise so closing the screen or pressing Escape kills the dialog process.
   - Decode output as UTF-8 with `errors="replace"`. Return `Path(output)` for code `0` only when `is_dir()` is true; otherwise raise the picker error with the unavailable path. For code `2`, log the full stderr and raise the picker error including the last non-empty stderr line. For code `1` (or empty output) return `None`.
4. Wire it into the TUI: call `pick_folder(current_input)` as an async work item or callback, keep the form open on cancel, and show the picker error message on failure without clearing the typed path. Reference test `test_form_browse_error_notifies_and_keeps_path`.

## Pitfalls
- Never call `filedialog` directly from the TUI thread; it blocks the event loop until the user closes the dialog.
- `root.withdraw()` hides the empty root window; `attributes("-topmost", True)` keeps the dialog above the terminal window. Create the root before calling `askdirectory`, and always destroy it in `finally`.
- Without `PYTHONPATH` pointing at the source directory, `python -m yourpkg.folder_picker` fails when running from a checkout; without UTF-8 env vars non-ASCII paths can decode incorrectly.
- Treat unknown exit codes or an empty stdout with code 0 as cancel or error, never as an empty path.
- On cancellation of the awaiting task, terminate the child; otherwise a stray Tk dialog remains on screen.

## Verification
- Reference unit tests (`opencode manager`, `tests/unit/test_folder_picker.py`, 9 tests): existing directory, missing child resolves to parent, quote stripping, empty input, env expansion, fallback to projects root, preference for existing input, command uses `-m opencode_manager.cli.folder_picker`, command without start directory.
- `tests/unit/test_tui.py` mocks `pick_folder` and checks that a picker error notifies the user and preserves the form path; no automated test opens the real Tk dialog.
- Run: `.\.venv\Scripts\python.exe -m pytest tests/unit/test_folder_picker.py tests/unit/test_tui.py -q`.
- Manual UI check: open the form in a real terminal, press Browse, verify the dialog appears above the terminal, select a directory, cancel once, and then simulate a failure (for example broken Tk) to see the error notification.
