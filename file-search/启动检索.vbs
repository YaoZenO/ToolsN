' Launcher for YaoKit desktop toolbox (prefers Qt V2 yaokit/app.py, falls back to legacy Tkinter).
Option Explicit

Dim fso, sh, baseDir, repoDir, qtApp, tkEngine, qtCandidates, candidates, pyw, i

Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
repoDir = fso.GetParentFolderName(baseDir)
qtApp = fso.BuildPath(repoDir, "yaokit\app.py")
tkEngine = fso.BuildPath(baseDir, "ftsearch.py")

' 1. Prefer Qt V2 (PySide6 / PyQt5) for <6ms zero-flash theme & page switching
If fso.FileExists(qtApp) Then
    qtCandidates = Array( _
        fso.BuildPath(repoDir, ".buildenv\Scripts\pythonw.exe"), _
        fso.BuildPath(repoDir, ".venv\Scripts\pythonw.exe"), _
        fso.BuildPath(baseDir, ".venv\Scripts\pythonw.exe"), _
        fso.BuildPath(repoDir, ".buildenv38\Scripts\pythonw.exe"))
    pyw = ""
    For i = 0 To UBound(qtCandidates)
        If fso.FileExists(qtCandidates(i)) Then
            If HasQt(qtCandidates(i)) Then
                pyw = qtCandidates(i)
                Exit For
            End If
        End If
    Next
    If pyw = "" Then pyw = ScanForQtPyw(sh.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python"))
    If pyw = "" Then
        If HasQt("pythonw.exe") Then pyw = "pythonw.exe"
    End If
    If pyw <> "" Then
        sh.CurrentDirectory = repoDir
        sh.Run Quote(pyw) & " " & Quote(qtApp), 0, False
        WScript.Quit 0
    End If
End If

' 2. Fallback to legacy Tkinter script when no Qt runtime is installed
If Not fso.FileExists(tkEngine) Then
    MsgBox "Engine script is missing:" & vbCrLf & qtApp, 16, "YaoKit"
    WScript.Quit 1
End If

candidates = Array( _
    fso.BuildPath(baseDir, ".venv\Scripts\pythonw.exe"), _
    fso.BuildPath(repoDir, "tools\py38\pythonw.exe"), _
    sh.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python\Python38\pythonw.exe"), _
    sh.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python\Python38-32\pythonw.exe"), _
    "C:\Python38\pythonw.exe", _
    "C:\Python38-32\pythonw.exe", _
    "C:\Program Files\Python38\pythonw.exe", _
    "C:\Program Files (x86)\Python38-32\pythonw.exe")

pyw = ""
For i = 0 To UBound(candidates)
    If fso.FileExists(candidates(i)) Then
        If HasTkinter(candidates(i)) Then
            pyw = candidates(i)
            Exit For
        End If
    End If
Next

If pyw = "" Then pyw = ScanForPyw(sh.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python"))
If pyw = "" Then pyw = ScanForPyw(sh.ExpandEnvironmentStrings("%APPDATA%\uv\python"))
If pyw = "" Then pyw = ScanForPyw(sh.ExpandEnvironmentStrings("%LOCALAPPDATA%\uv\python"))
If pyw = "" Then
    If HasTkinter("pythonw.exe") Then pyw = "pythonw.exe"
End If

sh.CurrentDirectory = baseDir

If pyw = "" Then
    MsgBox "No Python with PySide6/PyQt5 or tkinter was found.", 16, "YaoKit"
    WScript.Quit 1
End If

sh.Run Quote(pyw) & " " & Quote(tkEngine), 0, False


' ---------------------------------------------------------------- helpers
Function Quote(text)
    Quote = Chr(34) & text & Chr(34)
End Function

Function HasQt(pythonwPath)
    Dim rc
    HasQt = False
    On Error Resume Next
    rc = sh.Run(Quote(pythonwPath) & " -c " & Quote("import PySide6"), 0, True)
    If Err.Number = 0 And rc = 0 Then
        HasQt = True
        On Error GoTo 0
        Exit Function
    End If
    Err.Clear
    rc = sh.Run(Quote(pythonwPath) & " -c " & Quote("import PyQt5"), 0, True)
    If Err.Number = 0 And rc = 0 Then HasQt = True
    Err.Clear
    On Error GoTo 0
End Function

Function HasTkinter(pythonwPath)
    Dim rc
    HasTkinter = False
    On Error Resume Next
    rc = sh.Run(Quote(pythonwPath) & " -c " & Quote("import tkinter"), 0, True)
    If Err.Number = 0 Then
        If rc = 0 Then HasTkinter = True
    End If
    Err.Clear
    On Error GoTo 0
End Function

Function ScanForQtPyw(rootDir)
    Dim folder, subFolder, candidate
    ScanForQtPyw = ""
    If Not fso.FolderExists(rootDir) Then Exit Function
    On Error Resume Next
    Set folder = fso.GetFolder(rootDir)
    For Each subFolder In folder.SubFolders
        candidate = fso.BuildPath(subFolder.Path, "pythonw.exe")
        If fso.FileExists(candidate) Then
            If HasQt(candidate) Then
                ScanForQtPyw = candidate
                Exit Function
            End If
        End If
    Next
    On Error GoTo 0
End Function

Function ScanForPyw(rootDir)
    Dim folder, subFolder, candidate
    ScanForPyw = ""
    If Not fso.FolderExists(rootDir) Then Exit Function
    On Error Resume Next
    Set folder = fso.GetFolder(rootDir)
    For Each subFolder In folder.SubFolders
        candidate = fso.BuildPath(subFolder.Path, "pythonw.exe")
        If fso.FileExists(candidate) Then
            If HasTkinter(candidate) Then
                ScanForPyw = candidate
                Exit Function
            End If
        End If
    Next
    On Error GoTo 0
End Function
