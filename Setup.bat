@echo off
setlocal
rem Creates the .venv virtual environment next to the program and installs the libraries (needs internet once).
rem The Python version comes from the PYTHON_VERSION file. Start.bat then uses .venv automatically.
rem NOTE: keep this file ASCII-only: cmd.exe mangles UTF-8 in .bat files.
cd /d "%~dp0"
set PYTHONUTF8=1
rem --- program name and version come from app\__init__.py (the single source); console messages look like Name@Version: text ---
set "APP_NAME=App"
set "APP_VER="
if exist "app\__init__.py" for /f "tokens=1,2 delims== " %%a in ('findstr /b /c:"APP_NAME" /c:"__version__" "app\__init__.py"') do (
  if "%%a"=="APP_NAME" set "APP_NAME=%%~b"
  if "%%a"=="__version__" set "APP_VER=%%~b"
)
set "APP_TAG=%APP_NAME%@%APP_VER%"

set "PYVER=3.12"
if exist "PYTHON_VERSION" set /p PYVER=<PYTHON_VERSION
for /f "tokens=1,2 delims=." %%a in ("%PYVER%") do set "PYSHORT=%%a.%%b"

set "PY="
where py >nul 2>nul
if not errorlevel 1 (
  py -%PYSHORT% -c "import sys" >nul 2>nul
  if not errorlevel 1 set "PY=py -%PYSHORT%"
)
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 (
    set "PY=python"
    echo %APP_TAG%: Python %PYSHORT% not found, using "python" from PATH. The program is tested on %PYVER%.
  )
)
if not defined PY (
  echo %APP_TAG%: Python not found. Install Python %PYVER% from python.org first.
  pause
  exit /b 1
)

if exist ".venv\Scripts\python.exe" goto :install
%PY% -m venv .venv
if errorlevel 1 (
  echo %APP_TAG%: Could not create .venv.
  pause
  exit /b 1
)
:install
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo %APP_TAG%: Library installation failed.
  pause
  exit /b 1
)
echo.
echo %APP_TAG%: Done. Start the app with Start.bat
pause
