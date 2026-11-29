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
echo === CUDA/CPU stacker probe ===>>"%OUT%"
"%PY%" "%ROOT%check_gpu.py" >>"%OUT%" 2>&1
set GPU=%ERRORLEVEL%
echo stacker_exit=%GPU%>>"%OUT%"

echo Results written to "%OUT%"
if not "%BUSY%"=="0" exit /b %BUSY%
if not "%TUF%"=="0" exit /b %TUF%
exit /b %GPU%
