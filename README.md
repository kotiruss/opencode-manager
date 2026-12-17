# OpenCode Manager (OPM)

Windows launcher and project manager for OpenCode.

The interactive UI is currently in Russian.

## Requirements

- Windows 10 or 11
- Python 3.11 or newer
- OpenCode installed and available in `PATH` (or set `OPENCODE_BIN` / pass `--opencode PATH`)

## Setup

Run `setup_venv.bat` to create the local virtual environment and install OPM. Then launch with `start.bat`, `start_wt.bat`, or `bin\opm.cmd`.

To add `bin\opm.cmd` to the user `PATH`:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -AddToPath
```

## Usage

Main commands:

```text
opm                     interactive project menu
opm list [--json]       list saved projects
opm add PATH            add a project
opm edit TARGET         change a project name, path or OpenCode arguments
opm remove TARGET       remove a saved project
opm launch TARGET       launch OpenCode in a project
```

Use `opm --help` for all options. Every saved project can have its own OpenCode arguments (`--arg`).

## Terminal cleanup

OPM keeps OpenCode in a Windows Job Object so no Bun/OpenCode child survives a launcher exit. That termination is abrupt, so before launch OPM flushes pending console input and writes the ANSI reset for mouse tracking, alternate screen, attributes and cursor. The same reset is written after the process tree is closed, including error paths. Mouse support stays enabled while OpenCode runs; OPM does not modify `"mouse"` in `cli.json`. A hard kill of OPM itself cannot run the cleanup, which is why the launch-side flush/reset is always performed too.

## Tests

Run tests with `scripts\test.bat` or `python -m pytest` from the project directory.
