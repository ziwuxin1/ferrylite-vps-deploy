@echo off
setlocal
python -I -X utf8 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if errorlevel 1 (
  echo Please install Python 3.11 or newer, then open this file again.
  pause
  exit /b 1
)
if not exist "%SystemRoot%\System32\OpenSSH\ssh.exe" (
  echo Please install the Windows OpenSSH Client optional feature.
  pause
  exit /b 1
)
if exist "%~dp0scripts\windows_deploy.py" (
  python -E -s -B -X utf8 "%~dp0scripts\windows_deploy.py" --deploy
) else if exist "%~dp0FerryLite-Komari.pyz" (
  python -I -X utf8 "%~dp0FerryLite-Komari.pyz" --deploy
) else (
  echo Extract the complete GitHub ZIP before opening this file.
  pause
  exit /b 1
)
set "result=%errorlevel%"
pause
exit /b %result%
