@echo off
rem Star Party Host setup. No admin, no download, no firewall, registry, service, or scheduled task.
setlocal
cd /d "%~dp0"
set "ROOT=%~dp0"
if /I "%~1"=="-CpuOnly" (
  echo cpu-only>"%ROOT%cpu-only.flag"
  echo CPU only. start_host.bat will not use CuPy.
)
if not exist "%ROOT%python\python.exe" (
  echo python\python.exe is missing. Unzip the whole folder and run setup.bat from inside it.
  if not defined STARPARTY_NO_PAUSE pause
  exit /b 1
)
findstr /L /C:"Lib\site-packages" "%ROOT%python\python312._pth" >nul
if errorlevel 1 goto badpth
findstr /L /C:"..\app" "%ROOT%python\python312._pth" >nul
if errorlevel 1 goto badpth
echo python\python.exe> "%ROOT%python-for-nvidia-setting.txt"
if not exist "%ROOT%bin\cloudflared.exe" (
  echo bin\cloudflared.exe is missing. The optional tunnel needs that file. The host itself can still start.
) else (
  echo cloudflared is in bin\cloudflared.exe. It is used only when you turn the tunnel on.
)
echo Setup finished. No install and no admin. Run start_host.bat.
if not defined STARPARTY_NO_PAUSE pause
exit /b 0

:badpth
echo python312._pth is missing the app path. Unzip the folder again.
if not defined STARPARTY_NO_PAUSE pause
exit /b 1
