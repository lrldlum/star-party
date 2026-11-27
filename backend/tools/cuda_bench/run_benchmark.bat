@echo off
rem Star Party CUDA benchmark: CPU vs GPU stack times and concurrent GPU stacks. Extra options are passed through,
rem e.g.  run_benchmark.bat --frames 10 --concurrency 1,2
setlocal
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
echo Running the benchmark. It takes about an hour at full size; keep the laptop plugged in and awake.
echo Temporary frames go to %TEMP% and are deleted at the end.
echo.
"venv\Scripts\python.exe" benchmark.py %*
set RC=%ERRORLEVEL%
set LATEST=
for /f "delims=" %%d in ('dir /b /ad /o-n "results" 2^>nul') do (
  set "LATEST=%%d"
  goto :found
)
:found
echo.
if defined LATEST (
  echo Results: "%~dp0results\%LATEST%\summary.txt"  and results.json
  start "" notepad "%~dp0results\%LATEST%\summary.txt"
) else (
  echo No results were written.
)
echo.
pause
exit /b %RC%
