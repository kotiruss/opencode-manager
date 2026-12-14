# OPM changelog

## 2026-12-09

### OPM-000 — Smart cooldown and periodic model benchmarking

- Replaced the fixed sliding-window pacing with a completion-aware cooldown:
  the 3-second interval starts when the previous verdict finishes, so a slow
  free-model answer does not receive an extra pause.
- Added `OPM_AUDITOR_COOLDOWN_SEC` (default `3`, `0` disables, clamped to
  `0..60`).
- Added per-model HTTP 429 backoff (`Retry-After` or 10 → 20 → 40 → 60 s).
  A cooling model is skipped by the fallback chain until its penalty expires.
- Added periodic three-model comparison controlled by
  `OPM_AUDITOR_BENCHMARK_EVERY` (default `25`, `0` disables).
  - The current favourite plus rotating challengers receive the same prompt.
  - The fastest usable verdict becomes the preferred model for later analyses.
  - Benchmark runs in a background thread and does not delay the current
    review decision.
- Added `data/state/auditor_benchmarks.json` with the redacted command, prompt
  hash, per-model latency, risk, full redacted analysis, token usage, cost,
  `risk_disagreement`, and `max_risk`. Attached file contents and the full
  prompt are not stored.
- Benchmark requests are written to the spend ledger with `"benchmark": true`.
- Added model-time and slot-wait logging to distinguish provider latency from
  local throttling.
- Files: `src/opencode_manager/auditor.py`,
  `src/opencode_manager/auditor_benchmarks.py`,
  `src/opencode_manager/launcher.py`, `README.md`,
  `tests/unit/test_auditor.py`, `tests/unit/test_auditor_benchmarks.py`.
- Verification: `pytest` — 350 passed; `ruff check .` — clean.

### OPM-001 — Retry the current analysis after OpenRouter HTTP 429

- When every model attempted in one pass returns HTTP 429, the analysis stays
  in `analysing` instead of surfacing an error.
- It waits for the earliest per-model backoff (or `Retry-After`) and retries
  the chain until it gets an answer.
- Total wait is bounded by `OPM_AUDITOR_RATE_LIMIT_RETRY_SEC` (default `60`,
  `0` disables retrying, clamped to `0..300`).
- Network/5xx/404 errors still move to the next model immediately; only 429
  triggers the keep-alive retry path.
- Added attempt metrics (status, model time, slot wait) on the analysis
  thread.
- Files: `src/opencode_manager/auditor.py`, `README.md`,
  `tests/unit/test_auditor.py`.
- Verification: `pytest` — 350 passed; `ruff check .` — clean.

### OPM-002 — Google AI Studio parallel judge with key and model rotation

- Added a separate Gemini API judge in
  `src/opencode_manager/auditor_gemini.py`. It never imports or receives the
  OpenRouter credential.
- Added settings:
  - `OPM_GEMINI_MODELS` (default `gemini-3.5-flash`, `gemini-3.1-flash-lite`).
  - `OPM_GEMINI_QUEUE_THRESHOLD` (default `3`; `0` disables the path).
  - `OPM_GEMINI_TIMEOUT_SEC` (default `30`).
  - `OPM_GEMINI_RETRY_SEC` (default `30`; `0` disables retrying).
  - Gemini keys from `GEMINI_API_KEY`, `GEMINI_API_KEY_N`,
    `GOOGLE_AI_STUDIO_API_KEY*`, `GOOGLE_API_KEY*`, `GEMINI_API_KEYS`, and
    `OPM_GEMINI_API_KEYS`.
- New requests are routed to Gemini only when the number of active OpenRouter
  analyses reaches the threshold. Each request is assigned exactly one judge,
  so the two paths never analyse the same command in parallel.
- The Gemini prompt uses the same auditor system instructions but only the
  command and working directory: scripts, referenced files, and user context
  are omitted.
- Gemini thinking is requested at `LOW`; models rotate after every key for the
  current model is cooling down. Key rotation covers HTTP 429/503 (and 401/403).
- If Gemini cannot produce an answer, the request falls back to the normal
  OpenRouter path.
- Gemini token usage is written to the spend ledger with
  `"provider": "gemini"`; OpenRouter entries use `"provider": "openrouter"`.
- Files: `src/opencode_manager/auditor.py`,
  `src/opencode_manager/auditor_gemini.py`,
  `src/opencode_manager/launcher.py`, `README.md`,
  `tests/unit/test_auditor.py`, `tests/unit/test_auditor_gemini.py`.
- Verification: `pytest` — 358 passed; `ruff check .` — clean.

### OPM-003 — Stop the Windows Terminal tab flood

- Root cause: the auditor watchdog reopened a terminal tab every 8 seconds
  while a permission request was pending and the GUI heartbeat was missing.
  A closed/crashed terminal tab or a harness restart made it spawn tabs
  indefinitely.
- Added exponential reopen backoff (8 → 16 → 32 → 64 → 128 → 256 s, capped at
  300 s) with a reset when `gui_connected()` succeeds. Repeated failures are
  logged with the attempt number and next retry delay.
- Files: `src/opencode_manager/auditor.py`, `tests/unit/test_auditor.py`.
- Verification: targeted window tests and the full suite pass. A running OPM
  process must be restarted to load the fix.

### OPM-004 — Reset Windows terminal mouse tracking around OpenCode

- Root cause confirmed: OPM terminates the OpenCode Job Object with
  `TerminateJobObject`, so OpenCode cannot disable its mouse tracking. Leftover
  mouse escape sequences make the terminal print garbage after exit.
- Added `src/opencode_manager/terminal_state.py`:
  - `FlushConsoleInputBuffer` before launch.
  - ANSI reset for mouse modes (`?1000l`, `?1002l`, `?1003l`, `?1006l`,
    `?1015l`), alternate screen (`?1049l`), attributes (`0m`) and cursor
    (`?25h`).
  - Writes only to a real console, never to redirected output.
  - `atexit` best-effort cleanup.
- `launcher._run()` now calls `install_exit_cleanup()` and
  `prepare_terminal()` before spawn, and `reset_terminal()` in the `finally`
  path after `ProcessTree.close()`. Spawn failures also reset the terminal.
- Mouse tracking stays enabled during the session; no `"mouse": false` and no
  OpenCode config changes.
- Files: `src/opencode_manager/terminal_state.py`,
  `src/opencode_manager/launcher.py`, `tests/unit/test_terminal_state.py`,
  `tests/unit/test_launcher.py`.
- Verification: `pytest` — 367 passed; `ruff check .` — clean. Full
  launch → mouse → close → relaunch check requires restarting OPM.

### OPM-005 — Shorten the auto-reject message

- Removed the instruction “Do not repeat it and do not look for a workaround;
  continue the task another way.” from `AUTO_REJECT_MESSAGE` at the user's
  request.
- The auto-reject feedback now only states that the command was not executed
  because the automatic check did not consider it safe.
- Updated `README.md` and `docs/proposed/opm-auditor-review.SKILL.md` to match.
- Files: `src/opencode_manager/auditor.py`, `README.md`,
  `docs/proposed/opm-auditor-review.SKILL.md`.
- Verification: `pytest tests/unit/test_auditor.py` — 125 passed;
  `ruff check src tests` — clean.

### OPM-006 — Switch the command-audit judge without touching global.env

- The live auditor used `nvidia/nemotron-3.5-super-vl:free`, with 12–22 s
  analyses in `data/logs/app.log`. The complaint came from OpenCode sessions,
  but the earlier handoff had changed the OpenCode chat model in
  `opencode.jsonc`, which does not control the permission auditor.
- Added support for the non-secret `OPM_AUDITOR_MODEL_OVERRIDE` process
  variable in `load_auditor_settings`. It wins over `OPM_AUDITOR_MODEL` from
  `global.env`; every other setting still comes only from the encrypted file,
  and `OPENROUTER_API_KEY` is unaffected.
- Set `OPM_AUDITOR_MODEL_OVERRIDE=particle-ai/particle-1:free` in
  `bin/opm.cmd`, which is used by `start.bat`, `start_wt.bat`, and the
  installed `opm` command.
- `particle-ai/particle-1:free` is $0, 1M context, supports reasoning
  `none`/`low` and structured outputs. The existing fallback chain remains
  active, so a particle failure still reaches the nemotron/gemma models.
- No changes to `opencode.jsonc`, `route.js`, or `global.env`; no secrets were
  read.
- Files: `src/opencode_manager/auditor.py`, `bin/opm.cmd`, `README.md`,
  `tests/unit/test_auditor.py`.
- Verification: `pytest` — 368 passed; `ruff check .` — clean. Restart OPM
  to load the new judge model; the startup log must show
  `model=particle-ai/particle-1:free`.

### OPM-007 — Gemini judge uses 3.5 Flash-Lite as the base

- Changed the Gemini judge order to `gemini-3.5-flash-lite` (base) and
  `gemini-3.1-flash-lite` (fallback), matching the requested configuration.
- Added the non-secret `OPM_GEMINI_MODELS_OVERRIDE` process variable. It wins
  over `OPM_GEMINI_MODELS` from `global.env`; `bin\opm.cmd` sets it to the
  same pair. Numbered keys `GEMINI_API_KEY_1`...`GEMINI_API_KEY_N` are loaded
  as before (the live process already reports 9 keys).
- Added `scripts/gemini_speed_probe.py`, which uses the real auditor prompt and
  OPM's Dotenvx loader, and prints only timings, models, verdicts and token
  counts.
- Measured with the probe (3 runs, 9 keys, 0 retry wait):
  - `gemini-3.5-flash-lite`: 1.30 s median, 1.25–1.33 s range, prompt 1562,
    completion 72–77, verdict `low` in 3/3 runs.
  - `gemini-3.1-flash-lite`: repeated HTTP 503 and timeouts; one successful
    run took 24.91 s and returned `medium`. It is currently a weak fallback.
- No changes to OpenRouter routing or to the OpenRouter credential.
- Files: `src/opencode_manager/auditor.py`,
  `src/opencode_manager/auditor_gemini.py`, `bin/opm.cmd`,
  `scripts/gemini_speed_probe.py`, `README.md`,
  `tests/unit/test_auditor_gemini.py`.
- Verification: `pytest tests/unit/test_auditor_gemini.py
  tests/unit/test_auditor.py` — 135 passed; `ruff check src tests scripts` —
  clean.

### OPM-008 — Gemini as the primary judge and quiet alerts

- Added `OPM_GEMINI_PRIMARY` (default off) and the non-secret
  `OPM_GEMINI_PRIMARY_OVERRIDE`. When enabled, every new request is dispatched
  to Gemini first; OpenRouter remains the fallback if Gemini cannot answer.
  The existing queue-threshold routing still applies when the flag is off.
- Added `OPM_AUDITOR_ALERT_SOUND_OVERRIDE`, which wins over the encrypted
  `OPM_AUDITOR_ALERT_SOUND` setting.
- `bin\opm.cmd` now sets `OPM_GEMINI_PRIMARY_OVERRIDE=1` and
  `OPM_AUDITOR_ALERT_SOUND_OVERRIDE=0`, so the first analysis uses Gemini
  3.5 Flash-Lite and the repeated non-low-risk beep is disabled.
- The launcher now strips `OPM_GEMINI_*` from the OpenCode child environment,
  together with the existing `OPM_AUDITOR_*` and credential removals.
- The Gemini cache key now uses the full request prompt even though Gemini
  receives only the command and directory, so changing a referenced file
  invalidates the cached verdict.
- Files: `src/opencode_manager/auditor.py`,
  `src/opencode_manager/launcher.py`, `bin/opm.cmd`, `README.md`,
  `tests/unit/test_auditor.py`, `tests/unit/test_auditor_gemini.py`,
  `tests/unit/test_launcher.py`.
- Verification: `pytest` — 372 passed; `ruff check .` — clean. Restart OPM to
  load the routing and sound changes.

### OPM-009 — Disable the command auditor by default

- Changed `launch_opencode` so `enable_auditor` defaults to `False`, including
  on Windows. The auditor is now opt-in with `enable_auditor=True`.
- With the auditor disabled OPM does not:
  - install the permission plugin;
  - start the loopback bridge or review tab;
  - add the managed `experimental.tool.auto` / `experimental.permission.save`
    policies;
  - create any OpenRouter or Gemini analysis request.
- Added `remove_global_plugin()`, which deletes a previously installed
  `opm-permission-auditor.js` only when it carries the OPM marker. User files
  with the same name are left untouched.
- `safe_cli_config_content` now skips the managed approval policies when the
  auditor is disabled, while still applying the safe Ctrl+C exit binding.
- Removed the now-unused auditor/Gemini overrides from `bin/opm.cmd`.
- Native OpenCode permissions from the user's `opencode.jsonc` are unchanged;
  with the auditor off, OpenCode handles its own `ask` rules without an OPM
  analysis delay.
- Files: `src/opencode_manager/launcher.py`,
  `src/opencode_manager/auditor.py`, `bin/opm.cmd`, `README.md`,
  `tests/unit/test_launcher.py`, `tests/unit/test_auditor.py`.
- Verification: targeted tests — 165 passed; `ruff check src tests scripts` —
  clean. Restart OPM to unload the plugin and stop the auditor.

### OPM-010 — Stop auditor bridge traceback flood on client disconnect

- `_BridgeHTTPServer.handle_error` now suppresses `ConnectionError`
  (`ConnectionResetError`, `ConnectionAbortedError`, `BrokenPipeError`) and
  `TimeoutError`, which `BaseHTTPRequestHandler.handle_one_request` does not
  catch. A debug line records only the exception type; unexpected errors still
  delegate to `socketserver`'s default handler.
- Added `_is_client_disconnect()` plus tests for the predicate and for
  `handle_error` delegation.
- The `except FileExistsError:` line in the old traceback was a stale
  line-number artifact: the running process had loaded an older `auditor.py`.
  `_write_handoff_file` is unchanged and still retries `O_EXCL` collisions.
- The auditor remains disabled by default (`enable_auditor=False`); OPM-009's
  plugin removal and managed-policy behaviour are unchanged.
- Files: `src/opencode_manager/auditor.py`, `tests/unit/test_auditor.py`,
  `pipeline.md`, `changelog.md`.
- Verification: `pytest -q` — 381 passed; `ruff check .` — clean.
- Follow-up: restart OPM to unload the old bridge; with the auditor disabled
  the tab and bridge should not start.

### Documentation workflow

- Added `AGENTS.md`, `pipeline.md`, and this `changelog.md`.
- Rule: read `pipeline.md` before work, mark a claimed task `IN PROGRESS`,
  and move completed tasks here with date, changes, files, tests, and
  follow-up notes.

### 2026-12-13 — optional pi-harness intermission timer

- Added `scripts/pi-harness-timer.py` and `scripts/pi-harness-timer.json`:
  a full-screen always-on-top countdown that covers OPM and closes itself.
  It is a joke, not a lock: no process is killed, no API is called, and the
  mouse keeps working.
- Disabled by default. The script exits immediately unless the config next to
  it says `"enabled": true`; a missing, unreadable or malformed config also
  counts as disabled. `--status` prints the effective settings.
- The window ignores Escape, Alt+F4 and the close button, beeps once per
  second, and shows two clickable links: the opencode-manager repository and
  the pi-project-manager repository.
- Files: `scripts/pi-harness-timer.py`, `scripts/pi-harness-timer.json`,
  `scripts/README.md`, `changelog.md`.
- Verification: `python -m py_compile` clean; run with the shipped config
  exits 0 without showing a window; run with `enabled: true` for 8 seconds
  showed both links and closed itself; `pytest -q` unchanged.
- Follow-up: the timer is intentionally not wired into OPM startup.

### OPM-011 — intermission timer actually starts with OPM

- The timer from OPM-010's follow-up ("intentionally not wired into OPM
  startup") was unreachable in practice: with `"enabled": true` in
  `scripts/pi-harness-timer.json` OPM started as usual and nothing covered the
  screen. Nothing in `src/`, `bin/` or the `.bat` files referenced the script.
- `src/opencode_manager/harness_timer.py` (new): reads the config (only an
  explicit `"enabled": true` counts, anything else means off), and about a
  second after a successful launch spawns `scripts/pi-harness-timer.py` with the
  same interpreter, detached (`DETACHED_PROCESS` + `CREATE_NEW_PROCESS_GROUP`),
  with DEVNULL stdio and OPM's environment minus anything that looks like a
  credential. Failures are logged, never raised: a missing animation must not
  disturb a running opencode.
- `launcher.py`: the hook sits in `launch_opencode`, the one funnel every launch
  path uses (CLI `opm launch` and the TUI), inside the guarded `on_start` — i.e.
  only after the process really spawned, not when the launch failed.
- `scripts/pi-harness-timer.py`: ruff was failing on it since it was added
  (17 errors: `%`-format, long lines, unused variable). Formatting only, no
  behaviour change; `ruff check .` is green again.
- Docs: `README.md` (short section), `scripts/README.md` (who starts it).
- Files: `src/opencode_manager/harness_timer.py`,
  `src/opencode_manager/launcher.py`, `scripts/pi-harness-timer.py`,
  `tests/unit/test_harness_timer.py`, `tests/unit/test_launcher.py`,
  `README.md`, `scripts/README.md`, `changelog.md`.
- Verification: `scripts/verify.ps1` — 397 passed, 5 skipped, ruff clean.
  Live: `opm launch` with `"enabled": true` and a fake opencode that waits —
  the countdown appeared ~1 s after launch (screenshot in `logs/screenshots/`),
  and no window appeared with `"enabled": false`. Shipped config is unchanged
  (`enabled: false`, `seconds: 30`).
