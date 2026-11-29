@echo off
rem Star Party Host uploader mode. No admin. Does not change firewall, registry, services or scheduled tasks.
setlocal
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (
  echo Run setup.bat first.
  if not defined STARPARTY_NO_PAUSE pause
  exit /b 1
)
set "PYTHONPATH=%~dp0app;%~dp0app\backend"
set "STARPARTY_APP=%~dp0"
rem Status page: http://127.0.0.1:8742/
"venv\Scripts\python.exe" -m host.uploader.run %*
set RC=%ERRORLEVEL%
echo.
if not "%RC%"=="0" echo Star Party Host uploader ended with exit code %RC%.
if not defined STARPARTY_NO_PAUSE pause
exit /b %RC%
