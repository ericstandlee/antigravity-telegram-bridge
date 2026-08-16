@echo off
setlocal
cd /d "%~dp0"
echo Launching Antigravity IDE with dedicated CDP Debugging Port (Auto-Assigned)...
python "C:\Users\eric\.gemini\config\skills\cdp-port-management\scripts\cdp_port_manager.py" launch "%~dp0."
