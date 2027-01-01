---
name: windows-cmd-shim-safe-spawn
description: Use when a Windows app resolves and launches an npm or CLI shim (opencode, node tools) found on PATH or in %APPDATA%\npm. Resolve .cmd/.bat shims to the real .exe where possible, reject cmd.exe metacharacters in arguments, spawn with CREATE_NEW_PROCESS_GROUP, fall back to cmd.exe /d /c only when direct spawn fails, and attach a Job Object.
---
# Windows CMD Shim Safe Spawn

## When to use
- A Windows launcher starts a CLI installed through npm, which places `name.cmd`/`.ps1` shims on PATH instead of the real executable.
- The target may be a `.exe`, a `.cmd` shim, or a directory containing one of them.
- Arguments come from users and must not be interpreted by `cmd.exe`.

## Why it is universally useful
Every Node/npm-based CLI on Windows ships `.cmd` shims. Directly spawning a `.cmd` without care flashes consoles, breaks argument quoting, and lets `&`, `|`, `%`, or `^` run shell commands. Resolving the shim to its real `.exe` and validating arguments before spawning makes any Windows tool launcher predictable and safe.

## Procedure
1. Resolve the binary in this order (`launcher.py` reference):
   - Explicit path, then environment override (`OPENCODE_BIN`); strip quotes, expand vars and `~`.
   - `shutil.which("opencode", path=env["PATH"])`.
   - `%APPDATA%\npm`, where npm installs global Windows shims.
   - For a directory, check `opencode.exe`, `opencode.cmd`, `opencode.bat`, then plain `opencode`. Missing explicit path raises a not-found error; directory without a binary raises the same error.
2. Resolve a `.cmd`/`.bat` shim to a real executable (`_shim_executable`), so CreateProcess can start it without a shell:
   - Same basename with `.exe` in the shim's directory.
   - Known npm target `node_modules/opencode-ai/bin/opencode.exe` under the shim's directory.
   - Otherwise read the shim text (UTF-8, `errors="ignore"`) and match `r'"?%[~]?dp0%?\\(?P<relative>[^"\r\n]+?\.exe)"?'` case-insensitively; resolve `relative` against the shim's directory, skip `node.exe` and `cmd.exe`, and require `is_file()`.
   - If no target is found, keep the shim path and continue.
3. Validate arguments before any spawn or callback:
   - If the resolved command is `.cmd` or `.bat`, reject any argument containing `& | < > ^ %` or a control character (`ord(char) < 32`) with a launch error that tells the user to pass the `.exe` or remove metacharacters.
   - Do not validate `.exe` arguments against shell metacharacters; CreateProcess receives them verbatim.
4. Spawn with explicit options:
   - On Windows pass `creationflags=CREATE_NEW_PROCESS_GROUP (0x00000200)`; return `{}` off Windows. The child does not receive the parent's Ctrl+C events.
   - Call `subprocess.Popen(command, cwd=str(cwd), env=dict(env), **options)`.
   - `FileNotFoundError` becomes a launch error. For another `OSError` on Windows with a `.cmd`/`.bat`, retry once with `[cmd.exe, "/d", "/c", *command]` using the same `cwd`, `env`, and options (`/d` disables AutoRun registry commands); if that fails, raise a launch error. For `.exe` or non-Windows, raise immediately.
   - Attach the returned process to `ProcessTree.attach(process)` (see `windows-job-object-terminal-cleanup`) and return both.
5. Call lifecycle callbacks only after a successful spawn: invoke `on_start()` inside `try/except Exception` and log failures; never let a stats callback kill the launched process. On keyboard interrupt, `process.kill()` then close the process tree and reset the terminal in `finally`; also reset the terminal when spawn fails.
6. Optional child config hardening: pass a merged environment value for the CLI config. Parse existing JSON; if invalid or not an object, log a warning and start from `{}`. Preserve user settings, remove the legacy `keybinds.app_exit` key, and set `keybinds["app.exit"] = "ctrl+d,<leader>q"` so Ctrl+C is not a configured exit binding (`safe_cli_config_content`).

## Pitfalls
- `subprocess.Popen(["tool.cmd", ...])` does not run a `.cmd` reliably on Windows; either resolve the real `.exe` or use the explicit `cmd.exe /d /c` fallback.
- Never pass `shell=True` with user arguments; the validation rule prevents cmd.exe interpretation in the fallback instead.
- `%dp0%` expands to the shim's own directory in cmd; the regex only extracts `.exe` relative paths and skips interpreter executables.
- The fallback parses metacharacters; reject them before spawn so the retry path can never execute injected commands.
- Do not call `on_start` before spawn succeeds; tests assert no callback on rejected arguments or spawn failure.

## Verification
- Reference unit tests (`opencode manager`, `tests/unit/test_launcher.py`, 32 tests, all green in the project pytest run): shim resolution from npm directory and PATH, explicit file/directory, env override, PATH, `%APPDATA%\npm` fallback, missing paths raise, unsafe `.cmd` args rejected before spawn and before `on_start`, on_start invoked after spawn and failures do not cancel launch, on_start not called when spawn fails, `creationflags` 0x200 on Windows and empty off Windows, `_spawn` passes options, keyboard interrupt kills child, process tree closed after wait and on interrupt, terminal prepared/reset ordering, safe config merging and broken JSON survival, missing project/binary rejection.
- Windows-only tests `test_launch_runs_in_project_directory` and `test_launch_rejects_unsafe_cmd_args` run real `.cmd` stubs; the first asserts exit code 7, project cwd, and passed arguments, which exercises the `cmd.exe /d /c` path when direct Popen rejects the `.cmd`.
- Run: `.\.venv\Scripts\python.exe -m pytest tests/unit/test_launcher.py -q`.
