' YaoKit 启动器（Windows）：只走 Qt 架构（yaokit/app.py），需要带 PySide6 或 PyQt5 的 Python。
Option Explicit

Dim fso, sh, baseDir, repoDir, qtApp, candidates, pyw, i

Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
repoDir = fso.GetParentFolderName(baseDir)
qtApp = fso.BuildPath(repoDir, "yaokit\app.py")

If Not fso.FileExists(qtApp) Then
    MsgBox "找不到主程序：" & vbCrLf & qtApp, 16, "YaoKit"
    WScript.Quit 1
End If

candidates = Array( _
    fso.BuildPath(repoDir, ".buildenv\Scripts\pythonw.exe"), _
    fso.BuildPath(repoDir, ".buildenv38\Scripts\pythonw.exe"), _
    fso.BuildPath(repoDir, ".venv\Scripts\pythonw.exe"), _
    fso.BuildPath(baseDir, ".venv\Scripts\pythonw.exe"), _
    fso.BuildPath(repoDir, "tools\py38\pythonw.exe"), _
    sh.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"), _
    sh.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python\Python311\pythonw.exe"), _
    sh.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python\Python38\pythonw.exe"), _
    sh.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python\Python38-32\pythonw.exe"), _
    "C:\Python312\pythonw.exe", _
    "C:\Python311\pythonw.exe", _
    "C:\Python38\pythonw.exe", _
    "C:\Python38-32\pythonw.exe")

pyw = ""
For i = 0 To UBound(candidates)
    If fso.FileExists(candidates(i)) Then
        If HasQt(candidates(i)) Then
            pyw = candidates(i)
            Exit For
        End If
    End If
Next

If pyw = "" Then pyw = ScanForQtPyw(sh.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python"))
If pyw = "" Then pyw = ScanForQtPyw(sh.ExpandEnvironmentStrings("%LOCALAPPDATA%\uv\python"))
If pyw = "" Then
    If HasQt("pythonw.exe") Then pyw = "pythonw.exe"
End If

If pyw = "" Then
    MsgBox "没有找到带 PySide6 或 PyQt5 的 Python。" & vbCrLf & _
           "安装：pip install PySide6（或 PyQt5==5.15.4）", 16, "YaoKit"
    WScript.Quit 1
End If

sh.CurrentDirectory = repoDir
sh.Run Quote(pyw) & " " & Quote(qtApp), 0, False
WScript.Quit 0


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
