@echo off
setlocal
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

for %%I in ("%~dp0..") do set "OPM_ROOT=%%~fI"
set "OPM_SRC=%OPM_ROOT%\src"
set "OPM_VENV_PY=%OPM_ROOT%\.venv\Scripts\python.exe"

rem Prefer the local virtual environment created by setup_venv.bat.
if exist "%OPM_VENV_PY%" (
    set PY="%OPM_VENV_PY%"
    goto :run
)

if defined PYTHONPATH (
    set "PYTHONPATH=%OPM_SRC%;%PYTHONPATH%"
) else (
    set "PYTHONPATH=%OPM_SRC%"
)

set "PY="
py -3.11 --version >nul 2>&1 && set "PY=py -3.11"
if not defined PY (
    py -3 --version >nul 2>&1 && set "PY=py -3"
)
if not defined PY (
    python --version >nul 2>&1 && set "PY=python"
)
if not defined PY (
    echo [ERROR] Python 3 not found. Install it from python.org or the Microsoft Store.
    exit /b 1
)

:run
%PY% -c "import opencode_manager" >nul 2>&1
if errorlevel 1 (
    if exist "%OPM_VENV_PY%" (
        echo [ERROR] Package 'opencode_manager' is not installed in .venv.
        echo         Run setup_venv.bat to rebuild the environment.
    ) else (
        echo [ERROR] TUI dependencies are missing.
        echo         Run setup_venv.bat once to create .venv and install them.
        echo         Or install manually: python -m pip install -e ".[dev]"
    )
    exit /b 1
)

set "OPM_OLD_CP="
for /f "tokens=2 delims=:" %%C in ('chcp') do set "OPM_OLD_CP=%%C"
set "OPM_OLD_CP=%OPM_OLD_CP: =%"
chcp 65001 >nul 2>&1

%PY% -m opencode_manager %*
set "RC=%errorlevel%"
if defined OPM_OLD_CP chcp %OPM_OLD_CP% >nul 2>&1
exit /b %RC%
