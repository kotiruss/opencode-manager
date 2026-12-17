# Scripts

Developer and maintenance utilities. User-facing entrypoints stay at the project root
(`setup_venv.bat`, `start.bat`, `start_wt.bat`, `launcher.cmd`) and in `bin\` (`opm.cmd`).

**Rule:** do not import from here into `src/`. These are standalone tools.

## install.ps1

Adds or removes the `bin\` directory (which contains `opm.cmd`) in the user `PATH`.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -AddToPath
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -RemoveFromPath
```

## test.bat

Runs `pytest` from the project root and pauses at the end. For humans; do not use in
automation.

## verify.ps1

Deterministic gate: runs `pytest` and `ruff check .` with the project `.venv`. Note: full
`ruff check .` currently reports pre-existing style errors in `launcher/`; `ruff check src tests`
passes.
