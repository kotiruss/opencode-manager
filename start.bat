@echo off
setlocal
call "%~dp0bin\opm.cmd" %*
set "RC=%errorlevel%"
if not "%RC%"=="0" (
    echo.
    echo [EXIT] code: %RC%
    pause
)
exit /b %RC%
