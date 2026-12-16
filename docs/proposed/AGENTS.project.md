# AGENTS.md — OpenCode Manager (OPM)

Project rules. Global rules from `~/.config/opencode/AGENTS.md` apply in addition; on
conflict the stricter rule wins.

## 1. Project and commands

OPM is a Windows launcher and project manager for OpenCode. Python 3.11, `rich`,
`textual`, `python-dotenvx`; the command auditor works through OpenRouter, and permissions
are intercepted by an OpenCode JS plugin.

- Tests: `.venv\Scripts\python.exe -m pytest -q`
- Linter: `.venv\Scripts\python.exe -m ruff check .`
- Full gate: `powershell -ExecutionPolicy Bypass -File .\scripts\verify.ps1`

`test.bat` is for humans: it does `pause`. Do not use it in automation. If `.venv` is
missing — ask the human to run `setup_venv.bat`, do not create the environment yourself.

## 2. Definition of done

1. Record the baseline before edits: tests and linter.
2. After edits actually run tests and linter. Never write "checked" if the command was not
   run.
3. No new failures relative to the baseline. If the baseline is unavailable — target tests
   are green, the limitation is stated in the report.
4. For a behaviour change, a regression test is added that fails without the production
   fix.
5. Do not weaken existing tests, asserts, `skip`/`xfail` and thresholds.
6. Report: files, commands, baseline, result, risks, open questions.

## 3. When escalation to `deep-reviewer` is mandatory

Delegate an independent review on any of:

- tests failed again after one fix attempt;
- touched: `src/opencode_manager/auditor*.py`,
  `src/opencode_manager/plugins/opm-permission-auditor.js`, `launcher.py`, `processes.py`,
  `config/paths.py` or permission rules;
- the diff changes more than 3 files or more than 150 lines;
- the task is about threads, processes, timeouts, cancellation, lifecycle or race
  conditions;
- the task is about security: command execution, path checks, redaction, secrets, access
  rights;
- the root cause is unclear after one investigation pass;
- the human explicitly asked for an independent review.

Do not delegate: typos, documentation, formatting, simple local edits with an obvious
cause.

## 4. Delegation contract

Call the `deep-reviewer` subagent via the `subagent` tool. Pass:

- the exact task goal;
- the list of changed files and `git diff --stat`;
- meaningful diff fragments or a path to them;
- test and linter output;
- specific questions to answer.

The reviewer is read-only. It does not edit files, does not run a shell and does not use
the network. The main agent makes fixes. Do not run two agents that may edit the same
files in parallel.

Reviewer findings are advisory. Verify each against code and tests; do not apply blindly
and do not accept "looks fine" without `file:line` references.

## 5. Skills

- `opm-auditor-review` — before edits to the auditor, permission plugin, launcher,
  processes and redaction.
- Load a skill via the `skill` tool only when relevant.
- Do not connect external skill directories and MCP servers without explicit human
  permission. Do not install skills automatically.
- Store a new skill in `.opencode/skills/<id>/SKILL.md`, with a specific description and
  verified commands.

## 6. Security boundaries

- Never read or print `.env`, `global.env`, keys, `service.json` and other secret stores.
- Do not weaken permission rules: the `deny` block goes last, do not add a broad `allow`
  after it.
- The auditor must stay fail-closed: no analysis — no auto-approval. Auto-approval only on
  an exact `Risk: LOW` verdict; an error, reasoning-only and a timeout are not approval.
- Do not log or send out secrets, keys and contents of protected files; do not disable
  redaction.
- Do not bypass the review UI, timeouts, file and size limits.
- Tests must not call live OpenRouter or the real network.
