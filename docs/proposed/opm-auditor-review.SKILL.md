---
name: OPM Auditor Review
description: Review changes to the OPM command auditor, permission plugin, launcher, process lifecycle, path validation, and secret redaction. Use before editing auditor*, plugins/opm-permission-auditor.js, launcher.py, processes.py, or permission rules.
---

# OPM Auditor Review

## When to use

Before changing code that touches:

- `src/opencode_manager/auditor*.py`;
- `src/opencode_manager/plugins/opm-permission-auditor.js`;
- `launcher.py`, `processes.py`, `interrupts.py`;
- `config/paths.py`, `services/validator.py`;
- permission rules, redaction, timeouts and file read limits.

## Module map

- `auditor.py` — OpenRouter request, verdict parsing, cache, redaction.
- `auditor_cli.py` — CLI wrapper around the auditor.
- `auditor_context.py` — context collection: files, archives, PDFs, images,
  size limits.
- `auditor_window.py` — Textual/tkinter UI, decisions, auto-reject timer.
- `plugins/opm-permission-auditor.js` — intercepts OpenCode permission requests
  and passes the full command text to the bridge.
- `launcher.py` — launching OpenCode, version, environment, managed overlay.
- `processes.py` — processes, pipes, termination, timeouts.
- `config/paths.py` — paths, normalization, protected directories.

Exact details and invariants are in `README.md`, sections "OPM command
auditor", "Review UI", "Extra context", "OpenRouter credentials", "Script
inspection", "Permission behavior and limits".

## Invariants that must not break

1. **Rule order.** The last matching rule wins. A broad `allow` goes first,
   `deny` goes last. Do not add an `allow` after a protective `deny`.
2. **Fail-closed.** No analysis, an OpenRouter error, a timeout or a
   reasoning-only response is not an auto-approval. The request stays with the
   human.
3. **Auto-approval.** Only on the exact verdict `Risk: LOW` with no analysis
   error. Medium, high and unknown risk mean a manual decision.
4. **Auto-reject.** On timeout a `reject` is sent plus a short message to the
   agent: the command was not executed because the automatic check considered
   it unsafe.
5. **Secrets.** Do not read or send `.env`, `global.env`, keys, `service.json`,
   credential stores. Redaction is best-effort, but it must not be turned off.
   Keys and request bodies with secrets never reach the logs.
6. **Full command text.** The plugin passes the raw `command` from the tool
   call, not just the scanner resources; otherwise heredoc/stdin bodies are
   lost.
7. **Limits.** Context: 6 files, 48 KiB per file, 96 KiB total. Auto-read:
   6 files, 32 KiB per file, 64 KiB total. Text — up to 18,000 characters.
   Do not trust client limits; recompute them on the bridge side.
8. **Stale results.** The analysis generation number keeps an old response from
   overwriting a new one.
9. **UI environment.** Strict variable allowlist; API keys and Dotenvx keys are
   not passed to the review window.
10. **Tests.** Do not hit the live OpenRouter; mock the network and time.

## Workflow

1. Read `README.md` and the affected modules.
2. Run the baseline: `pytest -q` and `ruff check .`.
3. State which invariant may break.
4. Make the minimal change.
5. Add a regression test that fails without the change.
6. Run `scripts/verify.ps1`.
7. Check that deny/ask rules, redaction, timeouts and fail-closed behaviour are
   not weakened.
8. On a trigger from `AGENTS.md`, hand the diff and the test output to
   `deep-reviewer`.

## Typical mistakes

- Taking a model response with reasoning only for a finished verdict.
- Treating an `allow` as safe because it is "narrow", yet placing it after a
  `deny`.
- Logging `command` together with parameters that contain tokens.
- Trusting client-side file and size limits.
- Forgetting symlinks/reparse points when validating a path.
- Comparing paths without normalizing case and 8.3 names.
- Weakening a test instead of fixing the behaviour.
- Adding a network call to a unit test.

## Report

State: affected invariants, files, baseline, commands, test result, risks, and
whether an independent review is needed.
