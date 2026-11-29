@echo off
rem Star Party Host setup: runs setup.ps1 for this window only (no admin, no system policy change).
rem Pass -CpuOnly to skip the CUDA wheels (used by CI). Example: setup.bat -CpuOnly
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
set RC=%ERRORLEVEL%
echo.
if not defined STARPARTY_NO_PAUSE pause
exit /b %RC%
