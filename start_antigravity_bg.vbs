' Silent background launcher for Antigravity IDE with remote debugging port enabled
Set WShell = CreateObject("WScript.Shell")
appData = WShell.ExpandEnvironmentStrings("%LOCALAPPDATA%")
WShell.Run """" & appData & "\Programs\Antigravity IDE\Antigravity IDE.exe"" --remote-debugging-port=9333", 1, False
