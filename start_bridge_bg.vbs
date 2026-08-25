' ========================================================
' Antigravity Telegram Remote Approval Bridge
' Silent Background Service Launcher
' ========================================================
Set WshShell = CreateObject("WScript.Shell")
Set FSO = CreateObject("Scripting.FileSystemObject")
ScriptDir = FSO.GetParentFolderName(WScript.ScriptFullName)

WshShell.CurrentDirectory = ScriptDir
PythonwPath = ScriptDir & "\.venv\Scripts\pythonw.exe"
BridgeScript = ScriptDir & "\antigravity_telegram_bridge.py"

WshShell.Run """" & PythonwPath & """ """ & BridgeScript & """", 0, False
