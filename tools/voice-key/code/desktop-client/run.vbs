' Launches voice-key-win with no console window.
' Startup: put a SHORTCUT to this file in shell:startup.
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = here
sh.Run """" & here & "\.venv\Scripts\pythonw.exe"" -m voice_key_win", 0, False
