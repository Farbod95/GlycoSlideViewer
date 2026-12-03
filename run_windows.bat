@echo off
REM Start GlycoSlide Viewer (pass slide or project files as arguments, or drop them on this file)
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
  echo The application is not installed yet. Run install_windows.bat first.
  pause & exit /b 1
)
start "" .venv\Scripts\pythonw.exe -m glycoslide %*
