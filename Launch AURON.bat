@echo off
rem  Starts AURON quietly (no black window). Same as the AURON icon on the Desktop.
rem  Uses the signed pythonw.exe, so Smart App Control allows it.
set "ROOT=%~dp0"
if exist "%ROOT%Runtime\.venv\Scripts\pythonw.exe" goto run
echo.
echo   AURON isn't set up on this PC yet.
echo   Double-click "Setup AURON" first. It takes 5-15 minutes.
echo.
pause
exit /b 1
:run
start "" "%ROOT%Runtime\.venv\Scripts\pythonw.exe" "%ROOT%Application\launch_auron.pyw"
