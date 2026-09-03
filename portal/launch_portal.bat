@echo off
title Antigravity Telegram Bridge Command Portal
cd /d "%~dp0\.."

echo =======================================================
echo  ⚡ ANTIGRAVITY TELEGRAM BRIDGE COMMAND PORTAL
echo  🌐 Dashboard: http://localhost:8060
echo  📋 Port Hub:  http://localhost:9999
echo  🔌 CDP Hub:   http://localhost:9998
echo =======================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" portal\server.py
) else (
    python portal\server.py
)

pause
