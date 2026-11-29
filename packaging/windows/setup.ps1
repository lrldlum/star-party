# Star Party Host - one-time setup (no admin; everything stays in this folder).
# Runs from setup.bat with -ExecutionPolicy Bypass for this window only. No policy change.
param(
    [switch]$CpuOnly
)
$ErrorActionPreference = "Continue"
# Process-local. Windows PowerShell 5.1 otherwise draws a progress bar that makes downloads very slow.
$ProgressPreference = "SilentlyContinue"
Set-Location -LiteralPath $PSScriptRoot
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch {}

function Say($m) { Write-Host $m }
function Fail($m) { Write-Host ""; Write-Host "SETUP STOPPED: $m" -ForegroundColor Red; exit 1 }
# .NET, not Get-FileHash: on the windows-latest image that cmdlet was not loaded and every
# download looked like a mismatch (CI 2026-11-29).
function Get-StarPartySha256([string]$LiteralPath) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $stream = [System.IO.File]::Open($LiteralPath, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::Read)
    try {
        $hash = $sha.ComputeHash($stream)
    } finally {
        $stream.Dispose()
        $sha.Dispose()
    }
    return ([System.BitConverter]::ToString($hash)).Replace("-", "").ToLower()
}

# Pinned cloudflared 2026.11.2 windows-amd64. Must match host/platform/windows.py CLOUDFLARED_SHA256.
$CloudflaredUrl = "https://github.com/cloudflare/cloudflared/releases/download/2026.11.2/cloudflared-windows-amd64.exe"
$CloudflaredSha = "555b46c85582461d189cac30d14ad05480d612613801be9f110b8ce08c5b2113"
if ($env:STARPARTY_CLOUDFLARED_URL) { $CloudflaredUrl = $env:STARPARTY_CLOUDFLARED_URL }
if ($env:STARPARTY_CLOUDFLARED_SHA256) { $CloudflaredSha = $env:STARPARTY_CLOUDFLARED_SHA256.ToLower() }

# The Linux-built zip already contains python\python.exe, the wheels, and cloudflared.
# Do not download anything over that. setup.bat is what Justin runs.
$Embedded = Join-Path $PSScriptRoot "python\python.exe"
if (Test-Path -LiteralPath $Embedded) {
    Say "Python is already in this folder (embeddable). Run setup.bat. Nothing to download."
    if ($CpuOnly) {
        Set-Content -LiteralPath (Join-Path $PSScriptRoot "cpu-only.flag") -Value "cpu-only" -Encoding ascii
    }
    Say "Setup finished"
    exit 0
}

Say "== Star Party Host setup =="

$cpuOnly = [bool]$CpuOnly
if ($env:STARPARTY_CPU_ONLY -eq "1") { $cpuOnly = $true }

# 1) NVIDIA driver. Missing driver is a warning: the host stacks on the CPU.
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if (-not $smi -and $env:SystemRoot -and (Test-Path (Join-Path $env:SystemRoot "System32\nvidia-smi.exe"))) {
    $smi = Get-Item (Join-Path $env:SystemRoot "System32\nvidia-smi.exe")
}
if ($smi) {
    $smiPath = if ($smi.Source) { $smi.Source } else { $smi.FullName }
    $gpu = & $smiPath --query-gpu=name,driver_version,memory.total --format=csv,noheader 2>$null
    $head = (& $smiPath 2>$null) -join "`n"
    $cuda = if ($head -match "CUDA Version:\s*([0-9.]+)") { $Matches[1] } else { "?" }
    Say "NVIDIA GPU: $gpu  (driver supports CUDA $cuda)"
    if ($cuda -ne "?" -and [int]($cuda.Split(".")[0]) -lt 12) {
        Say "WARNING: the NVIDIA driver only supports CUDA $cuda. Update it (NVIDIA App, or nvidia.com/drivers) to use the GPU."
        Say "         Star Party Host will stack on the CPU only until then."
        $cpuOnly = $true
    }
} else {
    Say "WARNING: nvidia-smi was not found. The NVIDIA driver may be missing. Star Party Host will stack on the CPU only."
    Say "         Install the latest GeForce driver from https://www.nvidia.com/drivers (or the NVIDIA App) to use the GPU."
    $cpuOnly = $true
}

# 2) Python 3.11 / 3.12 / 3.13, 64-bit. Same refusal text as the CUDA bench kit.
$py = $null
$probe = "import sys; print(sys.version_info[0], sys.version_info[1], int(sys.maxsize > 2**32))"
$candidates = @(@("py", "-3.12"), @("py", "-3.13"), @("py", "-3.11"), @("python"), @("python3"))
foreach ($c in $candidates) {
    if (-not (Get-Command $c[0] -ErrorAction SilentlyContinue)) { continue }
    try {
        $args2 = @()
        if ($c.Count -gt 1) { $args2 += $c[1] }
        $args2 += @("-c", $probe)
        $out = (& $c[0] @args2 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $out -match "^3 (11|12|13) 1$") {
            $py = $c
            Say "Python 3.$($Matches[1]) (64-bit) via $($c -join ' ')"
            break
        }
    } catch {}
}
if (-not $py) {
    Fail ("Python 3.12 (64-bit) was not found (3.11 and 3.13 also work; 3.14 does NOT: the pinned NumPy 2.1.3 has no 3.14 build).`n" +
          "  Download: https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe`n" +
          "  In the installer tick 'Add python.exe to PATH' and choose Install Now (it installs for your user only, no admin).`n" +
          "  Then run setup.bat again.")
}

$skipInstall = $env:STARPARTY_SETUP_SKIP_INSTALL -eq "1"
$skipPip = $env:STARPARTY_SETUP_SKIP_PIP -eq "1" -or $skipInstall
$vpy = Join-Path $PSScriptRoot "venv\Scripts\python.exe"

if ($skipInstall) {
    Say "Skipping the virtual environment and package install (STARPARTY_SETUP_SKIP_INSTALL)."
} else {
    if (-not (Test-Path -LiteralPath $vpy)) {
        Say "Creating the virtual environment in .\venv ..."
        $a = @()
        if ($py.Count -gt 1) { $a += $py[1] }
        $a += @("-m", "venv", "venv")
        & $py[0] @a
        if ($LASTEXITCODE -ne 0) { Fail "could not create the virtual environment" }
    }
    if (-not (Test-Path -LiteralPath $vpy)) {
        Fail ("the virtual environment has no venv\Scripts\python.exe. Delete the venv folder, check that Python 3.12 from" +
              " python.org is installed (not the Microsoft Store version), then run setup.bat again.")
    }
    if ($skipPip) {
        Say "Skipping package install (STARPARTY_SETUP_SKIP_PIP)."
    } else {
        $reqSrc = Join-Path $PSScriptRoot "requirements-host-win.txt"
        $req = $reqSrc
        if ($cpuOnly) {
            Say "CPU only: not installing the CUDA wheels."
            $req = Join-Path $PSScriptRoot "venv\requirements-cpu.txt"
            $keep = @()
            foreach ($line in @(Get-Content -LiteralPath $reqSrc)) {
                if ($line -match '^\s*(cupy-cuda12x|cuda-toolkit)\b') { continue }
                $keep += $line
            }
            Set-Content -LiteralPath $req -Value $keep -Encoding ascii
        }
        Say "Installing packages (first run downloads NumPy, SciPy, Astropy and the rest; CUDA adds about 2 GB) ..."
        & $vpy -m pip install --upgrade --disable-pip-version-check pip
        if ($LASTEXITCODE -ne 0) { Fail "pip upgrade failed (check the internet connection)" }
        & $vpy -m pip install --disable-pip-version-check --only-binary=:all: -r $req
        if ($LASTEXITCODE -ne 0) { Fail "package install failed (see the messages above)" }
        if ($cpuOnly) {
            Say "CPU only: the CUDA wheels were not installed. Star Party Host will stack on the CPU."
        } else {
            Say "Checking CUDA from Python ..."
            & $vpy (Join-Path $PSScriptRoot "cuda_check.py")
            if ($LASTEXITCODE -ne 0) {
                Say "CPU only: the CUDA check did not succeed. Star Party Host will stack on the CPU."
            }
        }
    }
}

# session.py imports fcntl at load time. Copy a small shim into this venv only (not a system change).
if (Test-Path -LiteralPath $vpy) {
    $compat = Join-Path $PSScriptRoot "fcntl_compat.py"
    if (Test-Path -LiteralPath $compat) {
        $site = (& $vpy -c "import sysconfig; print(sysconfig.get_path('purelib'))" | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $site) {
            New-Item -ItemType Directory -Force -Path $site | Out-Null
            Copy-Item -LiteralPath $compat -Destination (Join-Path $site "fcntl.py") -Force
            $shims = Join-Path $PSScriptRoot "import_shims"
            if (Test-Path -LiteralPath $shims) {
                Copy-Item -Path (Join-Path $shims "*") -Destination $site -Recurse -Force
            }
            Say "Installed the Windows import shims into the venv."
        }
    }
}

# The venv python.exe is a launcher. An NVIDIA per-program setting must name the base interpreter.
# Written from Python as UTF-8 with a BOM so a non-ASCII user name is not turned into "?".
if (Test-Path -LiteralPath $vpy) {
    $note = Join-Path $PSScriptRoot "python-for-nvidia-setting.txt"
    & $vpy -c "import sys, pathlib; pathlib.Path(sys.argv[1]).write_text(sys._base_executable, encoding='utf-8-sig')" $note
    if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $note)) {
        $base = Get-Content -LiteralPath $note -Encoding UTF8 -TotalCount 1
        Say ""
        Say "For the optional NVIDIA setting (README, CUDA memory) the program to add is:"
        Say "  $base"
        Say "  (also saved in python-for-nvidia-setting.txt)"
    }
}

if ($env:STARPARTY_SETUP_SKIP_CLOUDFLARED -eq "1") {
    Say "Skipping the cloudflared download (STARPARTY_SETUP_SKIP_CLOUDFLARED)."
} else {
    $bin = Join-Path $PSScriptRoot "bin"
    New-Item -ItemType Directory -Force -Path $bin | Out-Null
    $dest = Join-Path $bin "cloudflared.exe"
    $part = Join-Path $bin "cloudflared.exe.partial"
    $haveOk = $false
    if (Test-Path -LiteralPath $dest) {
        $have = Get-StarPartySha256 $dest
        if ($have -eq $CloudflaredSha.ToLower()) {
            Say "cloudflared.exe is already present and the sha256 matches."
            $haveOk = $true
        } else {
            Say "cloudflared.exe is present but the sha256 does not match. Downloading it again."
            Remove-Item -LiteralPath $dest -Force
        }
    }
    if (-not $haveOk) {
        if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Force }
        Say "Downloading cloudflared $CloudflaredUrl"
        $copied = $false
        try { $copied = Test-Path -LiteralPath $CloudflaredUrl } catch { $copied = $false }
        try {
            if ($copied) {
                Copy-Item -LiteralPath $CloudflaredUrl -Destination $part -Force
            } else {
                [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
                Invoke-WebRequest -Uri $CloudflaredUrl -OutFile $part -UseBasicParsing
            }
        } catch {
            if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Force }
            Fail "could not download cloudflared ($($_.Exception.Message))"
        }
        if (-not (Test-Path -LiteralPath $part)) {
            Fail "cloudflared download produced no file"
        }
        $got = Get-StarPartySha256 $part
        if ($got -ne $CloudflaredSha.ToLower()) {
            Remove-Item -LiteralPath $part -Force
            Fail "cloudflared sha256 does not match.`n  expected $CloudflaredSha`n  got      $got`nThe download was deleted."
        }
        Move-Item -LiteralPath $part -Destination $dest -Force
        Say "cloudflared.exe sha256 OK."
    }
}

Say ""
Say "Setup finished"
exit 0
