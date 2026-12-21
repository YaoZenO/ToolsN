@echo off
chcp 936 >nul 2>nul
setlocal enabledelayedexpansion
title YaoKit - 环境体检
set "HERE=%~dp0"
if "%HERE:~-1%"=="\" set "HERE=%HERE:~0,-1%"
set "REPO=%HERE%\.."

echo ==========================================
echo    YaoKit  环境体检
echo ==========================================
echo 程序目录：%HERE%
echo.

set "PY="
call :try "%REPO%\.buildenv\Scripts\python.exe"
call :try "%REPO%\.buildenv38\Scripts\python.exe"
call :try "%REPO%\.venv\Scripts\python.exe"
call :try "%REPO%\tools\py38\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python38\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python38-32\python.exe"
call :try "C:\Python38\python.exe"
call :try "C:\Python38-32\python.exe"
if not defined PY (
  for /f "delims=" %%I in ('where python 2^>nul') do if not defined PY set "PY=%%I"
)

if not defined PY (
  echo [X] 没有找到 Python。
  echo     请从 python.org 安装 Python 3.8.10（Win7 最后支持的版本）或更高版本，
  echo     安装时务必勾选 Add Python to PATH。详见 docs\安装步骤-Windows.txt。
  goto :end
)

echo [OK] 找到 Python：%PY%
echo.
"%PY%" "%HERE%\ftsearch.py" doctor
echo.
echo ------------------------------------------
echo 正在运行界面自检（不会弹窗口）……
echo ------------------------------------------
"%PY%" "%HERE%\ftsearch.py" selftest
if errorlevel 1 (
  echo [X] 自检未通过，请把上面的报错信息发给开发者
) else (
  echo.
  echo 一切正常，双击「启动检索.vbs」即可开始使用。
)

:end
echo.
pause
goto :eof

:try
if exist "%~1" if not defined PY set "PY=%~1"
goto :eof
