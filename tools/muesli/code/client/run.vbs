' Starts muesli with no console window.
' Put a shortcut to this file on the desktop (or in shell:startup to start at login).
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = here
py = here & "\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(py) Then
  MsgBox "muesli isn't installed yet. Ask the muesli desk to run setup.", 16, "muesli"
  WScript.Quit 1
End If
sh.Run """" & py & """ -m muesli_win", 0, False
