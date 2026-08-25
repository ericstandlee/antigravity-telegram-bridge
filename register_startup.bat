@echo off
SETLOCAL EnableDelayedExpansion
TITLE Register Antigravity Telegram Bridge Startup Service

echo ========================================================
echo   Register Antigravity Telegram Bridge for Windows Startup
echo ========================================================
echo.

set "STARTUP_FOLDER=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "TARGET_VBS=%STARTUP_FOLDER%\Start-AntigravityTelegramBridge.vbs"
set "BRIDGE_DIR=%~dp0"
:: Remove trailing backslash if present
if "%BRIDGE_DIR:~-1%"=="\" set "BRIDGE_DIR=%BRIDGE_DIR:~0,-1%"

echo [INFO] Target Startup Folder: %STARTUP_FOLDER%
echo [INFO] Bridge Directory: %BRIDGE_DIR%

(
echo ' ========================================================
echo ' Antigravity Telegram Remote Approval Bridge
echo ' Windows Auto-Start Background Service
echo ' ========================================================
echo Set WshShell = CreateObject^("WScript.Shell"^)
echo BridgeDir = "%BRIDGE_DIR%"
echo PythonwExe = BridgeDir ^& "\.venv\Scripts\pythonw.exe"
echo BridgeScript = BridgeDir ^& "\antigravity_telegram_bridge.py"
echo.
echo WshShell.CurrentDirectory = BridgeDir
echo WshShell.Run """" ^& PythonwExe ^& """ """ ^& BridgeScript ^& """", 0, False
) > "%TARGET_VBS%"

if exist "%TARGET_VBS%" (
    echo.
    echo [SUCCESS] Antigravity Telegram Bridge registered to Windows Startup!
    echo Script created at: %TARGET_VBS%
) else (
    echo.
    echo [ERROR] Failed to create startup script.
)

echo.
pause
