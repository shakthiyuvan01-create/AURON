@echo off
setlocal
rem  Updates AURON to the newest version on GitHub, then starts it again.
rem  AURON also does this by itself; use this file to update right now, or to
rem  bring an older AURON (from before the built-in updater) up to date once.
set "ROOT=%~dp0"
pushd "%ROOT%"
set "PY=%ROOT%Runtime\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
set "CORE=%ROOT%Application\core"
set "RAW=https://raw.githubusercontent.com/shakthiyuvan01-create/Ira-V1.0/main/Application/core"

echo ============================================
echo   Updating AURON
echo   Please close AURON first if it is open.
echo ============================================
echo.

rem Always fetch the newest updater first: older AURON builds have none (or an old one).
echo Getting the latest AURON updater...
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; Invoke-WebRequest -UseBasicParsing '%RAW%/updater.py' -OutFile '%CORE%\updater.py'; Invoke-WebRequest -UseBasicParsing '%RAW%/update_apply.py' -OutFile '%CORE%\update_apply.py'"
if errorlevel 1 ( echo Could not download the updater. Check your internet connection. & pause & exit /b 1 )

"%PY%" "%CORE%\updater.py" --now
echo.
pause
popd
