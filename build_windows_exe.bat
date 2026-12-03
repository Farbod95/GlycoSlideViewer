@echo off
REM ======================================================================================
REM  Build GlycoSlide Viewer for Windows. Run this ONCE on any Windows 10/11 PC that has
REM  Python. The results run on other PCs WITHOUT Python:
REM    dist\GlycoSlideViewer-Setup-<version>.exe        installer (if Inno Setup 6 is installed)
REM    dist\GlycoSlideViewer-<version>-portable-win64.zip  unzip and run GlycoSlideViewer.exe
REM ======================================================================================
setlocal
cd /d "%~dp0"
if not exist .venv (call install_windows.bat)
call .venv\Scripts\activate.bat
python -m pip install -r requirements-dev.txt || (pause & exit /b 1)
for /f "tokens=2 delims==" %%v in ('findstr /b "__version__" glycoslide\__init__.py') do set VER=%%~v
set VER=%VER: =%
set VER=%VER:"=%
echo Version %VER%
set QT_QPA_PLATFORM=offscreen
python -m pytest -q || (echo Tests failed - fix before distributing. & pause & exit /b 1)
set QT_QPA_PLATFORM=
pyinstaller --noconfirm packaging\glycoslide.spec || (pause & exit /b 1)
echo Running the self-test of the built program...
set QT_QPA_PLATFORM=offscreen
start "" /wait dist\GlycoSlideViewer\GlycoSlideViewer.exe --self-test --report dist\selftest-report.txt
set RC=%ERRORLEVEL%
set QT_QPA_PLATFORM=
type dist\selftest-report.txt
if not "%RC%"=="0" (echo SELF-TEST FAILED - do not distribute this build. & pause & exit /b 1)
powershell -NoProfile -Command "Compress-Archive -Force -Path dist\GlycoSlideViewer -DestinationPath dist\GlycoSlideViewer-%VER%-portable-win64.zip"
set ISCC="%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist %ISCC% (
  %ISCC% /DAppVersion=%VER% packaging\installer.iss
) else (
  echo Inno Setup 6 not found ^(free: https://jrsoftware.org/isdl.php^): installer skipped.
)
echo.
echo Done. Give your colleagues dist\GlycoSlideViewer-Setup-%VER%.exe or the portable zip.
pause
