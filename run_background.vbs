' Launches the Clipboard Timestamp Converter taskbar icon silently (no console window).
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.Run "pythonw.exe """ & scriptDir & "\watcher.py""", 0, False
