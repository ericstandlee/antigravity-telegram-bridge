@echo off
SETLOCAL EnableDelayedExpansion
TITLE Antigravity Telegram Bridge - Setup & Installer

echo ========================================================
echo   Antigravity Telegram Bridge 1-Click Installer
echo ========================================================
echo.

:: Check for Python
python --version >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Python is not installed or not in PATH!
    echo Please install Python 3.10 or higher from https://python.org
    echo Make sure to check "Add Python to PATH" during installation.
    pause
    exit /b 1
)

cd /d "%~dp0"

:: Create virtual environment
if not exist ".venv" (
    echo [INFO] Creating Python virtual environment in .venv...
    python -m venv .venv
    if %ERRORLEVEL% NEQ 0 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)

:: Activate environment and install dependencies
echo [INFO] Activating virtual environment...
call .venv\Scripts\activate.bat

echo [INFO] Installing package and dependencies...
python -m pip install --upgrade pip
pip install -e .

if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Package installation failed.
    pause
    exit /b 1
)

:: Copy .env.example if .env does not exist
if not exist ".env" (
    if exist ".env.example" (
        echo [INFO] Creating initial .env from .env.example...
        copy .env.example .env
        echo.
        echo ========================================================
        echo [IMPORTANT] Configuration Required!
        echo Please edit the newly created .env file with your:
        echo   1. TELEGRAM_BOT_TOKEN (from @BotFather)
        echo   2. TELEGRAM_CHAT_ID (from @userinfobot)
        echo ========================================================
    )
)

echo.
echo ========================================================
echo ✅ Installation Complete!
echo You can launch or manage the bridge anytime using:
echo   - run_bridge.bat         (Foreground with console output)
echo   - start_bridge_bg.vbs    (Silent background service)
echo   - stop_bridge.bat        (Stop background service)
echo   - register_startup.bat   (Auto-start on Windows boot)
echo ========================================================
echo.
pause
