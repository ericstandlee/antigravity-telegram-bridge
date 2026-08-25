@echo off
SETLOCAL EnableDelayedExpansion
TITLE Stop Antigravity Telegram Bridge

echo ========================================================
echo   Stopping Antigravity Telegram Bridge Service
echo ========================================================
echo.

cd /d "%~dp0"

if exist ".bridge.pid" (
    set /p PID=<.bridge.pid
    if defined PID (
        echo [INFO] Found running bridge process with PID: !PID!
        taskkill /F /PID !PID! >nul 2>&1
        if %ERRORLEVEL% EQU 0 (
            echo [SUCCESS] Bridge process !PID! terminated.
        ) else (
            echo [INFO] Process !PID! was not running.
        )
    )
    del /f /q ".bridge.pid" >nul 2>&1
) else (
    echo [INFO] No .bridge.pid file found. Scanning for pythonw instances running bridge...
    for /f "tokens=2" %%i in ('tasklist /nh /fi "imagename eq pythonw.exe" 2^>nul') do (
        echo [INFO] Checking PID %%i...
    )
)

echo.
echo [DONE] Bridge stop command completed.
echo.
