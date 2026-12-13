@echo off
setlocal

rem Folder where this file lives, without the trailing backslash
for %%I in ("%~dp0.") do set "ROOT=%%~fI"

rem Find Windows Terminal: first on PATH, then in the standard alias folder
set "WT="
where wt.exe >nul 2>&1 && set "WT=wt.exe"
if not defined WT (
    if exist "%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe" (
        set "WT=%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe"
    )
)

if not defined WT (
    echo [ERROR] Windows Terminal not found.
    echo         Install it from Microsoft Store: "Windows Terminal".
    echo.
    pause
    exit /b 1
)

rem Open a new Windows Terminal tab in the manager folder and run start.bat there.
rem opencode then runs inside Windows Terminal, not in the old console window.
start "" "%WT%" -d "%ROOT%" cmd.exe /d /c start.bat %*
exit /b 0
