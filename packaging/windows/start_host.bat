@echo off
rem Star Party Host. No admin. Does not create firewall rules, registry keys, services or scheduled tasks.
setlocal
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (
  echo Run setup.bat first.
  if not defined STARPARTY_NO_PAUSE pause
  exit /b 1
)
set "PYTHONPATH=%~dp0app;%~dp0app\backend"
set "STARPARTY_APP=%~dp0"
rem STARPARTY_HOME, when set, is the data root. Otherwise the app uses %%LOCALAPPDATA%%\StarPartyHost.
rem The host opens the browser itself (http://127.0.0.1:8741/host/#key=...).
"venv\Scripts\python.exe" -m host.core.run %*
set RC=%ERRORLEVEL%
echo.
if not "%RC%"=="0" echo Star Party Host ended with exit code %RC%.
if not defined STARPARTY_NO_PAUSE pause
exit /b %RC%
