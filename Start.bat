@echo off
setlocal
rem DocLens launcher (no admin rights needed). Arguments go to start.py, e.g.: Start.bat --demo
rem NOTE: keep this file ASCII-only: cmd.exe mangles UTF-8 in .bat files.
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
chcp 65001 >nul
set "PY="
if exist "python\python.exe" set "PY=python\python.exe"
if not defined PY (
  where py >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo [DocLens] Python not found. Install Python 3.11+ or use the portable build.
  pause
  exit /b 1
)
if not exist "data\logs" mkdir "data\logs"
%PY% start.py %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [DocLens] Exit code %RC%. Details: data\logs\start.log
  pause
)
exit /b %RC%
