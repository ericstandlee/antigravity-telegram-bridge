@echo off
SETLOCAL EnableDelayedExpansion
TITLE Unregister Antigravity Telegram Bridge Startup Service

echo ========================================================
echo   Unregister Antigravity Telegram Bridge from Startup
echo ========================================================
echo.

set "STARTUP_FOLDER=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "TARGET_VBS=%STARTUP_FOLDER%\Start-AntigravityTelegramBridge.vbs"

if exist "%TARGET_VBS%" (
    del /f /q "%TARGET_VBS%"
    echo [SUCCESS] Removed %TARGET_VBS%
    echo The bridge will no longer auto-start with Windows.
) else (
    echo [INFO] Startup script was not found in %STARTUP_FOLDER%.
)

echo.
pause
