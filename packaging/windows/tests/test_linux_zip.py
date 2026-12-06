"""Linux checks for the Windows zip built without a Windows runner."""

from __future__ import annotations

import hashlib
import importlib.util
import stat
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
WIN = REPO / "packaging" / "windows"


def _load():
    spec = importlib.util.spec_from_file_location("starparty_linux_build", WIN / "linux_build.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["starparty_linux_build"] = module
    spec.loader.exec_module(module)
    return module


BUILD = _load()


def _minimal_pe(machine: int = 0x8664, magic: int = 0x20B) -> bytes:
    blob = bytearray(128)
    blob[0:2] = b"MZ"
    blob[0x3C:0x40] = (64).to_bytes(4, "little")
    blob[64:68] = b"PE\0\0"
    blob[68:70] = machine.to_bytes(2, "little")
    blob[88:90] = magic.to_bytes(2, "little")
    return bytes(blob)


def test_wheel_filter_accepts_win_amd64_and_pure_wheels_only():
    BUILD.reject_foreign_distribution("numpy-2.1.3-cp312-cp312-win_amd64.whl")
    BUILD.reject_foreign_distribution("fastapi-0.162.7-py3-none-any.whl")
    with pytest.raises(RuntimeError, match="non-win_amd64"):
        BUILD.reject_foreign_distribution("numpy-2.1.3-cp312-cp312-manylinux_2_17_x86_64.whl")
    with pytest.raises(RuntimeError, match="non-win_amd64"):
        BUILD.reject_foreign_distribution("numpy-2.1.3-cp312-cp312-win32.whl")
    with pytest.raises(RuntimeError, match="sdist-only"):
        BUILD.reject_foreign_distribution("numpy-2.1.3.tar.gz")


def test_pe32_plus_rejects_elf_and_32_bit(tmp_path):
    good = _minimal_pe()
    assert BUILD.pe_kind(good) == (0x8664, 0x20B)
    with pytest.raises(ValueError):
        BUILD.pe_kind(b"\x7fELF")
    bad = tmp_path / "win32.dll"
    bad.write_bytes(_minimal_pe(0x14C, 0x10B))
    with pytest.raises(RuntimeError, match="not PE32"):
        BUILD.assert_pe32_plus_x64_file(bad)


def test_audit_rejects_a_linux_shared_object(tmp_path):
    native = tmp_path / "python312.dll"
    native.write_bytes(_minimal_pe())
    so = tmp_path / "libevil.so"
    so.write_bytes(b"\x7fELF")
    with pytest.raises(RuntimeError, match="Linux shared object"):
        BUILD.audit_tree(tmp_path)
    so.unlink()
    BUILD.audit_tree(tmp_path)


def test_pth_lists_site_packages_and_the_app():
    text = BUILD.pth_bytes().decode("ascii")
    assert "\r\n" in text
    for line in BUILD.PTH_LINES:
        assert line in text.splitlines()
    assert text.splitlines()[-1] == "import site"


def test_bats_quote_the_unzip_root_and_name_real_files():
    for name in ("setup.bat", "start_host.bat", "start_uploader.bat", "run_tests_windows.bat"):
        text = (WIN / name).read_text(encoding="utf-8")
        assert '%~dp0' in text
        assert "python\\python.exe" in text
        for banned in ("netsh advfirewall", "reg add", "RunAs", "powershell"):
            assert banned not in text
    host = (WIN / "start_host.bat").read_text(encoding="utf-8")
    assert '"%PY%"' in host
    assert "launch_host.py" in host
    runner = (WIN / "run_tests_windows.bat").read_text(encoding="utf-8")
    assert "test_busy_port.py" in runner
    assert "tuf_checks.py" in runner
    assert "check_gpu.py" in runner
    assert "windows-test-results.txt" in runner


def test_zip_writer_is_reproducible(tmp_path):
    stamp = (2026, 11, 29, 3, 0, 0)
    first = tmp_path / "a"
    second = tmp_path / "b"
    for tree, name in ((first, "one"), (second, "two")):
        folder = tree / "StarPartyHost-abc"
        (folder / "python").mkdir(parents=True)
        (folder / "python" / "python.exe").write_bytes(_minimal_pe())
        (folder / "readme.txt").write_bytes(b"same\r\n")
        BUILD.write_zip(folder, tree / f"{name}.zip", stamp)
    assert hashlib.sha256((first / "one.zip").read_bytes()).hexdigest() == hashlib.sha256(
        (second / "two.zip").read_bytes()
    ).hexdigest()


def test_cloudflared_pin_matches_the_platform_module():
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from host.platform.cloudflared import (
        CLOUDFLARED_WINDOWS_AMD64_BYTES,
        CLOUDFLARED_WINDOWS_AMD64_SHA256,
    )
    assert CLOUDFLARED_WINDOWS_AMD64_SHA256 == "555b46c85582461d189cac30d14ad05480d612613801be9f110b8ce08c5b2113"
    assert CLOUDFLARED_WINDOWS_AMD64_BYTES == 55_470_800
    assert BUILD.PYTHON_VERSION == "3.12.10"
    assert len(BUILD.PYTHON_EMBED_SHA256) == 64


def test_vendored_zip_contract(tmp_path):
    """Build the real zip (cached wheels) and check layout, PE images, and the size budget."""
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    out = tmp_path / "dist-win"
    zip_path = BUILD.build(out, repo=REPO, cache=Path.home() / ".cache" / "starparty-win")
    assert zip_path.name.startswith("StarPartyHost-")
    assert zip_path.name.endswith("-win64.zip")
    size = zip_path.stat().st_size
    assert BUILD.MIN_ZIP_BYTES <= size <= BUILD.MAX_ZIP_BYTES
    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    side = (out / f"{zip_path.name}.sha256").read_text(encoding="utf-8")
    assert side.startswith(digest)
    info = (out / "build_info.json").read_text(encoding="utf-8")
    assert "3.12.10" in info
    assert "wheels" in info
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        root = names[0].split("/")[0]
        pth = archive.read(f"{root}/python/python312._pth")
        assert b"Lib\\site-packages" in pth
        assert b"..\\app" in pth
        assert b"import site" in pth
        assert b"\r\n" in archive.read(f"{root}/start_host.bat")
        for rel in BUILD.BAT_PATHS:
            assert f"{root}/{rel}" in names
        assert not any(name.endswith(".so") or ".so." in name for name in names)
        assert any(name.endswith("cupy/__init__.py") or "/cupy/" in name for name in names)
        assert any(name.endswith("cloudflared.exe") for name in names)
    again = tmp_path / "dist-win-2"
    second = BUILD.build(again, repo=REPO, cache=Path.home() / ".cache" / "starparty-win")
    assert hashlib.sha256(second.read_bytes()).hexdigest() == digest


def test_shell_script_is_executable():
    script = WIN / "build_zip_linux.sh"
    mode = script.stat().st_mode
    assert mode & stat.S_IXUSR
    text = script.read_text(encoding="utf-8")
    assert "linux_build.py" in text
    assert "set -euo pipefail" in text
