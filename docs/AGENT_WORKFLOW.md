# Agent workflow

Minimal escalation scheme for OPM. No external skill catalogs, no MCP, no
automatic installation of third-party `SKILL.md` files.

## Status

`AGENTS.md`, `scripts/verify.ps1` and this document are active at the repository
root. The reviewer draft `docs/proposed/deep-reviewer.md` is **not installed**:
until it is copied to `.opencode/agents/deep-reviewer.md` (see
`docs/proposed/README.md`), the reviewer will not be discovered.

`docs/proposed/AGENTS.project.md` is an obsolete draft and must not be copied over
the active `AGENTS.md` without an explicit decision.

## Components

| File | Purpose |
| --- | --- |
| `AGENTS.md` | Active project rules, definition of done, objective escalation triggers |
| `scripts/verify.ps1` | Gate script: pytest + ruff check . (currently red on pre-existing `launcher/` ruff errors) |
| `docs/proposed/deep-reviewer.md` | Draft read-only reviewer, not installed |

## How it works

1. The main agent receives a task and works in the usual mode.
2. Before touching the launcher, processes, path handling or other
   security-sensitive code, it follows the rules in `AGENTS.md`.
3. If a trigger from `AGENTS.md` fires and the reviewer is installed, it calls the
   `deep-reviewer` subagent and passes the goal, the diff and the test output; if the
   reviewer is not installed, state that it is unavailable.
4. The reviewer only reads code and returns findings with `file:line`.
5. The main agent makes the fixes itself and runs the gate.
6. A task counts as done with green `pytest` and no new `ruff` failures relative to the
   baseline (see Status for the pre-existing `launcher/` errors).

## Triggers

- tests failing again after one fix attempt;
- changes to `launcher.py`, `processes.py`, `config/paths.py` or permission rules;
- a diff over 3 files or 150 lines;
- concurrency, processes, timeouts, cancellation, race conditions;
- security: command execution, path checks, secrets, permissions;
- the root cause is still unclear after one pass;
- a direct request from a human.

Typos, documentation and simple local edits do not need the reviewer.

## Example call

```text
Use the deep-reviewer subagent.

Goal: <verbatim goal>
Changed files: <list>
Diff: <git diff --stat and the essential fragments>
Tests: <command and output>
Questions:
- Can the change break fail-closed behaviour?
- Is there a race condition in the process lifecycle?
```

## Gate

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\verify.ps1
```

The script runs `pytest -q` and `ruff check .` from the project root. A non-zero
exit code means the task is not ready. At the moment `pytest` is green, but full
`ruff check .` still reports pre-existing style errors in `launcher/`; `ruff check
src tests` is clean.

## Limitations

- The reviewer does not edit files and does not run commands. This rules out
  competing edits and bypassing the review process.
- Reviewer findings are not truth: they must be verified against the code and the
  tests.
- Delegation costs money and time. That is why it is tied to objective triggers
  rather than to the model's self-assessment.
- If the main agent runs on the same model as the reviewer's `model:`, the
  independence is formal. Specify another model for real independence.
- New skills and MCP servers are added only manually and only after reviewing
  their content. Third-party `SKILL.md` files may contain prompt injection.
- These files do not change the global `~/.config/opencode`.
