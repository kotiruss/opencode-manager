---
name: atomic-json-state-with-backups
description: Use when a desktop or CLI app stores settings or state in a JSON file and must survive crashes, concurrent instances, corrupted files, and schema upgrades. Covers atomic temp-fsync-replace writes, rotating backups, a cross-platform file lock with timeout, corrupt-file quarantine, optimistic reloads, transactional rollback, and schema version refusal.
---
# Atomic JSON State with Backups

## When to use
- An app persists projects, settings, counters, or queues in one JSON file.
- Two instances may edit the same file, or a crash mid-write must not truncate state.
- A user edit may be corrupt, and the app must preserve the evidence and fail clearly instead of silently resetting to defaults.
- The schema changes between releases while older files still need to open.

## Why it is universally useful
Naive `json.dump(open(path, "w"))` truncates the file before writing, loses everything on crash, and produces half-written JSON under concurrent access. A small store with atomic replace, rotated backups, a real lock, and version checks gives every desktop tool, CLI, and local service durable state without a database.

## Procedure
1. Define the file family next to `<name>.json`: `<name>.json.bak`, `.bak.1` … `.bak.N`, `.lock`, and quarantine copies `<name>.json.corrupt-<UTC timestamp>`. Reference constants: `BACKUP_COUNT = 5`, `LOCK_TIMEOUT_SECONDS = 5.0`, `LOCK_POLL_SECONDS = 0.05`.
2. Load defensively (`storage/json_store.py`):
   - Missing file: return `copy.deepcopy(default)` so callers cannot mutate the shared default.
   - `json.JSONDecodeError` or `UnicodeDecodeError`: copy the bad file to a quarantine path and raise `StoreError` that names the copy. Reuse an existing `.corrupt-*` file whose size and bytes are identical, and add `-1`, `-2` suffixes if the timestamp name already exists. Never silently fall back to defaults.
   - Other `OSError`: raise `StoreError`; do not treat an unreadable file as missing.
3. Save atomically:
   - `path.parent.mkdir(parents=True, exist_ok=True)`.
   - If `backup=True` and the file exists: rotate first. For `index` from `backup_count - 1` down to `1`, move `.bak.<index>` to `.bak.<index + 1>` with `os.replace`; move `.bak` to `.bak.1`; then `shutil.copy2(path, backup_path)`. Log rotation `OSError` as a warning, not a failure.
   - Write to `<name>.json.<pid>.tmp` with `json.dump(data, ..., ensure_ascii=False, indent=2)`, append `"\n"`, call `flush()` and `os.fsync(handle.fileno())`, close, then `os.replace(tmp, path)`.
   - In `finally`, remove the temp file if it still exists. Wrap `OSError` into `StoreError`.
   - Use `backup=False` for technical updates that are not user edits (launch counters), so user add/edit/delete actions still rotate meaningful backups.
4. Lock read-modify-write transactions:
   - Open `<name>.json.lock` with `"a+b"`; if its size is 0, write one byte (`b"\0"`) and flush; seek to 0.
   - On Windows call `msvcrt.locking(fileno, msvcrt.LK_NBLCK, 1)`; elsewhere `fcntl.flock(fileno, fcntl.LOCK_EX | fcntl.LOCK_NB)`.
   - Poll every 0.05 s until a monotonic deadline (`5.0` s default), then raise `StoreError`. Release with `LK_UNLCK` / `LOCK_UN` in `finally`.
   - `load()` and `save()` are not self-locking; wrap the whole transaction in `with store.locked():`.
5. Coordinate instances and roll back memory (`services/projects.py` reference):
   - Signature is `(st_mtime_ns, st_size)`; return `None` when missing and `(-1, -1)` on stat errors.
   - `refresh()` reloads only when the signature changed (another instance wrote); after own saves update the stored signature.
   - Transaction: `with locked(): reload(); result = mutate(); try: save(backup=backup) except StoreError: reload(); raise; signature = store.signature(); return result`. The reload in `except` restores disk state into memory instead of leaving half-mutated data.
6. Version the schema:
   - Store top-level `"version": DATA_VERSION` (reference value 2).
   - Refuse `bool`, non-int, or `< 1` versions with `StoreError`; refuse `version > DATA_VERSION` without modifying the file and tell the user to update the app.
   - Migrate older or missing versions in memory only (`data["version"] = DATA_VERSION`); preserve unknown fields; add missing collections (`projects: []`), reject wrong types, skip malformed entries, and clear dangling references (`last_selected_id`).

## Pitfalls
- Rotating backups after the write destroys the last good copy; rotate before replacing the file, and only when a previous file exists.
- Do not call `os.replace` from a temp file on another drive or directory; keep the temp file next to the target.
- A lock file needs at least one byte for `msvcrt.locking` on Windows; write the sentinel byte after opening.
- Do not silently reset state on invalid JSON; quarantine the evidence and surface an error UI or message.
- Keep an in-memory migration out of the old file until the next real save; read-only inspection must not rewrite data.

## Verification
- Reference unit tests (`opencode manager`): `tests/unit/test_storage.py` (11 tests: independent default, roundtrip, corrupt backup and error, identical corrupt file not copied twice, new corrupt content gets its own copy, `save(backup=False)` keeps rotation, signature changes, read error is not default, rotation, failed save keeps previous file, UTF-8 output) and `tests/unit/test_projects.py` (27 tests: unknown fields preserved, two services merge changes, save failure rolls back memory, newer/invalid version refused, old or missing version migrated in memory, refresh picks up another instance, `mark_launched` does not rotate backups, add/edit/delete still rotate backups).
- Run: `.\.venv\Scripts\python.exe -m pytest tests/unit/test_storage.py tests/unit/test_projects.py -q`.
