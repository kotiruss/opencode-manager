@echo off
setlocal

rem Create a local virtual environment and install the project with dev tools.
rem Re-run with --recreate to rebuild .venv from scratch.

for %%I in ("%~dp0.") do set "ROOT=%%~fI"
set "VENV=%ROOT%\.venv"
set "VENV_PY=%VENV%\Scripts\python.exe"

if /I "%~1"=="--recreate" (
    if exist "%VENV%" (
        echo [1/4] Removing existing .venv ...
        rmdir /s /q "%VENV%"
        if errorlevel 1 (
            echo [ERROR] Could not remove "%VENV%".
            echo         Close any terminal that uses this environment and retry.
            pause
            exit /b 1
        )
    )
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
    pause
    exit /b 1
)

if not exist "%VENV_PY%" (
    echo [1/4] Creating .venv ...
    %PY% -m venv "%VENV%"
    if errorlevel 1 (
        echo [ERROR] Failed to create the virtual environment.
        pause
        exit /b 1
    )
) else (
    echo [1/4] Using existing .venv
)

echo [2/4] Upgrading pip ...
"%VENV_PY%" -m pip install --upgrade pip
if errorlevel 1 (
    echo [ERROR] Failed to upgrade pip.
    pause
    exit /b 1
)

echo [3/4] Installing project and dependencies ...
"%VENV_PY%" -m pip install -e "%ROOT%[dev]"
if errorlevel 1 (
    echo [ERROR] Failed to install the project.
    pause
    exit /b 1
)

echo [4/4] Checking installation ...
"%VENV_PY%" -c "from importlib.metadata import version; print('textual', version('textual')); print('rich', version('rich')); print('python-dotenvx', version('python-dotenvx'))"
if errorlevel 1 (
    echo [ERROR] TUI dependencies are not importable.
    pause
    exit /b 1
)

echo.
echo Done. The local environment is ready: %VENV%
echo start.bat and bin\opm.cmd will use it automatically.
exit /b 0
