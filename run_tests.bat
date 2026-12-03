@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python -m pip install pytest
set QT_QPA_PLATFORM=offscreen
python -m pytest -v
pause
