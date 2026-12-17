@echo off
setlocal
chcp 65001 >nul 2>&1
set "PYTHONUTF8=1"
cd /d "%~dp0.."

set "PY="
py -3.11 --version >nul 2>&1 && set "PY=py -3.11"
if not defined PY (
    py -3 --version >nul 2>&1 && set "PY=py -3"
)
if not defined PY (
    python --version >nul 2>&1 && set "PY=python"
)
if not defined PY (
    echo [ERROR] Python 3 not found.
    pause
    exit /b 1
)

%PY% -m pytest %*
set "RC=%errorlevel%"
echo.
if "%RC%"=="0" (
    echo [OK] All tests passed.
) else if "%RC%"=="5" (
    echo [WARN] No tests collected.
) else (
    echo [FAIL] Exit code: %RC%
)
pause
exit /b %RC%
