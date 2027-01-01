---
name: windows-job-object-terminal-cleanup
description: Use when a Windows launcher, TUI, or CLI starts child processes that must die with the parent even after a crash or terminal close, or when abrupt termination leaves the console stuck in mouse-tracking or alternate-screen mode. Covers Job Objects with KILL_ON_JOB_CLOSE, console reset sequences, Ctrl+C suppression, and orphan cleanup.
---
# Windows Job Object and Terminal Cleanup

## When to use
- A Windows app spawns a long-running child CLI or server that creates its own descendants (OpenCode/Bun, node, Python workers, MCP servers).
- Orphaned children survive parent exit or crash and keep locks, ports, or sessions alive.
- The child enables terminal mouse tracking or the alternate screen, and forced termination leaves garbage output or a hidden cursor.
- Ctrl+C sent to the parent must not kill either the launcher or the active child session.

## Why it is universally useful
Windows does not kill grandchildren when a parent process dies. A kernel Job Object closes that gap for every Windows launcher, TUI, IDE, or test harness, including crash and terminal-close cases. Because forced termination skips the child's own cleanup, the parent must also restore the console itself, preventing the classic "mouse movement prints escape codes after exit" bug for every terminal user.

## Procedure
1. Attach the freshly spawned child to a Job Object (`processes.py` reference):
   - `CreateJobObjectW(None, None)`.
   - Fill `JOBOBJECT_EXTENDED_LIMIT_INFORMATION` and set `BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (0x2000)`.
   - Call `SetInformationJobObject(job, JobObjectExtendedLimitInformation = 9, byref(info), sizeof(info))`.
   - Open the child with `OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, pid)` (`0x0100 | 0x0001`), call `AssignProcessToJobObject(job, handle)`, and close the process handle in `finally`.
   - If any step fails, close the job handle and return `None`; the launcher still works without the tree guarantee. Store the returned tree for the child's lifetime.
2. Terminate deterministically in `close()`: take the handle and set the field to `None` first (idempotent), call `TerminateJobObject(handle, 1)` in `try`, `CloseHandle(handle)` in `finally`, and log `OSError` without re-raising. Closing the last job handle kills the whole tree even when the parent crashes or its console window is closed.
3. Reset the terminal around every launch (`terminal_state.py` reference):
   - Use the sequence `\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l\x1b[?1015l\x1b[?1049l\x1b[0m\x1b[?25h`: mouse modes off, leave alternate screen, reset attributes, show cursor.
   - Before spawning: flush pending console input via `GetStdHandle(STD_INPUT_HANDLE = -10)`, `GetConsoleMode` (skip when the handle is not a console), and `FlushConsoleInputBuffer`, then write the reset sequence to the first tty stream among `sys.stdout` and `sys.stderr`.
   - After the tree is closed, and also when spawning fails: write the reset only when `stream.isatty()` is true, then flush. Skip non-tty streams so redirected logs stay clean; dedupe streams by `fileno()`; guard with a lock; no-op when `os.name != "nt"`.
   - Register `reset_terminal` with `atexit` once, so a forgotten `finally` still cleans up.
4. Suppress Ctrl+C in the parent (`interrupts.py` reference):
   - Register `SetConsoleCtrlHandler(handler, 1)` with a callback that returns `1` for `CTRL_C_EVENT (0)` and `0` otherwise; keep a module-level reference to the callback so it is not garbage-collected.
   - Also set `signal.signal(signal.SIGINT, signal.SIG_IGN)`. Wrap both steps so failures are logged but never crash startup; make the function idempotent.
   - Spawn the child with `CREATE_NEW_PROCESS_GROUP (0x00000200)` so Windows does not deliver the parent's Ctrl+C events to it.
5. Keep a best-effort orphan sweep for leftovers from earlier crashes (`terminate_opencode_processes`):
   - Snapshot processes with `CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)`, `Process32FirstW`, and `Process32NextW`.
   - Restrict to an explicit executable name set (`opencode.exe`, `bun.exe`); skip the own PID; kill only descendants of the current process or orphans whose parent PID is no longer alive.
   - When a name is shared with unrelated software (`bun.exe`), also require the executable path from `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, ...)` plus `QueryFullProcessImageNameW` to contain the product marker (`opencode`). Never touch live sessions started from another terminal.
   - Kill with `subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=10, check=False)`; accept an injected `kill` callable so the filter logic is unit-testable.

## Pitfalls
- `TerminateJobObject` is abrupt: the child cannot disable mouse tracking, so always reset the terminal yourself after closing the tree.
- Write reset escapes only to a real console; writing them into pipes or redirected logs corrupts output.
- Set `KILL_ON_JOB_CLOSE` on the job before assigning the process, and treat assignment failure (for example a non-nestable existing job) as non-fatal.
- The Python venv redirector can start the real interpreter as a separate process. In a Windows integration test of job inheritance, spawn the base interpreter via `getattr(sys, "_base_executable", sys.executable)`.
- Clear queued console input before the child starts; otherwise mouse bytes from the previous session leak into the child UI.

## Verification
- Reference unit tests (`opencode manager`): `tests/unit/test_processes.py` (attach without PID is a no-op, real child and grandchild die on `close()`, descendant/orphan filter kills only `[10, 12, 15]` of the fixture), `tests/unit/test_terminal_state.py` (7 tests: reset codes, redirected output ignored, non-Windows no-op, input flushed before write, atexit registered once), `tests/unit/test_interrupts.py` (handler swallows only Ctrl+C, idempotent install, works when the Win32 handler fails), `tests/unit/test_launcher.py` (terminal prepared before spawn, reset after tree close, reset on spawn failure).
- Run: `.\.venv\Scripts\python.exe -m pytest tests/unit/test_processes.py tests/unit/test_terminal_state.py tests/unit/test_interrupts.py -q`.
- Manual check on Windows: launch a real child that enables mouse tracking, exit it, move the mouse; the terminal must behave normally and no child processes may remain.
