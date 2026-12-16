@echo off
setlocal
rem  Starts AURON with a window that shows every message and error.
rem  Use it when AURON won't open: copy the last lines of the window and send them.
for %%I in ("%~dp0..\..") do set "ROOT=%%~fI"
pushd "%ROOT%\Application"
echo ============================================
echo   Starting AURON in DEBUG mode
echo   (leave this window open; errors show here)
echo ============================================
echo.
set PYTHONUTF8=1
"%ROOT%\Runtime\.venv\Scripts\python.exe" core\main.py
echo.
echo --------------------------------------------
echo   AURON has exited.
echo   If there is an error above, copy it and send it.
echo --------------------------------------------
pause
popd
