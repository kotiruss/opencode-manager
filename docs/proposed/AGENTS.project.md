# AGENTS.md — OpenCode Manager (OPM)

> **Obsolete draft.** The active project rules are in `AGENTS.md` at the repository
> root. Do not copy this file over it without an explicit decision.

Project rules. Global rules from `~/.config/opencode/AGENTS.md` apply in addition; on
conflict the stricter rule wins.

## 1. Project and commands

OPM is a Windows launcher and project manager for OpenCode. Python 3.11, `rich`,
`textual`.

- Tests: `.venv\Scripts\python.exe -m pytest -q`
- Linter: `.venv\Scripts\python.exe -m ruff check .`
  (currently red on pre-existing style errors in `launcher/`; `ruff check src tests` is clean)
- Full gate: `powershell -ExecutionPolicy Bypass -File .\scripts\verify.ps1`
  (currently fails for the same `launcher/` ruff errors)

`scripts\test.bat` is for humans: it does `pause`. Do not use it in automation. If `.venv` is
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

The reviewer is not installed by default; see `docs/proposed/README.md` before relying
on this section.

Delegate an independent review on any of:

- tests failed again after one fix attempt;
- touched: `launcher.py`, `processes.py`, `config/paths.py` or permission rules;
- the diff changes more than 3 files or more than 150 lines;
- the task is about threads, processes, timeouts, cancellation, lifecycle or race
  conditions;
- the task is about security: command execution, path checks, secrets, access rights;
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

- Load a skill via the `skill` tool only when relevant.
- Do not connect external skill directories and MCP servers without explicit human
  permission. Do not install skills automatically.
- Store a new skill in `.opencode/skills/<id>/SKILL.md`, with a specific description and
  verified commands.

## 6. Security boundaries

- Never read or print `.env`, `global.env`, keys, `service.json` and other secret stores.
- Do not weaken permission rules: the `deny` block goes last, do not add a broad `allow`
  after it.
- Do not log or send out secrets, keys and contents of protected files.
- Tests must not call the real network.
