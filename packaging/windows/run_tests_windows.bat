@echo off
rem Windows-only checks for Justin's TUF. Run from the unzipped folder. No admin.
rem Writes windows-test-results.txt in this folder. Send that file back.
setlocal
cd /d "%~dp0"
set "ROOT=%~dp0"
set "PY=%ROOT%python\python.exe"
set "OUT=%ROOT%windows-test-results.txt"
set "STARPARTY_PLATFORM=fake"
set "STARPARTY_NO_PAUSE=1"
set "PYTHONNOUSERSITE=1"
if not exist "%PY%" (
  echo python\python.exe is missing>"%OUT%"
  echo python\python.exe is missing
  exit /b 1
)
echo Star Party Host Windows results>"%OUT%"
echo root=%ROOT%>>"%OUT%"
"%PY%" -c "import sys; print(sys.version)" >>"%OUT%" 2>&1

echo.>>"%OUT%"
echo === busy port SO_EXCLUSIVEADDRUSE ===>>"%OUT%"
"%PY%" -m pytest -q "%ROOT%app\host\tests\test_busy_port.py" >>"%OUT%" 2>&1
set BUSY=%ERRORLEVEL%
echo busy_port_exit=%BUSY%>>"%OUT%"

echo.>>"%OUT%"
echo === job object and console-close cloudflared kill ===>>"%OUT%"
"%PY%" -m pytest -q "%ROOT%tuf_checks.py" >>"%OUT%" 2>&1
set TUF=%ERRORLEVEL%
echo tuf_checks_exit=%TUF%>>"%OUT%"

echo.>>"%OUT%"
echo === REAL WINDOWS: win_tunnel_shutdown.py taskkill /F and console CTRL_BREAK ===>>"%OUT%"
rem REAL WINDOWS. This script starts the host and kills it. It does not use the fake platform.
"%PY%" "%ROOT%app\host\network\tests\win_tunnel_shutdown.py" >>"%OUT%" 2>&1
set SHUT=%ERRORLEVEL%
echo win_tunnel_shutdown_exit=%SHUT%>>"%OUT%"

echo.>>"%OUT%"
echo === test_win_job.py uses a fake kernel32. It is not a real job-object test. ===>>"%OUT%"
"%PY%" -m pytest -q "%ROOT%app\host\network\tests\test_win_job.py" >>"%OUT%" 2>&1
set JOB=%ERRORLEVEL%
echo test_win_job_exit=%JOB%>>"%OUT%"

echo.>>"%OUT%"
echo === test_qa_shutdown_lan.py: fork and SIGTERM need POSIX and skip on Windows. ===>>"%OUT%"
echo === test_new7 is a monkeypatch. test_new2 binds a real LAN address when this PC has one. ===>>"%OUT%"
"%PY%" -m pytest -q "%ROOT%app\host\network\tests\test_qa_shutdown_lan.py" >>"%OUT%" 2>&1
set LAN=%ERRORLEVEL%
echo test_qa_shutdown_lan_exit=%LAN%>>"%OUT%"

echo.>>"%OUT%"
echo === CUDA/CPU stacker probe ===>>"%OUT%"
"%PY%" "%ROOT%check_gpu.py" >>"%OUT%" 2>&1
set GPU=%ERRORLEVEL%
echo stacker_exit=%GPU%>>"%OUT%"

echo Results written to "%OUT%"
if not "%BUSY%"=="0" exit /b %BUSY%
if not "%TUF%"=="0" exit /b %TUF%
if not "%SHUT%"=="0" exit /b %SHUT%
if not "%JOB%"=="0" exit /b %JOB%
if not "%LAN%"=="0" exit /b %LAN%
exit /b %GPU%
