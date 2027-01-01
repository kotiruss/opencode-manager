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

### 2026-12-17 — remove the command auditor

- Removed the OPM command auditor completely: `src/opencode_manager/auditor*.py`,
  the OpenCode permission plugin, auditor tests, `scripts/gemini_speed_probe.py`
  and the auditor review skill.
- `launcher.py` no longer loads auditor settings, installs/removes the global
  plugin, checks the OpenCode version or injects approval policies. It only
  keeps the temporary exit keybind overlay for OpenCode.
- Dropped the `python-dotenvx` dependency and plugin package data from
  `pyproject.toml`; setup no longer checks Dotenvx.
- Rewrote `README.md` around the project manager/launcher and removed auditor
  instructions from `docs/`.
- Verification: `pytest -q` — 211 passed; `ruff check src tests` — clean.

### 2026-12-17 — cleanup objective junk

- Removed root release archives (`opm.zip`, `opencode manager opm.zip`) and
  misleading empty `.env.example`.
- Removed leftover auditor runtime data (`data/state/auditor_*.json*`).
- Removed unused template directories `data/db`, `data/media`, `data/temp`;
  `data/README.md` now documents only `state/` and `logs/`.
- Removed generated caches, bytecode, old launcher runtime versions/pointers
  and logs. Kept real user data (`data/state/projects.json*`).
- `.gitignore` now ignores `*.zip` and no longer lists removed template dirs.
- Verification: `pytest -q` — 211 passed; `ruff check src tests` — clean.

### 2026-12-17 — reorganize scripts

- Removed the leftover full-screen countdown feature completely, including its
  scripts, runtime module, tests, docs and historical changelog entries.
- `launcher.py` no longer imports or schedules it; `launch_opencode` passes
  `on_start` straight to `_run`.
- Moved root developer utilities into `scripts/`: `test.bat` (now runs from
  the project root) and `install.ps1` (now resolves `bin/` from its parent
  folder). User-facing entrypoints stay at the root.
- Rewrote `scripts/README.md` to document `install.ps1`, `test.bat` and
  `verify.ps1`; updated `README.md` and `docs/proposed/AGENTS.project.md`.
- Verification: `pytest -q` — 190 passed; `ruff check src tests` — clean;
  `scripts/install.ps1` without arguments reports the correct `bin` path.

### 2026-12-17 — make markdown docs truthful

- `AGENTS.md`: removed the missing `pipeline.md` task-queue workflow, the obsolete
  OpenRouter/Gemini credential note and the `.env.example` mention; documented that
  `origin/vm` is an old remote branch separate from `main`; pointed the skills
  commands at the existing global `skills.js`.
- `docs/AGENT_WORKFLOW.md` and `docs/proposed/README.md`: corrected the status of
  `AGENTS.md` (active at the root, not staged in `docs/proposed/`) and of the
  reviewer draft (not installed); marked `AGENTS.project.md` as an obsolete draft;
  noted the currently red full `ruff check .` gate and its pre-existing `launcher/`
  errors.
- `data/README.md` now states which files are actually tracked; `scripts/README.md`
  accurately describes entrypoint locations, what `install.ps1` modifies and the
  `verify.ps1` status.
- `docs/proposed/deep-reviewer.md`: removed stale `.env.example` allow rules and
  updated the model id to `deepseek-v4.1-flash-1214`.
- Verification: `pytest -q -p no:cacheprovider` — 190 passed; `ruff check src tests` —
  clean; no remaining stale `.md` claims in the active docs.

### 2027-01-01 — add six project skills

- Added six reusable project skills under `skills/`:
  `windows-job-object-terminal-cleanup.md`, `atomic-json-state-with-backups.md`,
  `portable-windows-path-input.md`, `tkinter-picker-in-subprocess-for-tui.md`,
  `layout-independent-russian-hotkeys.md`, `windows-cmd-shim-safe-spawn.md`.
- Added `skills/README.md` with apply triggers, universal benefit notes and
  verification references for every skill. The same files and index entries were
  mirrored in the shared workspace skills directory.
- Files: `skills/README.md`, `skills/windows-job-object-terminal-cleanup.md`,
  `skills/atomic-json-state-with-backups.md`, `skills/portable-windows-path-input.md`,
  `skills/tkinter-picker-in-subprocess-for-tui.md`,
  `skills/layout-independent-russian-hotkeys.md`,
  `skills/windows-cmd-shim-safe-spawn.md`, `changelog.md`.
- Verification: `python -m compileall -q src tests` — exit 0; `pytest -q` from
  `.venv` — 190 passed.
- Follow-up: none.
