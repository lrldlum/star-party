@echo off
rem Star Party CUDA benchmark setup: runs setup.ps1 for this window only (no admin, no system policy change).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
set RC=%ERRORLEVEL%
echo.
pause
exit /b %RC%
