' Antigravity Telegram Bridge Portal - Silent Background Launcher
Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

strCurDir = fso.GetParentFolderName(WScript.ScriptFullName)
strRootDir = fso.GetParentFolderName(strCurDir)

strPython = strRootDir & "\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(strPython) Then
    strPython = "pythonw.exe"
End If

strCmd = """" & strPython & """ """ & strCurDir & "\server.py"""
WshShell.CurrentDirectory = strRootDir
WshShell.Run strCmd, 0, False
