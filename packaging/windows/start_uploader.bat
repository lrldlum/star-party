@echo off
rem Star Party Host uploader mode. No admin. Does not change firewall, registry, services or scheduled tasks.
setlocal
cd /d "%~dp0"
set "ROOT=%~dp0"
set "PY=%ROOT%python\python.exe"
if not exist "%PY%" (
  echo Run setup.bat first. python\python.exe is missing.
  if not defined STARPARTY_NO_PAUSE pause
  exit /b 1
)
set "STARPARTY_APP=%ROOT%"
set "PYTHONNOUSERSITE=1"
rem Status page: http://127.0.0.1:8742/
"%PY%" -m host.uploader.run %*
set RC=%ERRORLEVEL%
echo.
if not "%RC%"=="0" echo Star Party Host uploader ended with exit code %RC%.
if not defined STARPARTY_NO_PAUSE pause
exit /b %RC%
