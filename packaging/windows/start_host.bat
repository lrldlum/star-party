@echo off
rem Star Party Host. No admin. Does not create firewall rules, registry keys, services or scheduled tasks.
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
rem The embeddable ._pth already lists the app and site-packages. PYTHONPATH is ignored while that file exists.
"%PY%" "%ROOT%launch_host.py" %*
set RC=%ERRORLEVEL%
echo.
if not "%RC%"=="0" echo Star Party Host ended with exit code %RC%.
if not defined STARPARTY_NO_PAUSE pause
exit /b %RC%
