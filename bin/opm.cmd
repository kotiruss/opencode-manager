@echo off
setlocal
chcp 65001 >nul 2>&1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

for %%I in ("%~dp0..") do set "OPM_ROOT=%%~fI"
set "OPM_SRC=%OPM_ROOT%\src"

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

%PY% -c "import opencode_manager" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Package 'opencode_manager' not found in "%OPM_SRC%".
    echo         Check that the repository is intact.
    exit /b 1
)

%PY% -m opencode_manager %*
set "RC=%errorlevel%"
exit /b %RC%
