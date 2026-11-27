@echo off
rem Star Party CUDA benchmark: CPU vs GPU stack times and concurrent GPU stacks. Extra options are passed through,
rem e.g.  run_benchmark.bat --frames 10 --concurrency 1,2     or     run_benchmark.bat --cpu-only
setlocal
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
echo Running the benchmark: about 45-90 minutes at full size (the CPU stacks are the slow part).
echo Keep the charger plugged in. The benchmark keeps Windows from sleeping while it runs.
echo To stop early press Ctrl-C in this window - please don't close the window.
echo Temporary frames go to %TEMP% and are deleted at the end.
echo.
if exist "results\latest.txt" del /q "results\latest.txt"
"venv\Scripts\python.exe" benchmark.py %*
set RC=%ERRORLEVEL%
set "SUMMARY="
if exist "results\latest.txt" set /p SUMMARY=<"results\latest.txt"
echo.
if defined SUMMARY (
  echo Results: "%SUMMARY%"  with results.json and log.txt in the same folder
  start "" notepad "%SUMMARY%"
) else (
  echo No results were written by this run.
)
if not "%RC%"=="0" echo The benchmark ended with exit code %RC% - please send log.txt as well.
echo.
pause
exit /b %RC%
