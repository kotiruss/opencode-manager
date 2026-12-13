# OPM agent workflow

## Pipeline and changelog

- `pipeline.md` is the interactive task queue. Read it before starting work.
- Before starting a task, change its status to `IN PROGRESS` and add the agent/session identifier next to it. This prevents another agent from starting the same task.
- While working, update the task entry if the scope or acceptance criteria changes.
- When a task is complete, remove it from the active queue and append a detailed entry to `changelog.md`: date, task ID, what changed, files, tests, and any follow-up.
- Never silently delete a completed task. The changelog is the permanent record.
- Keep task IDs stable (`OPM-001`, `OPM-002`, ...).

## Status values

- `TODO` — ready to start.
- `IN PROGRESS` — claimed by an agent; do not start it.
- `BLOCKED` — cannot continue; record the blocker and the next action.
- `DONE` — must be moved to `changelog.md` in the same turn.

## Security

- Never read `.env` or `.env.*`, `global.env`, `global.env.keys`, `service.json`, or any credential store.
- Never put decrypted credentials in logs, task entries, changelog entries, prompts, or commit messages.
- OpenRouter and Google AI Studio credentials are separate namespaces. Never pass one provider's key to the other provider.
