@echo off
setlocal
rem Installs DocLens libraries (needs internet once). Keep this file ASCII-only.
cd /d "%~dp0"
set "PY="
if exist "python\python.exe" set "PY=python\python.exe"
if not defined PY (
  where py >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo [DocLens] Python not found. Install Python 3.11+ first.
  pause
  exit /b 1
)
%PY% -m pip install -r requirements.txt
echo.
echo [DocLens] Done. Start the app with Start.bat
pause
