# Star Party CUDA benchmark - one-time setup (no admin rights needed; everything stays in this folder).
#   Checks the NVIDIA driver (nvidia-smi) and Python 3.11-3.13 (64-bit), makes .\venv and installs the pinned
#   packages from requirements-win.txt (numpy, scipy, astropy, sep, CuPy for CUDA 12 with NVIDIA's runtime wheels).
$ErrorActionPreference = "Continue"  # native tools (pip) write warnings to stderr; exit codes are checked instead
Set-Location -LiteralPath $PSScriptRoot
function Say($m) { Write-Host $m }
function Fail($m) { Write-Host ""; Write-Host "SETUP STOPPED: $m" -ForegroundColor Red; exit 1 }

Say "== Star Party CUDA benchmark setup =="

# 1) NVIDIA driver
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if (-not $smi -and (Test-Path "$env:SystemRoot\System32\nvidia-smi.exe")) { $smi = Get-Item "$env:SystemRoot\System32\nvidia-smi.exe" }
if ($smi) {
    $smiPath = if ($smi.Source) { $smi.Source } else { $smi.FullName }
    $gpu = & $smiPath --query-gpu=name,driver_version,memory.total --format=csv,noheader 2>$null
    $head = (& $smiPath 2>$null) -join "`n"
    $cuda = if ($head -match "CUDA Version:\s*([0-9.]+)") { $Matches[1] } else { "?" }
    Say "NVIDIA GPU: $gpu  (driver supports CUDA $cuda)"
    if ($cuda -ne "?" -and [int]($cuda.Split(".")[0]) -lt 12) {
        Fail "the NVIDIA driver only supports CUDA $cuda. Update it (GeForce Experience / NVIDIA App, or nvidia.com/drivers), then run setup.bat again."
    }
} else {
    Say "WARNING: nvidia-smi not found. The NVIDIA driver may be missing; the benchmark will then run on the CPU only."
    Say "         Install the latest GeForce driver from https://www.nvidia.com/drivers (or the NVIDIA App) to test the GPU."
}

# 2) Python 3.11 / 3.12 / 3.13, 64-bit (py launcher first, then python on PATH)
$py = $null
$probe = "import sys; print(sys.version_info[0], sys.version_info[1], int(sys.maxsize > 2**32))"
$candidates = @(@("py", "-3.12"), @("py", "-3.13"), @("py", "-3.11"), @("python"), @("python3"))
foreach ($c in $candidates) {
    if (-not (Get-Command $c[0] -ErrorAction SilentlyContinue)) { continue }
    try {
        $args2 = @(); if ($c.Count -gt 1) { $args2 += $c[1] }; $args2 += @("-c", $probe)
        $out = & $c[0] @args2 2>$null
        if ($LASTEXITCODE -eq 0 -and $out -match "^3 (11|12|13) 1$") { $py = $c; Say "Python 3.$($Matches[1]) (64-bit) via $($c -join ' ')"; break }
    } catch { }
}
if (-not $py) {
    Fail ("Python 3.12 (64-bit) was not found (3.11 and 3.13 also work; 3.14 does NOT: the pinned NumPy 2.1.3 has no 3.14 build).`n" +
          "  Download: https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe`n" +
          "  In the installer tick 'Add python.exe to PATH' and choose Install Now (it installs for your user only, no admin).`n" +
          "  Then run setup.bat again.")
}

# 3) venv + pinned packages
$vpy = Join-Path $PSScriptRoot "venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $vpy)) {
    Say "Creating the virtual environment in .\venv ..."
    $a = @(); if ($py.Count -gt 1) { $a += $py[1] }; $a += @("-m", "venv", "venv")
    & $py[0] @a
    if ($LASTEXITCODE -ne 0) { Fail "could not create the virtual environment" }
}
if (-not (Test-Path -LiteralPath $vpy)) {
    Fail ("the virtual environment has no venv\Scripts\python.exe. Delete the venv folder, check that Python 3.12 from" +
          " python.org is installed (not the Microsoft Store version), then run setup.bat again.")
}
Say "Installing packages (about 2 GB the first time: NumPy, SciPy, Astropy, SEP, CuPy + NVIDIA CUDA runtime) ..."
& $vpy -m pip install --upgrade --disable-pip-version-check pip
if ($LASTEXITCODE -ne 0) { Fail "pip upgrade failed (check the internet connection)" }
& $vpy -m pip install --disable-pip-version-check -r requirements-win.txt
if ($LASTEXITCODE -ne 0) { Fail "package install failed (see the messages above)" }

# 4) quick check: can CuPy run a kernel on the GPU?
Say "Checking CUDA from Python ..."
& $vpy benchmark.py --check
if ($LASTEXITCODE -ne 0) {
    Fail ("CUDA does not work from Python (message above), so the GPU part cannot run.`n" +
          "  Try: update the NVIDIA driver (NVIDIA App or nvidia.com/drivers); in Armoury Crate set GPU Mode to Ultimate or" +
          " Standard (not Eco); restart; run setup.bat again.`n" +
          "  To measure the CPU alone meanwhile: run_benchmark.bat --cpu-only")
}
# 5) the real python.exe that runs CUDA: venv\Scripts\python.exe is only a launcher that starts the base Python,
#    so an NVIDIA per-program setting must name the base file (README step 5). Written from Python as UTF-8 with a
#    BOM (QA eb4ece1 M3) so a non-ASCII Windows user name is not turned into "?".
$note = Join-Path $PSScriptRoot "python-for-nvidia-setting.txt"
& $vpy -c "import sys, pathlib; pathlib.Path(sys.argv[1]).write_text(sys._base_executable, encoding='utf-8-sig')" $note 2>$null
if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $note)) {
    $base = Get-Content -LiteralPath $note -Encoding UTF8 -TotalCount 1
    Say ""
    Say "For the optional NVIDIA setting (README step 5) the program to add is:"
    Say "  $base"
    Say "  (also saved in python-for-nvidia-setting.txt)"
}
Say ""
Say "Setup finished. Next: double-click run_benchmark.bat"
exit 0
