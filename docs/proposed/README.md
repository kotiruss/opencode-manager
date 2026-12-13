# Proposed protected files

These files are staged here because the active OpenCode permissions deny
`edit` for `*AGENTS.md` and `*.opencode/*`. The agent must not bypass that
deny. Review the content, then copy it manually from the project root.

## Copy

```powershell
Copy-Item docs\proposed\AGENTS.project.md AGENTS.md

New-Item -ItemType Directory -Force .opencode\agents | Out-Null
New-Item -ItemType Directory -Force .opencode\skills\opm-auditor-review | Out-Null

Copy-Item docs\proposed\deep-reviewer.md .opencode\agents\deep-reviewer.md
Copy-Item docs\proposed\opm-auditor-review.SKILL.md `
  .opencode\skills\opm-auditor-review\SKILL.md
```

After copying, restart OpenCode or reload the session so the new agent and
skill are discovered.

## Already active

- `scripts/verify.ps1` — pytest + ruff gate.
- `docs/AGENT_WORKFLOW.md` — workflow description.
- `docs/proposed/*` — this staging area.

## Do not

- Do not copy these files with shell tricks that bypass the permission deny.
  A human runs the copy commands.
- Do not add external skill catalogs or MCP servers without review.
