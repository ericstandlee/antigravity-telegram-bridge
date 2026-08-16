' Silent background launcher for Antigravity IDE with remote debugging port enabled
Set WShell = CreateObject("WScript.Shell")
WShell.Run """C:\Users\eric\AppData\Local\Programs\Antigravity IDE\Antigravity IDE.exe"" --remote-debugging-port=9333", 1, False
