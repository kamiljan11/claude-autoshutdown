' Starts Claude AutoShutdown without a console window.
' Every error is SHOWN: a launcher that fails silently is worse than no launcher.
Option Explicit

Dim sh, fso, baseDir, script, pythonw, cmd
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
script = fso.BuildPath(baseDir, "autoshutdown.py")

If Not fso.FileExists(script) Then
    MsgBox "File not found:" & vbCrLf & script & vbCrLf & vbCrLf & _
           "Keep this launcher in the program folder.", vbCritical, "Claude AutoShutdown"
    WScript.Quit 1
End If

' pythonw.exe = Python without a console window, found on PATH.
pythonw = "pythonw.exe"
On Error Resume Next
sh.CurrentDirectory = baseDir
cmd = """" & pythonw & """ """ & script & """"
sh.Run cmd, 0, False
If Err.Number <> 0 Then
    MsgBox "Could not start Python." & vbCrLf & vbCrLf & _
           "Command: " & cmd & vbCrLf & _
           "Error: " & Err.Description & vbCrLf & vbCrLf & _
           "Check that Python is on PATH (in a terminal: python --version).", _
           vbCritical, "Claude AutoShutdown"
    WScript.Quit 1
End If
On Error GoTo 0
