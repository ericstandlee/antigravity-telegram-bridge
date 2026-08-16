@echo off
SETLOCAL EnableDelayedExpansion
TITLE Antigravity Telegram Remote Approval Bridge

echo ========================================================
echo   Antigravity Telegram Remote Approval Bridge Launcher
echo ========================================================
echo.

:: Check for Python installation
python --version >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Python is not installed or not in PATH!
    echo Please install Python 3.10+ and add it to PATH.
    pause
    exit /b 1
)

:: Navigate to script directory
cd /d "%~dp0"

:: Create virtual environment if it doesn't exist
if not exist ".venv" (
    echo [INFO] Creating Python virtual environment in .venv...
    python -m venv .venv
    if %ERRORLEVEL% NEQ 0 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)

:: Activate virtual environment
call .venv\Scripts\activate.bat

:: Upgrade pip and install requirements
echo [INFO] Checking and installing dependencies...
python -m pip install --upgrade pip --quiet
pip install -r requirements.txt --quiet
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Failed to install required dependencies.
    pause
    exit /b 1
)

:: Check for .env file
if not exist ".env" (
    if exist ".env.example" (
        echo [WARNING] .env file not found. Creating from .env.example...
        copy .env.example .env
        echo [IMPORTANT] Please configure TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env file!
    ) else if exist ".env.template" (
        echo [WARNING] .env file not found. Creating from .env.template...
        copy .env.template .env
        echo [IMPORTANT] Please configure TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env file!
    ) else (
        echo [ERROR] .env file and .env.example are missing!
        pause
        exit /b 1
    )
)

echo [INFO] Starting Antigravity Telegram Remote Approval Bridge...
echo.
python antigravity_telegram_bridge.py

pause
