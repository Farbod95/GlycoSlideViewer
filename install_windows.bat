@echo off
REM GlycoSlide Viewer - Windows installation (creates a private Python environment in .venv)
setlocal
cd /d "%~dp0"
set PY=
where py >nul 2>nul && set PY=py -3
if "%PY%"=="" (where python >nul 2>nul && set PY=python)
if "%PY%"=="" (
  echo Python 3.10-3.13 was not found. Install it from https://www.python.org/downloads/windows/
  echo and tick "Add python.exe to PATH", then run this script again.
  pause & exit /b 1
)
echo Using: %PY%
%PY% -c "import sys; assert sys.version_info >= (3,10), sys.version" || (echo Python 3.10 or newer is required. & pause & exit /b 1)
if not exist .venv (
  %PY% -m venv .venv || (echo Could not create the virtual environment. & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt || (echo Dependency installation failed - see messages above. & pause & exit /b 1)
echo.
echo ===== Dependency diagnostics =====
python -m glycoslide --diagnose
echo.
echo Installation finished. Start the viewer with run_windows.bat
pause
