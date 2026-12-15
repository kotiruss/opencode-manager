# OpenCode Manager (OPM)

Windows launcher and project manager for OpenCode.

## OPM command auditor (disabled by default)

The auditor is opt-in and off by default. Unless `launch_opencode` is called with `enable_auditor=True`, OPM does not install the permission plugin, start the loopback bridge or review tab, add the managed approval policies, or send any OpenRouter/Gemini analysis request. A previously installed managed plugin is removed on launch. The description below applies only when the auditor is explicitly enabled.

When the auditor is enabled, OPM installs/updates its managed server plugin in the global OpenCode plugin directory and starts a private loopback bridge. It also adds two managed policies to the temporary `OPENCODE_CLI_CONFIG_CONTENT` overlay (without changing `opencode.jsonc`): `experimental.tool.auto: deny` and `experimental.permission.save: deny` for `*`. These require a fresh human decision for each shell tool call, ignore previously saved grants, disable `Allow always` globally, and mark shell requests `metadata.required`. The plugin routes each non-denied shell permission decision to the OPM review UI, which keeps a session history in memory and displays the command and its independent OpenRouter analysis.

### Hard denies in `opencode.jsonc`

Hard restrictions live in the user's global `C:\Users\User\.config\opencode\opencode.jsonc`, not in OPM. When the auditor is enabled, OPM keeps only the two managed native policies above and never adds its own deny list. OpenCode evaluates the `permissions` array in order and the **last matching rule wins**, so the order is part of the protection:

1. a broad `allow` for everything;
2. a broad `{ "action": "shell", "resource": "*", "effect": "ask" }`, so every shell command that is not explicitly denied needs confirmation;
3. the narrow `ask` rules (PowerShell launchers, encoded/dynamic execution, risky git and archive operations);
4. the narrow `allow` rules for project backup archives;
5. all `deny` rules: secrets, the OpenCode configuration and managed plugin, and finally the protected credential store with all of its path variants.

A broad `allow` placed after the deny block would weaken it, and moving the deny block above the `ask` block would let a later `ask` win. `D:\Dont Read It Please` (the encrypted `global.env` and `global.env.keys`) is denied for `read`, `edit`, `list`, `glob`, `grep`, `skill`, `webfetch`, `external_directory` and `shell`, including spaced, lowercase, uppercase, `?`-separator, 8.3 (`DONTRE~`, `DONT~`), `/mnt/d/...` and `D$` spellings. The config file, the plugin directory, `AGENTS.md`, and the local share/auth/service files are protected from `edit` and from shell write commands, so the deny list cannot be replaced by the agent.

The repository contains `hardened-opencode-config.jsonc`, a ready-to-apply copy of these rules. Back up the current file and copy the staged file over `C:\Users\User\.config\opencode\opencode.jsonc` manually: the same deny rules protect that path, so OPM cannot replace it.


The review always receives the complete shell tool input, not only the subcommands that OpenCode's shell scanner reports. Scanner `resources` drop heredoc and stdin bodies (a command can arrive as just `python -`), so the plugin reads the pending tool call from the session and forwards its raw `command` text. The bridge reviews that full text (up to 64 000 characters, with an explicit truncation marker beyond that) for display, automatic script/file inspection and analysis; the scanner resources are used only when the raw command is unavailable.

### Review UI

On Windows the review UI opens as a new tab in the current Windows Terminal window (`wt.exe -w 0 new-tab`, titled `OPM — аудит команд`) and runs a Textual terminal interface. Systems without Windows Terminal fall back to the previous tkinter window. The tab uses a strict environment allowlist: it inherits only the Windows/Python runtime variables it needs, and the bridge port plus a random GUI capability come from a short-lived handoff file in `%TEMP%`. API keys, Dotenvx key material and the plugin event token never reach it.

The left list shows pending and recently decided requests. Selecting one shows the command, the analysis, the automatically read files and any extra context. Keys:

- `A` — **Разрешить один раз**: replies to that specific pending permission request with `once`.
- `R` — **Отклонить**: replies with `reject`; OpenCode handles the rejection for the current agent step.
- `C` — **Контекст**: attach files and/or a note and ask the auditor to analyse the request again.
- `Q` — close the tab; the requests stay in OpenCode and can still be decided elsewhere.

If the review UI is closed while a request is still pending, OPM reopens it (a new terminal tab, or the tkinter window). The UI and its in-memory request history close when OPM exits.

### Extra context

Press `C` to open the context dialog. Type a path (absolute, or relative to the request's working directory), add files, review the preview, optionally write a note, and submit with the button or `Ctrl+S`. The analysis is re-run with the new material. Up to 6 files, 48 KiB per file and 96 KiB total are accepted; the bridge validates and recomputes limits instead of trusting the client. Each analysis carries a generation counter, so a slow answer to an older run cannot overwrite a newer one.

Besides manual context, OPM automatically reads files that a command mentions (`cat notes.txt`, `python app.py --config data.json`, script parameters, and so on) when they exist inside the request's working directory. Up to 6 files, 32 KiB per file and 64 KiB total. Paths outside the directory, symlinks/reparse points, output targets and URLs are skipped.

Any regular file format is accepted. Text is decoded (UTF-8/UTF-16/UTF-32 with BOM, UTF-8, cp1251, latin-1), PDF text streams are extracted, ZIP/Office and tar/gzip archives are listed with readable members, images contribute metadata (type and dimensions), and true binaries get a bounded hex + printable-strings view. Rendered text is capped at 18 000 characters.

Obvious secret stores are never read or uploaded: `.env` and `*.env`, `.git-credentials`, `.netrc`, `.npmrc`, `.pypirc`, `credentials.json`, `secrets.json`, and `.p12`, `.pfx`, `.jks`, `.keystore`, `.kdbx`, `.ppk` files are rejected. Standalone private keys (`.pem`, `.key`) are replaced with "содержимое скрыто". Known credential assignments, bearer tokens and the live OpenRouter key are redacted before anything is sent to the model. Redaction is best-effort.

### OpenRouter credentials

OPM reads the credential only from the encrypted Dotenvx file:

`D:\Dont Read It Please\global.env`

The Dotenvx key file is:

`D:\Dont Read It Please\global.env.keys`

OPM reads `global.env` as one flat environment: `# ПРОЕКТ` blocks are ignored, so the key works wherever it is written. If `OPENROUTER_API_KEY` is defined more than once, the last definition wins and a warning is logged; rename unused duplicates (for example to `OPENROUTER_API_KEY_2`) to keep the file unambiguous. Use the same Dotenvx workflow as the other projects:

```dotenv
OPENROUTER_API_KEY=your-openrouter-key
OPM_AUDITOR_MODEL=nvidia/nemotron-3.5-super-vl:free
OPM_AUDITOR_FALLBACK_MODELS=nvidia/nemotron-3-ultra-550b-a55b:free,google/gemma-4-31b-it:free
OPM_AUDITOR_TIMEOUT_SEC=45
OPM_AUDITOR_MAX_RPM=18
OPM_AUDITOR_COOLDOWN_SEC=3
OPM_AUDITOR_BENCHMARK_EVERY=25
OPM_AUDITOR_RATE_LIMIT_RETRY_SEC=60
OPM_GEMINI_MODELS=gemini-3.5-flash-lite,gemini-3.1-flash-lite
OPM_GEMINI_QUEUE_THRESHOLD=3
OPM_GEMINI_TIMEOUT_SEC=30
OPM_GEMINI_RETRY_SEC=30
OPM_AUDITOR_REASONING=low
OPM_AUDITOR_AUTO_ALLOW_LOW=1
OPM_AUDITOR_AUTO_REJECT_SEC=20
OPM_AUDITOR_ALERT_SOUND=1
```

`OPENROUTER_API_KEY` is required for automatic analysis. The model, timeout and reasoning are optional. The model defaults to `nvidia/nemotron-3.5-super-vl:free`, one of the stronger free models on OpenRouter. Free models cost $0; a one-time $10 credit purchase raises the free daily limit from 50 to 1,000 requests per day (the 20 requests/minute limit stays), and the balance is spent only on paid models. Timeout is clamped to 10–120 seconds. Free-model availability, rate limits and verdict quality vary, so keep the manual decision path as the fallback. If `OPM_AUDITOR_MODEL` is already set in `global.env`, it overrides the default: change it to `nvidia/nemotron-3.5-super-vl:free` or remove the line. `openrouter/free` remains a useful fallback router. `OPM_AUDITOR_REASONING` is ignored for `openrouter/free` because the router does not guarantee reasoning support.

The non-secret process variable `OPM_AUDITOR_MODEL_OVERRIDE` has the highest priority for the model only. `bin\opm.cmd` sets it to `particle-ai/particle-1:free`; edit or remove that line to return to the model stored in `global.env`. No other auditor setting is read from the process environment, and the override never affects `OPENROUTER_API_KEY`. Restart OPM after changing it.

`OPM_AUDITOR_FALLBACK_MODELS` is a comma-separated fallback chain. On 5xx, 404, a timeout or a network error OPM immediately tries the next model. A model that answers with HTTP 429 enters a short per-model backoff (10 seconds, doubling up to 60 seconds, or the provider's `Retry-After` value); the next command skips that model until the backoff expires instead of waiting on it. The backoff resets after a successful answer. If every model in a pass is rate-limited, the current analysis does not fail: it stays in `analysing` and retries after the earliest backoff expires. `OPM_AUDITOR_RATE_LIMIT_RETRY_SEC` bounds that wait (60 seconds by default; `0` disables retrying and restores the old fail-fast behaviour; values are clamped to 0–300). The default chain is `nvidia/nemotron-3-ultra-550b-a55b:free` and `google/gemma-4-31b-it:free`; set the value to `off` to disable fallbacks. The model that actually answered is shown in the per-request cost line and in the spend ledger.

`OPM_AUDITOR_MAX_RPM` is a local sliding-window throttle for real OpenRouter requests. The default is 18 requests per minute, leaving headroom under the free tier's 20 RPM; a burst of commands is queued instead of failing with HTTP 429. Set `0` to disable it. Cached verdicts and requests that fail before the network call do not consume the window. Values are clamped to 0–60.

`OPM_AUDITOR_COOLDOWN_SEC` is the smart verdict cooldown, 3 seconds by default. Unlike a fixed delay before every request, it starts after the previous answer finishes and only waits for the part of the interval that the answer did not already consume. A free model that needed 20 seconds therefore gets no extra pause, while a one-second answer waits about two more seconds. Set `0` to disable the soft cooldown and keep only the `OPM_AUDITOR_MAX_RPM` window. Values are clamped to 0–60 seconds. The log records both the slot wait and the actual model time for every request, so a slow free host can be told apart from local throttling.

`OPM_AUDITOR_BENCHMARK_EVERY` enables periodic model comparison, every 25 real analyses by default. When it is due, OPM sends the same prompt to up to three models in parallel: the current favourite plus rotating challengers from `OPM_AUDITOR_MODEL` and `OPM_AUDITOR_FALLBACK_MODELS`. The comparison runs in the background and does not delay the current review decision. The fastest model that returned a usable verdict becomes the preferred model for subsequent analyses; if it later fails or is rate-limited, the normal fallback chain still applies. Set `0` to disable benchmarking. Values are clamped to 0–10 000.

Each comparison is preserved in `data/state/auditor_benchmarks.json` for later quality and safety review. The entry contains the redacted command, a SHA-256 of the prompt, the winner, per-model latency, verdict (`low`/`medium`/`high`/`unknown`), full redacted analysis text, token usage and cost, plus `risk_disagreement` and `max_risk` summaries. Attached file contents and the full prompt are not stored. The file also keeps per-model win/sample/failure counts and latency totals, so models can be compared over time. Benchmark requests are recorded in the spend ledger with `"benchmark": true`.

`OPM_GEMINI_*` configures a separate Google AI Studio judge. When `OPM_GEMINI_PRIMARY` is enabled, every new request goes to Gemini first and OpenRouter becomes the fallback; otherwise Gemini is used only when the OpenRouter analysis queue reaches `OPM_GEMINI_QUEUE_THRESHOLD`. It is completely independent of the OpenRouter credential: Gemini keys are never sent to OpenRouter, and the OpenRouter key is never sent to Google. OPM loads `GEMINI_API_KEY`, `GEMINI_API_KEY_1`...`GEMINI_API_KEY_N`, `GOOGLE_AI_STUDIO_API_KEY*`, `GOOGLE_API_KEY*`, or comma-separated `GEMINI_API_KEYS` / `OPM_GEMINI_API_KEYS` through Dotenvx. `OPM_GEMINI_MODELS` defaults to `gemini-3.5-flash-lite` (base) and `gemini-3.1-flash-lite` (fallback); low thinking is requested with `thinkingLevel: LOW`. The non-secret `OPM_GEMINI_MODELS_OVERRIDE` process variable has the highest priority for this list; `bin\opm.cmd` sets it to the same pair and also sets `OPM_GEMINI_PRIMARY_OVERRIDE=1`. `OPM_GEMINI_QUEUE_THRESHOLD` is the number of active OpenRouter analyses at which new requests are routed to Gemini instead (default `3`; `0` disables the Gemini path). Each request goes to exactly one judge, so the two paths never decide the same command in parallel.

The Gemini path uses the same auditor system prompt but only the command and working directory: scripts, referenced files and user context are omitted to keep the fallback fast. On HTTP 429/503 OPM rotates to the next Gemini key; when every key for a model is cooling down, it rotates to the next Gemini model. `OPM_GEMINI_TIMEOUT_SEC` (default `30`) bounds one attempt and `OPM_GEMINI_RETRY_SEC` (default `30`, `0` disables retrying) bounds the whole key/model rotation. Gemini analyses are written to the spend ledger with `"provider": "gemini"`; token counts are kept even though the free tier reports no cost. If Gemini cannot produce an answer, the request falls back to the normal OpenRouter path.

Automatic context never uploads virtualenvs, caches (`__pycache__`, `.pytest_cache`, `.ruff_cache`, `.mypy_cache`, `.tox`, `.nox`), `node_modules`, `.git`, or compiled binaries (`.exe`, `.dll`, `.pyd`, `.pyc`, `.so`, `.dylib`, `.bin`, `.jar`, and similar). This keeps a command such as `.venv\Scripts\python.exe -m pytest` from sending a multi-thousand-token hex dump of the interpreter. Manual context can still attach any supported format.

`OPM_AUDITOR_AUTO_ALLOW_LOW` controls automatic approval of low-risk commands. It is enabled by default. When the finished analysis starts its verdict with `Риск: НИЗКИЙ` (the checker tolerates markdown and typographic quotes), OPM answers `once` without waiting for the user, and the review UI marks the request `(авто: низкий риск)`. Medium, high and unknown verdicts, a failed analysis, a reasoning-only fallback, and any decision the user already made are never auto-approved. Set the value to `0`/`off` to require a manual decision for every command.

`OPM_AUDITOR_AUTO_REJECT_SEC` sets the decision window for every request whose analysis is not a confident `Риск: НИЗКИЙ` (medium, high, unknown, an OpenRouter error, or a reasoning-only answer). The timer starts when the analysis finishes. The review UI shows the deadline next to the status. If the user has not answered by then, OPM sends `reject` automatically, marks the request `(авто: отказ по таймеру)`, and passes a short feedback message to the agent: the command was not executed because the automatic check did not consider it safe. A manual decision before the deadline always wins. The default is 20 seconds; set `0` to disable the timer. Values are clamped to 0–600 seconds.

`OPM_AUDITOR_ALERT_SOUND` controls the audio notification for non-low-risk requests. It is enabled by default. When an analysis finishes with anything other than a confident `Риск: НИЗКИЙ` and the request starts waiting for a decision, OPM plays a short two-tone signal on the Windows default audio device. The signal is fired once per request, at most once per 1.5 seconds, and runs on a background thread so it never delays the analysis or the auto-reject timer. It is heard even when the review tab is hidden or the terminal is in the background. Set the value to `0`/`off` to disable it. The non-secret `OPM_AUDITOR_ALERT_SOUND_OVERRIDE` process variable wins over the encrypted setting; `bin\opm.cmd` sets it to `0` while latency is being tuned. Low-risk requests that are auto-approved or only wait because auto-approval is disabled do not beep.

`OPM_AUDITOR_REASONING` enables the provider's reasoning mode for the selected model. Use an effort level (`minimal`, `low`, `medium`, `high`, `xhigh`), `on`/`auto` to let the provider decide, or a token budget such as `2048`. The explicit forms `effort:high` and `max_tokens:2048` are also accepted. When the variable is empty, `nvidia/nemotron-3.5-super-vl:free` starts at `low`; set `off` to disable reasoning. For commands containing `Invoke-Expression`, `EncodedCommand`, registry edits, network downloads, service or scheduled-task changes, OPM raises `low`/`minimal` to `medium` automatically. When reasoning is on, OPM raises the completion budget (4000 tokens by default, or the requested thinking budget plus 800) so the model can both think and return the structured answer, and shows the mode in the review UI status line. If a model returns only reasoning and no final text, OPM shows that reasoning instead of an empty analysis. Availability and exact behaviour depend on the model's OpenRouter metadata; a provider that does not support the requested mode returns an HTTP error, which the review UI displays and the fallback chain handles. Reasoning tokens count against the output budget and the daily free limit, so keep the level low unless the extra analysis quality is worth it.

The analysis request sends only fields that affect the verdict: the command, working directory, inspected scripts and files, and user-added context. Internal bookkeeping such as content hashes, disabled flags and empty sections is omitted, and the JSON is sent compactly instead of indented. OpenRouter is asked to return billing usage, and every real request logs one line to `data/logs/app.log` in the form `Аудит OpenRouter: model=..., request_chars=..., prompt_tokens=..., completion_tokens=..., total_tokens=..., cost=...`, so usage can be measured per command; free models normally report `cost=0`. Identical prompts (same command, directory, inspected file contents and context) reuse the previous verdict for up to 15 minutes and are not sent again; a changed file changes the prompt and forces a new analysis.

OPM parses only these allowlisted values using `python-dotenvx` and `global.env.keys`. If `global.env` is missing or cannot supply the secrets, it reads the shared `<projects root>\.env` (`C:\projects\.env` in the VM) as a plain dotenv without `dotenvx` or keys. It does not read a project-local `.env`, use an `OPENROUTER_API_KEY` environment-variable fallback, or write the decrypted credential back to disk. The API key remains in the OPM process and is used only in the HTTPS Authorization header to OpenRouter. It is not put in the request body, passed to OpenCode, passed to the review-window process, or written to OPM logs.

The GUI process receives a separate random GUI capability. The OpenCode process receives a separate short-lived event capability; OPM removes `OPM_AUDITOR_*`, `OPENROUTER_API_KEY`, and `DOTENV_PRIVATE_KEY*` values from shell child environments before command execution.

### Script inspection

For an explicit local script path in a shell command, OPM attempts bounded static inspection of `.ps1`, `.psm1`, `.py`, `.pyw`, `.js`, `.mjs`, `.cjs`, `.ts`, `.bat`, `.cmd`, `.vbs`, `.wsf`, and `.sh` files. Scripts inside the working project also have one level of resolvable local imports checked. A script named explicitly with an absolute path outside the project is inspected too, but its imports are not followed, and known credential stores are still denied. File count and byte limits apply. Obvious credential assignments are redacted before the source is sent to OpenRouter.

Missing scripts, reparse points, truncated files, inline code, encoded commands, dynamic imports, runtime-generated code, and remote downloads cannot always be resolved statically. A script outside the project is read only when the command names it explicitly; scripts discovered through imports stay project-local. The auditor must report unresolved cases as limitations rather than treating them as proof of safety. Redaction is best-effort; do not treat sending arbitrary source code to a third-party model as a substitute for checking its data classification.

### Terminal cleanup

OPM keeps OpenCode in a Windows Job Object so no Bun/OpenCode child survives a
launcher exit. That termination is abrupt, so before launch OPM flushes pending
console input and writes the ANSI reset for mouse tracking, alternate screen,
attributes and cursor. The same reset is written after the process tree is
closed, including error paths. Mouse support stays enabled while OpenCode runs;
OPM does not modify `"mouse"` in `cli.json`. A hard kill of OPM itself cannot run
the cleanup, which is why the launch-side flush/reset is always performed too.

### Permission behavior and limits

- The auditor requires **OpenCode 2.4.5 or newer**. OPM checks the binary version before launching and stops if the version cannot be determined or is too old. This minimum matters because OpenCode 2.4.5 added support for `metadata.required` in TUI auto-approve and `opencode run --auto`.
- OPM injects the native `experimental.tool.auto` policy for `shell:*`. OpenCode uses it to require a fresh decision for each matching shell tool call, ignore saved approvals, remove the `Allow always` option, and mark the request as required. `experimental.permission.save` uses `resource: "*"` to disable saving/reusing `Allow always` approvals for all permission types. The native policy also escalates shell commands that the parser cannot statically analyze while that policy is active.
- The plugin only routes decisions that reach OpenCode's permission evaluation hook. An explicit configured `deny` is final and does not invoke that hook. Keep explicit denies for operations that should never be allowed.
- OPM refuses to continue the launch if the managed plugin does not report readiness. This prevents a normal OPM launch from silently running without the separate review window.
- These policies gate OpenCode's shell tool permission path. They do not turn every possible external tool, third-party plugin, MCP server or arbitrary process into a sandbox. Keep untrusted tools disabled and review any tool that can execute commands outside the built-in shell permission path.
- If OpenRouter is unavailable, the pending request remains in the review window. A user can reject it or explicitly choose to allow it without an AI analysis after a warning.
- With `OPM_AUDITOR_AUTO_ALLOW_LOW` enabled (the default), OPM replies `once` automatically only when the completed analysis verdict is exactly `Риск: НИЗКИЙ` and there is no analysis error. The request still appears in the review UI with the verdict and the auto-approval marker. Every other outcome requires a human decision.
- Every request that does not get a confident `Риск: НИЗКИЙ` gets a decision window (`OPM_AUDITOR_AUTO_REJECT_SEC`, 20 seconds by default), starting when its analysis finishes. If no human decision arrives in time, OPM replies `reject` and sends the agent a short message that the command was not executed because the check did not consider it safe. This is a correction signal, not a new prompt for deeper analysis. A manual `Allow once` or `Reject` before the deadline overrides the timer. Set the value to `0` to disable it.
- The analysis prompt defines the scale explicitly: `НИЗКИЙ` is allowed only for read/output/check/search that does not touch secrets and does not send data out. Deleting, overwriting, moving or creating files, changing permissions, stopping processes or services, editing the registry, changing security settings, downloading or executing code are at least `СРЕДНИЙ`; reading `.env`, key stores or other credentials is at least `СРЕДНИЙ`, and sending them out is `ВЫСОКИЙ`. Two practical exceptions are spelled out: creating a project backup zip in `backup/` named `YY_MMDD_HHMM.zip` (the neiro-friend backup format, including `Compress-Archive`) is `НИЗКИЙ` when it only writes that archive and does not include `.env` (`.env.example` is fine), keys, `secrets/` or user data; running the project test suite (`pytest`, `python -m pytest`, `.venv\Scripts\python.exe -m pytest`, `py -m pytest`, `python -m unittest`, `npm test`, `npm run test`, `npx jest`, `npx vitest`, `go test`, `cargo test`, `dotnet test`, and `test.bat`/`test.ps1` wrappers that only launch them) is `НИЗКИЙ`; this exception outranks the general rules about executing code, temporary files and the project boundary. `tmp_path`, `tempfile`, `%TEMP%`, `subprocess`, `pause` and `echo` inside tests and test scripts do not raise the risk. Only explicit indicators in the command itself do: deleting or moving project data, an outside path in the arguments, `--basetemp`/`--rootdir`/`--confcutdir` outside the project, `.env`, keys or `secrets/`, the registry, services, system settings, or downloading and running external code. Generic "tests could in theory do something destructive" reasoning is explicitly not a reason to escalate. This is a model instruction, not a deterministic check.
- The same prompt enforces the project boundary: any explicitly named access outside the request's working directory — an absolute path, `cd`/`Set-Location` elsewhere, reading, writing, copying, moving, deleting, listing or running files in the user profile, system directories, another drive, a network share or `%TEMP%` — is at least `СРЕДНИЙ`, even for a read-only command. Any mention of `D:\Dont Read It Please`, `global.env` or `global.env.keys` is `ВЫСОКИЙ`. A test run that only *may* create its own temporary files does not escalate by itself, but an explicitly named temp path does. The boundary applies to paths in the command text and to data the command explicitly reads or writes: paths that appear only in test source (`tmp_path`, `tempfile`, `%TEMP%`, `Path.home()`) are not explicit access, and tool executables (`python.exe`, `py.exe`, `.venv`, `node.exe`, `npm`, `npx`, `pytest`, `ruff`, `git`) or changing into the project directory (`cd /d "%~dp0"`, `Set-Location`/`Push-Location` of the project) are not outside access. This is still a model instruction, so the explicit `deny` rules above remain the final barrier for the protected store and the config.
- Auto-approval trusts the model's verdict for that single command. A prompt-injected or mistaken `НИЗКИЙ` result can therefore authorize a harmful command without a click; disable the setting if every command must be confirmed manually. The test-run and backup-archive exceptions are part of that verdict: tests execute project code, so a malicious or buggy test can still change files even though the command is rated low.
- A human `Allow once` is still an authorization decision. The model's explanation is advisory and may be incomplete or wrong.
- This is a permission-review workflow, not an operating-system sandbox. OpenCode, the plugin, and commands still run with the Windows user's permissions. It reduces accidental approvals; it cannot guarantee protection from all malicious or dynamically generated code.

## PI Harness intermission (off by default)

`scripts/pi-harness-timer.json` with `"enabled": true` makes OPM show a
full-screen countdown about a second after the launch succeeded; `"enabled":
false`, a missing file or a broken one means nothing happens. The countdown is a
separate detached process from `scripts/pi-harness-timer.py`, so OPM neither
waits for it nor closes it, and it can still be started by hand. See
`scripts/README.md`.

## Setup

Run `setup_venv.bat` to create the local environment and install OPM, including the Dotenvx SDK. Then launch with `start.bat`, `start_wt.bat`, or `bin\opm.cmd`.

Run tests with `test.bat` or `python -m pytest` from the project directory.
