# Proposed files

This folder holds drafts that are **not active** by default.

- `deep-reviewer.md` — draft of a read-only reviewer subagent. It is not installed:
  `.opencode/agents/deep-reviewer.md` does not exist in the repository.
- `AGENTS.project.md` — obsolete draft of project rules. The active rules file is
  `AGENTS.md` in the repository root; do not overwrite it with this draft without an
  explicit decision.

## Install the reviewer manually

If you have decided to enable the reviewer, copy only the draft agent file and restart
OpenCode:

```powershell
New-Item -ItemType Directory -Force .opencode\agents | Out-Null
Copy-Item docs\proposed\deep-reviewer.md .opencode\agents\deep-reviewer.md
```

## Already active

- `AGENTS.md` — project rules at the repository root.
- `scripts/verify.ps1` — pytest + ruff check . gate (currently red on pre-existing
  `launcher/` ruff errors; `ruff check src tests` is clean).
- `docs/AGENT_WORKFLOW.md` — workflow description.
- `docs/proposed/*` — this staging area.

## Do not

- Do not copy `docs\proposed\AGENTS.project.md` over the active `AGENTS.md` unless the
  rules are intentionally being replaced.
- Do not copy these files with shell tricks that bypass a permission deny. A human
  runs the copy commands.
- Do not add external skill catalogs or MCP servers without review.
