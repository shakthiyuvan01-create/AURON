@echo off
setlocal
rem  Puts an AURON icon on the Desktop and in the Start menu.
rem  Run it again if you moved the AURON folder or the icon stopped working.
rem
rem  Uses Python (signed by the Python Software Foundation) instead of PowerShell or
rem  VBScript, because Smart App Control can block both. The shortcut opens the
rem  signed pythonw.exe, so Smart App Control allows the icon too.
set "ROOT=%~dp0"
set "PYV=%ROOT%Runtime\.venv\Scripts\python.exe"
if exist "%PYV%" goto make
echo.
echo   AURON isn't set up on this PC yet.
echo   Double-click "Setup AURON" first. It makes the shortcut for you.
echo.
pause
exit /b 1
:make
echo Creating the AURON shortcuts...
"%PYV%" "%ROOT%Application\tools\make_shortcut.py"
if errorlevel 1 (
  echo.
  echo   The shortcut could not be created. The reason is printed above.
  echo   Running Setup AURON again usually fixes it.
  pause
  exit /b 1
)
"%PYV%" "%ROOT%Application\tools\tidy_folder.py" --hide-only >nul 2>nul
echo.
echo   Done! Your AURON icon is on the Desktop and in the Start menu.
echo.
pause
