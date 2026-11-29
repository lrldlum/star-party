"""Packaging tests: script rules, zip layout, CUDA check, and setup.ps1 scenarios on Windows."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
WIN = REPO / "packaging" / "windows"


def _load(name: str, filename: str):
    """Load a packaging/windows module by path. `import packaging` is the PyPI library."""
    spec = importlib.util.spec_from_file_location(name, WIN / filename)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module
SCRIPTS = ["setup.bat", "setup.ps1", "start_host.bat", "start_uploader.bat"]
FORBIDDEN = (
    "netsh advfirewall",
    "reg add",
    "sc create",
    "schtasks",
    "New-NetFirewallRule",
    "Set-ExecutionPolicy",
    "Start-Process -Verb RunAs",
)


def _powershell() -> str | None:
    for name in ("powershell", "pwsh"):
        found = shutil.which(name)
        if found:
            return found
    return None


def test_scripts_do_not_change_the_system():
    for name in SCRIPTS:
        text = (WIN / name).read_text(encoding="utf-8")
        for banned in FORBIDDEN:
            assert banned not in text, f"{name} contains {banned}"
    setup = (WIN / "setup.bat").read_text(encoding="utf-8")
    assert "powershell" not in setup.lower()
    assert "python\\python.exe" in setup
    assert "-CpuOnly" in setup
    host = (WIN / "start_host.bat").read_text(encoding="utf-8")
    uploader = (WIN / "start_uploader.bat").read_text(encoding="utf-8")
    assert "launch_host.py" in host
    assert "python\\python.exe" in host
    assert "-m host.uploader.run" in uploader
    assert "python\\python.exe" in uploader
    assert "pause" in host and "pause" in uploader
    assert "activate" not in host.lower()
    platform = (REPO / "host" / "platform" / "windows.py").read_text(encoding="utf-8")
    for banned in ("netsh advfirewall", "reg add", "sc create", "schtasks", "New-NetFirewallRule"):
        assert banned not in platform


def test_requirements_pins_match_the_bench_and_drop_server_only_packages():
    text = (WIN / "requirements-host-win.txt").read_text(encoding="utf-8")
    body = "\n".join(line for line in text.splitlines() if line.strip() and not line.strip().startswith("#"))
    for pin in (
        "numpy==2.1.3",
        "scipy==1.18.1",
        "astropy==8.0.2",
        "sep==1.4.1",
        "cupy-cuda12x[ctk]==14.2.0",
        "cuda-toolkit==12.9.2",
        "smbprotocol==1.17.0",
        "zeroconf==0.154.0",
        "fastapi==0.162.7",
    ):
        assert pin in body
    assert "psycopg" not in body
    assert "boto3" not in body
    bench = (REPO / "backend" / "tools" / "cuda_bench" / "requirements-win.txt").read_text(encoding="utf-8")
    for pin in ("numpy==2.1.3", "scipy==1.18.1", "astropy==8.0.2", "sep==1.4.1",
                "cupy-cuda12x[ctk]==14.2.0", "cuda-toolkit==12.9.2"):
        assert pin in bench


def test_cloudflared_sha_is_the_same_in_the_platform_and_setup():
    from host.platform.windows import CLOUDFLARED_SHA256
    ps1 = (WIN / "setup.ps1").read_text(encoding="utf-8")
    assert CLOUDFLARED_SHA256 in ps1
    assert CLOUDFLARED_SHA256 == "555b46c85582461d189cac30d14ad05480d612613801be9f110b8ce08c5b2113"
    assert "2026.11.2" in ps1


def test_readme_covers_the_justin_steps():
    text = (WIN / "README.txt").read_text(encoding="utf-8")
    for phrase in (
        "Unblock",
        "More info",
        "Run anyway",
        "Private networks",
        "Allow access",
        "python-3.12.10-amd64.exe",
        "3.14",
        "Ultimate",
        "Eco",
        "Armoury Crate",
        "Sysmem Fallback",
        "Driver Default",
        "10.0.0.1",
        "Bridge",
        "Venue Wi-Fi",
        "LOCALAPPDATA",
        "data_dir",
        "disk_cap_gb",
        "min_free_gb",
        "host.log",
        "secrets.json",
        "python-for-nvidia-setting.txt",
        "start_uploader.bat",
        "ASUS TUF",
    ):
        assert phrase in text, phrase


def test_check_gpu_defaults_are_six_full_frames():
    args = _load("starparty_check_gpu", "check_gpu.py").build_parser().parse_args([])
    assert (args.frames, args.width, args.height, args.fake_cupy) == (6, 6248, 4176, False)


def test_cuda_check_cpu_does_not_import_session():
    env = os.environ.copy()
    env["STACK_BACKEND"] = "cpu"
    env["PYTHONPATH"] = str(WIN) + os.pathsep + env.get("PYTHONPATH", "")
    probe = (
        "import os, sys\n"
        "import cuda_check\n"
        "rc = cuda_check.main()\n"
        "assert rc == 0\n"
        "assert 'app.engine.session' not in sys.modules\n"
        "print('NO_SESSION')\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", probe], cwd=WIN, env=env,
        capture_output=True, text=True, check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "CPU only" in done.stdout
    assert "NO_SESSION" in done.stdout


def test_zip_layout_is_code_only_and_crlf(tmp_path):
    zip_path = _load("starparty_build_zip", "build_zip.py").build(tmp_path)
    assert zip_path.name.startswith("StarPartyHost-")
    assert zip_path.stat().st_size > 0
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
    root = names[0].split("/")[0]
    assert root.startswith("StarPartyHost-")

    for leaf in (
        "/setup.bat", "/setup.ps1", "/start_host.bat", "/start_uploader.bat",
        "/README.txt", "/VERSION.txt", "/requirements-host-win.txt",
        "/check_gpu.py", "/cuda_check.py", "/bin/",
        "/app/host/platform/windows.py",
        "/app/backend/app/engine/gpu.py",
        "/app/backend/tools/cuda_bench/benchmark.py",
        "/app/backend/app/static/webapp/",
    ):
        assert any(name.startswith(root + leaf.rstrip("/")) or name == root + leaf or name.endswith(leaf)
                   for name in names), leaf
    assert not any(name.endswith("cloudflared.exe") for name in names)
    assert not any("/venv/" in name for name in names)
    assert not any(name.endswith(".whl") for name in names)
    with zipfile.ZipFile(zip_path) as archive:
        for leaf in ("setup.bat", "setup.ps1", "start_host.bat", "README.txt", "VERSION.txt",
                     "requirements-host-win.txt"):
            data = archive.read(f"{root}/{leaf}")
            assert b"\r\n" in data
            assert b"\n" not in data.replace(b"\r\n", b"")
        version = archive.read(f"{root}/VERSION.txt").decode("utf-8")
    assert "Star Party Host" in version
    print(f"ZIP_BYTES {zip_path.stat().st_size}")


def test_smoke_helpers_redact_and_count():
    smoke = _load("starparty_smoke_test", "smoke_test.py")
    firewall_rule_count, redact, write_fits = smoke.firewall_rule_count, smoke.redact, smoke.write_fits
    sample = "Rule Name:                          Core Networking\r\n----\r\nRule Name: Foo\r\n"
    assert firewall_rule_count(sample) == 2
    hidden = redact('token spi_abcdef invite "host_key": "secret-value" Bearer abc.def #key=zzzz')
    assert "spi_abcdef" not in hidden
    assert "secret-value" not in hidden
    assert "abc.def" not in hidden
    assert "zzzz" not in hidden
    # write_fits is checked by reading the header only
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "a.fits"
        write_fits(path, 7)
        assert path.read_bytes().startswith(b"SIMPLE  =                    T")


@pytest.mark.skipif(_powershell() is None or sys.platform != "win32", reason="Windows PowerShell setup scenarios")
def test_setup_refuses_python_314_and_missing_python(tmp_path):
    fake = tmp_path / "fake-py"
    fake.mkdir()
    (fake / "python.cmd").write_text("@echo off\r\necho 3 14 1\r\nexit /b 0\r\n", encoding="ascii")
    refused = _run_setup(tmp_path / "kit314", {"PATH": str(fake), "PATHEXT": ".CMD;.EXE;.BAT"})
    assert refused.returncode != 0
    assert "3.14 does NOT" in refused.stdout
    assert "python-3.12.10-amd64.exe" in refused.stdout
    assert "SETUP STOPPED" in refused.stdout
    empty = tmp_path / "empty-path"
    empty.mkdir()
    missing = _run_setup(tmp_path / "kit-missing", {"PATH": str(empty), "PATHEXT": ".CMD;.EXE;.BAT"})
    assert missing.returncode != 0
    assert "python-3.12.10-amd64.exe" in missing.stdout
    assert "SETUP STOPPED" in missing.stdout


@pytest.mark.skipif(_powershell() is None or sys.platform != "win32", reason="Windows venv layout")
def test_setup_is_idempotent_and_tolerates_spaces_and_non_ascii(tmp_path):
    env = {
        "STARPARTY_SETUP_SKIP_PIP": "1",
        "STARPARTY_SETUP_SKIP_CLOUDFLARED": "1",
    }
    first = _run_setup(tmp_path / "kit", env)
    assert first.returncode == 0, first.stdout + first.stderr
    assert "Creating the virtual environment" in first.stdout
    assert "Setup finished" in first.stdout
    second = _run_setup(tmp_path / "kit", env, fresh=False)
    assert second.returncode == 0, second.stdout + second.stderr
    assert "Creating the virtual environment" not in second.stdout
    assert "Setup finished" in second.stdout
    odd = tmp_path / "Star Party" / "José"
    done = _run_setup(odd, env)
    assert done.returncode == 0, done.stdout + done.stderr
    note = odd / "python-for-nvidia-setting.txt"
    assert note.is_file()
    raw = note.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert b"python" in raw.lower()


@pytest.mark.skipif(_powershell() is None or sys.platform != "win32", reason="Windows setup.ps1")
def test_setup_deletes_a_bad_cloudflared_download(tmp_path):
    bad = tmp_path / "bad.exe"
    bad.write_bytes(b"this is not cloudflared")
    kit = tmp_path / "kit"
    failed = _run_setup(kit, {
        "STARPARTY_SETUP_SKIP_INSTALL": "1",
        "STARPARTY_CLOUDFLARED_URL": str(bad),
        "STARPARTY_CLOUDFLARED_SHA256": "0" * 64,
    })
    assert failed.returncode != 0
    assert "sha256" in failed.stdout.lower()
    assert not (kit / "bin" / "cloudflared.exe").exists()
    assert not (kit / "bin" / "cloudflared.exe.partial").exists()
    good = tmp_path / "good.exe"
    payload = b"cloudflared-stand-in"
    good.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    ok = _run_setup(tmp_path / "kit-good", {
        "STARPARTY_SETUP_SKIP_INSTALL": "1",
        "STARPARTY_CLOUDFLARED_URL": str(good),
        "STARPARTY_CLOUDFLARED_SHA256": digest,
    })
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "sha256 OK" in ok.stdout
    stored = tmp_path / "kit-good" / "bin" / "cloudflared.exe"
    assert stored.read_bytes() == payload
    again = _run_setup(tmp_path / "kit-good", {
        "STARPARTY_SETUP_SKIP_INSTALL": "1",
        "STARPARTY_CLOUDFLARED_URL": str(good),
        "STARPARTY_CLOUDFLARED_SHA256": digest,
    }, fresh=False)
    assert again.returncode == 0, again.stdout + again.stderr
    assert "already present" in again.stdout


def _run_setup(kit: Path, extra: dict, fresh: bool = True) -> subprocess.CompletedProcess[str]:
    if fresh:
        if kit.exists():
            shutil.rmtree(kit)
        kit.mkdir(parents=True)
        for name in ("setup.ps1", "setup.bat", "requirements-host-win.txt", "cuda_check.py", "engine_loader.py"):
            shutil.copy(WIN / name, kit / name)
    env = os.environ.copy()
    env.update(extra)
    env.setdefault("STARPARTY_NO_PAUSE", "1")
    # Keep Windows itself usable when a test replaces PATH.
    for key in ("SystemRoot", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE", "HOMEPATH"):
        if key in os.environ:
            env.setdefault(key, os.environ[key])
    return subprocess.run(
        [_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(kit / "setup.ps1")],
        cwd=kit, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
        check=False,
    )
