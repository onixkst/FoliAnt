@echo off
setlocal EnableExtensions
rem Program installer. No administrator rights needed.
rem Finds Python of the required version (or installs the bundled one for the current user), then runs install.py:
rem it asks for the target folder, copies the program, creates a venv and installs the bundled wheels offline.
rem Optional arguments are passed to install.py: --target <folder>  --no-shortcuts  --yes
rem NOTE: keep this file ASCII-only: cmd.exe mangles UTF-8 in .bat files.
cd /d "%~dp0"
set PYTHONUTF8=1
chcp 65001 >nul
rem --- program name and version come from app\__init__.py (the single source); console messages look like Name@Version: text ---
set "APP_NAME=App"
set "APP_VER="
if exist "program\app\__init__.py" for /f "tokens=1,2 delims== " %%a in ('findstr /b /c:"APP_NAME" /c:"__version__" "program\app\__init__.py"') do (
  if "%%a"=="APP_NAME" set "APP_NAME=%%~b"
  if "%%a"=="__version__" set "APP_VER=%%~b"
)
set "APP_TAG=%APP_NAME%@%APP_VER%"

if not exist "PYTHON_VERSION" goto :nopackage
set /p PYVER=<PYTHON_VERSION
for /f "tokens=1,2 delims=." %%a in ("%PYVER%") do set "PYSHORT=%%a.%%b"
for /f "tokens=1,2 delims=." %%a in ("%PYVER%") do set "PYTAG=%%a%%b"
set "USERPY=%LOCALAPPDATA%\Programs\Python\Python%PYTAG%\python.exe"

rem --- 1. Python of the required minor version: py launcher first, then the per-user default folder ---
set "PY="
where py >nul 2>nul
if not errorlevel 1 for /f "usebackq delims=" %%i in (`py -%PYSHORT% -c "import sys; print(sys.executable)" 2^>nul`) do set "PY=%%i"
if not defined PY if exist "%USERPY%" set "PY=%USERPY%"
if defined PY goto :run

rem --- 2. not found: run the bundled official installer (per-user, no admin rights, no PATH changes) ---
if not exist "python\python-%PYVER%-amd64.exe" goto :nobundled
echo %APP_TAG%: Python %PYSHORT% not found. Installing Python %PYVER% for the current user...
start "" /wait "python\python-%PYVER%-amd64.exe" /quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Include_doc=0 Include_tcltk=0 Shortcuts=0 AssociateFiles=0
if exist "%USERPY%" set "PY=%USERPY%"
if not defined PY goto :pyfail

rem --- 3. everything else is done by install.py ---
:run
"%PY%" -X utf8 install.py %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo %APP_TAG%: Installation failed with code %RC%.
  pause
)
exit /b %RC%

:nopackage
echo %APP_TAG%: PYTHON_VERSION not found. Run Install.bat from the unpacked setup package.
pause
exit /b 1

:nobundled
echo %APP_TAG%: Python %PYSHORT% not found and the bundled installer python\python-%PYVER%-amd64.exe is missing.
echo           Install Python %PYVER% from python.org and run Install.bat again.
pause
exit /b 1

:pyfail
echo %APP_TAG%: Python %PYVER% could not be installed. Run python\python-%PYVER%-amd64.exe manually, then run Install.bat again.
pause
exit /b 1
