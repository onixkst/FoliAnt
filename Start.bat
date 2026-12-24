@echo off
setlocal
rem Program launcher (no admin rights needed). Arguments go to start.py, e.g.: Start.bat --demo
rem By default the app starts WITHOUT a console window (pythonw), so it cannot be closed by accident.
rem   Start.bat --console   run with a visible console (for troubleshooting)
rem   Start.bat --quit      stop the running app
rem NOTE: keep this file ASCII-only: cmd.exe mangles UTF-8 in .bat files.
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
chcp 65001 >nul
rem --- program name and version come from app\__init__.py (the single source); console messages look like Name@Version: text ---
set "APP_NAME=App"
set "APP_VER="
if exist "app\__init__.py" for /f "tokens=1,2 delims== " %%a in ('findstr /b /c:"APP_NAME" /c:"__version__" "app\__init__.py"') do (
  if "%%a"=="APP_NAME" set "APP_NAME=%%~b"
  if "%%a"=="__version__" set "APP_VER=%%~b"
)
set "APP_TAG=%APP_NAME%@%APP_VER%"

rem --- find Python: the venv next to the program first (created by Install.bat / Setup.bat), then a system Python ---
set "PY="
set "PYW="
if exist ".venv\Scripts\python.exe" (
  set "PY="%~dp0.venv\Scripts\python.exe""
  if exist ".venv\Scripts\pythonw.exe" set "PYW="%~dp0.venv\Scripts\pythonw.exe""
)
if not defined PY (
  where py >nul 2>nul && set "PY=py -3"
  where pyw >nul 2>nul && set "PYW=pyw -3"
)
if not defined PY (
  where python >nul 2>nul && set "PY=python"
  where pythonw >nul 2>nul && set "PYW=pythonw"
)
if not defined PY (
  echo %APP_TAG%: Python not found. Run Setup.bat to create the .venv, or install the program with Install.bat from the setup package.
  pause
  exit /b 1
)
if not exist "data\logs" mkdir "data\logs"

rem --- console mode for --console, --quit, --no-window or when pythonw is missing ---
set "VISIBLE=0"
if not defined PYW set "VISIBLE=1"
for %%A in (%*) do (
  if /I "%%~A"=="--console" set "VISIBLE=1"
  if /I "%%~A"=="--quit" set "VISIBLE=1"
  if /I "%%~A"=="--no-window" set "VISIBLE=1"
)

if "%VISIBLE%"=="1" (
  %PY% -X utf8 start.py %*
  set "RC=%ERRORLEVEL%"
  if not "%RC%"=="0" (
    echo.
    echo %APP_TAG%: Exit code %RC%. Details: data\logs\start.log
    pause
  )
  exit /b %RC%
)

rem --- normal mode: detached, no console. Errors are shown in a message box and written to data\logs\start.log ---
start "" %PYW% -X utf8 start.py %*
exit /b 0
