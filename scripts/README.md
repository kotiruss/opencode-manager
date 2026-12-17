# Scripts

Developer and maintenance utilities. User-facing entrypoints stay in the project root:
`setup_venv.bat`, `start.bat`, `start_wt.bat`, `launcher.cmd`, and `bin\opm.cmd`.

**Rule:** do not import from here into `src/`. These are standalone tools.

## install.ps1

Adds or removes `bin\opm.cmd` from the user `PATH`.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -AddToPath
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -RemoveFromPath
```

## test.bat

Runs `pytest` from the project root and pauses at the end. For humans; do not use in
automation.

## verify.ps1

Deterministic gate: runs `pytest` and `ruff check .` with the project `.venv`.
