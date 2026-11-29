"""Build the portable Windows zip on Linux.

Downloads the pinned CPython embeddable package and win_amd64 wheels, checks
every binary, and writes a reproducible zip. Wall-clock time stays in
build_info.json next to the zip, not inside it.

    python3 packaging/windows/linux_build.py --out dist-win
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

# Official python.org embeddable package, same minor version as the CUDA bench kit.
PYTHON_VERSION = "3.12.10"
PYTHON_EMBED_NAME = f"python-{PYTHON_VERSION}-embed-amd64.zip"
PYTHON_EMBED_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/{PYTHON_EMBED_NAME}"
PYTHON_EMBED_SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"

# The zip must contain Python, NumPy, CuPy, and cloudflared, and must stay
# under a few gigabytes so a stray full-toolkit sdist cannot sneak in.
MIN_ZIP_BYTES = 1_200_000_000
MAX_ZIP_BYTES = 3_000_000_000

PTH_LINES = (
    "python312.zip",
    ".",
    "..",
    r"Lib\site-packages",
    r"..\app",
    r"..\app\backend",
    "import site",
)

ROOT_FILES = (
    "setup.bat",
    "setup.ps1",
    "start_host.bat",
    "start_uploader.bat",
    "run_tests_windows.bat",
    "launch_host.py",
    "tuf_checks.py",
    "README.txt",
    "requirements-host-win.txt",
    "check_gpu.py",
    "cuda_check.py",
    "engine_loader.py",
    "fcntl_compat.py",
)
TEXT_CRLF = {
    "setup.bat",
    "setup.ps1",
    "start_host.bat",
    "start_uploader.bat",
    "run_tests_windows.bat",
    "README.txt",
    "VERSION.txt",
    "requirements-host-win.txt",
    "python-for-nvidia-setting.txt",
}
SKIP_DIRS = {"__pycache__", ".pytest_cache", "tests"}
# These are the paths the bat files name. The zip test checks each one exists.
BAT_PATHS = (
    "python/python.exe",
    "python/python312._pth",
    "bin/cloudflared.exe",
    "launch_host.py",
    "check_gpu.py",
    "tuf_checks.py",
    "app/host/tests/test_busy_port.py",
    "app/host/network/tests/win_tunnel_shutdown.py",
    "app/host/network/tests/test_qa_shutdown_lan.py",
    "app/host/network/tests/test_win_job.py",
)

EXTRA_APP_FILES = (
    "host/network/tests/__init__.py",
    "host/network/tests/conftest.py",
    "host/network/tests/fakes.py",
    "host/network/tests/win_tunnel_shutdown.py",
    "host/network/tests/test_qa_shutdown_lan.py",
    "host/network/tests/test_win_job.py",
)


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def to_crlf(data: bytes) -> bytes:
    text = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return text.replace(b"\n", b"\r\n")


def pth_bytes() -> bytes:
    return to_crlf(("\n".join(PTH_LINES) + "\n").encode("ascii"))


def wheel_platform(name: str) -> str:
    """PEP 427 platform tag, the last dash-separated field before .whl."""
    if not name.endswith(".whl"):
        raise ValueError(f"not a wheel: {name}")
    return name[:-4].split("-")[-1]


def reject_foreign_distribution(name: str) -> None:
    """Fail on sdists and on any wheel that is not win_amd64 or pure Python."""
    lower = name.lower()
    if lower.endswith((".tar.gz", ".zip", ".tar.bz2")):
        raise RuntimeError(f"sdist-only dependency slipped in: {name}")
    if not lower.endswith(".whl"):
        raise RuntimeError(f"not a wheel: {name}")
    platform = wheel_platform(name)
    if platform == "any":
        return
    if platform != "win_amd64":
        raise RuntimeError(f"non-win_amd64 wheel slipped in: {name}")


def pe_kind(data: bytes) -> tuple[int, int]:
    """Return (machine, optional-header magic) for a PE image."""
    if len(data) < 64 or data[:2] != b"MZ":
        raise ValueError("not a PE image")
    pe_off = int.from_bytes(data[0x3C:0x40], "little")
    if pe_off < 0 or pe_off + 26 > len(data):
        raise ValueError("PE header is out of range")
    if data[pe_off:pe_off + 4] != b"PE\0\0":
        raise ValueError("missing PE signature")
    machine = int.from_bytes(data[pe_off + 4:pe_off + 6], "little")
    magic = int.from_bytes(data[pe_off + 24:pe_off + 26], "little")
    return machine, magic


def _pe_window(path: Path) -> bytes:
    with path.open("rb") as handle:
        head = handle.read(64)
        if len(head) < 64 or head[:2] != b"MZ":
            return head
        pe_off = int.from_bytes(head[0x3C:0x40], "little")
        handle.seek(0)
        return handle.read(pe_off + 32)


def assert_pe32_plus_x64_file(path: Path) -> None:
    window = _pe_window(path)
    machine, magic = pe_kind(window)
    if machine != 0x8664 or magic != 0x20B:
        raise RuntimeError(
            f"{path} is not PE32+ x86-64 (machine={machine:#x}, magic={magic:#x})"
        )


def audit_tree(root: Path) -> None:
    """Every native image is PE32+ x86-64. No Linux shared objects."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(dirnames)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            lower = name.lower()
            if lower.endswith(".so") or ".so." in lower:
                raise RuntimeError(f"Linux shared object in the Windows zip: {path}")
            if lower.endswith((".pyd", ".dll", ".exe")):
                assert_pe32_plus_x64_file(path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, dest: Path, sha256: str, label: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and sha256_file(dest) == sha256:
        return
    partial = dest.with_suffix(dest.suffix + ".partial")
    if partial.exists():
        partial.unlink()
    print(f"download {label}", flush=True)
    with urllib.request.urlopen(url, timeout=120) as response, partial.open("wb") as out:
        shutil.copyfileobj(response, out, length=1024 * 1024)
    got = sha256_file(partial)
    if got != sha256:
        partial.unlink()
        raise RuntimeError(f"{label} sha256 {got} != {sha256}")
    partial.replace(dest)


def git_output(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args], text=True, stderr=subprocess.DEVNULL,
    ).strip()


def git_identity(repo: Path) -> tuple[str, str, tuple[int, int, int, int, int, int]]:
    full = git_output(repo, "rev-parse", "HEAD")
    short = git_output(repo, "rev-parse", "--short=12", "HEAD")
    stamp = int(git_output(repo, "show", "-s", "--format=%ct", "HEAD"))
    when = datetime.fromtimestamp(stamp, timezone.utc)
    date_time = (when.year, when.month, when.day, when.hour, when.minute, when.second)
    return full, short, date_time


def split_requirements(text: str) -> tuple[str, str]:
    cpu: list[str] = []
    cuda: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and (
            "cupy" in stripped.lower() or stripped.lower().startswith("cuda-toolkit")
        ):
            cuda.append(line)
        else:
            cpu.append(line)
    if not any("cupy" in line.lower() for line in cuda):
        raise RuntimeError("requirements-host-win.txt has no cupy pin")
    return "\n".join(cpu) + "\n", "\n".join(cuda) + "\n"


def pip_download(req_cpu: Path, req_cuda: Path, dest: Path) -> list[str]:
    dest.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-m", "pip", "download",
        "--dest", str(dest),
        "--platform", "win_amd64",
        "--python-version", "312",
        "--implementation", "cp",
        "--only-binary=:all:",
        "--requirement", str(req_cpu),
        "--requirement", str(req_cuda),
    ]
    done = subprocess.run(cmd, check=False, text=True)
    if done.returncode != 0:
        raise RuntimeError("pip download failed. A dependency has no win_amd64 wheel.")
    names = sorted(path.name for path in dest.iterdir() if path.is_file())
    if not names:
        raise RuntimeError("pip download produced no files")
    for name in names:
        reject_foreign_distribution(name)
    return names


def pip_install(req_cpu: Path, req_cuda: Path, wheelhouse: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-m", "pip", "install",
        "--no-index",
        "--find-links", str(wheelhouse),
        "--target", str(target),
        "--platform", "win_amd64",
        "--python-version", "312",
        "--implementation", "cp",
        "--only-binary=:all:",
        "--no-compile",
        "--upgrade",
        "--requirement", str(req_cpu),
        "--requirement", str(req_cuda),
    ]
    done = subprocess.run(cmd, check=False, text=True)
    if done.returncode != 0:
        raise RuntimeError("pip install --target failed")
    for direct in target.rglob("direct_url.json"):
        direct.unlink()


def copy_tree(src: Path, dst: Path, *, skip_tests: bool = True) -> None:
    skip = SKIP_DIRS if skip_tests else SKIP_DIRS - {"tests"}
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = sorted(name for name in dirnames if name not in skip)
        target = dst / Path(dirpath).relative_to(src)
        target.mkdir(parents=True, exist_ok=True)
        for name in sorted(filenames):
            if name.endswith((".pyc", ".pyo")):
                continue
            shutil.copy2(Path(dirpath) / name, target / name)


def write_zip(stage_root: Path, zip_path: Path, date_time: tuple[int, int, int, int, int, int]) -> None:
    if zip_path.exists():
        zip_path.unlink()
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(stage_root):
        dirnames[:] = sorted(dirnames)
        for name in sorted(filenames):
            files.append(Path(dirpath) / name)
    files.sort()
    with zipfile.ZipFile(zip_path, "w") as archive:
        for path in files:
            arc = path.relative_to(stage_root.parent).as_posix()
            info = zipfile.ZipInfo(arc, date_time=date_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0
            archive.writestr(info, path.read_bytes(), compresslevel=6)


def build(out_dir: Path, *, repo: Path | None = None, cache: Path | None = None) -> Path:
    repo = repo or repo_root()
    cache = cache or Path.home() / ".cache" / "starparty-win"
    cache.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    from host.platform.cloudflared import (
        CLOUDFLARED_WINDOWS_AMD64_BYTES,
        CLOUDFLARED_WINDOWS_AMD64_SHA256,
        CLOUDFLARED_WINDOWS_AMD64_URL,
    )

    embed = cache / PYTHON_EMBED_NAME
    download(PYTHON_EMBED_URL, embed, PYTHON_EMBED_SHA256, PYTHON_EMBED_NAME)
    cloud = cache / "cloudflared-windows-amd64.exe"
    download(
        CLOUDFLARED_WINDOWS_AMD64_URL, cloud,
        CLOUDFLARED_WINDOWS_AMD64_SHA256, "cloudflared-windows-amd64.exe",
    )
    if cloud.stat().st_size != CLOUDFLARED_WINDOWS_AMD64_BYTES:
        raise RuntimeError(
            f"cloudflared is {cloud.stat().st_size} bytes, pin is {CLOUDFLARED_WINDOWS_AMD64_BYTES}"
        )

    req_text = (repo / "packaging" / "windows" / "requirements-host-win.txt").read_text(encoding="utf-8")
    cpu_text, cuda_text = split_requirements(req_text)
    req_cpu = cache / "requirements-cpu.txt"
    req_cuda = cache / "requirements-cuda.txt"
    req_cpu.write_text(cpu_text, encoding="utf-8")
    req_cuda.write_text(cuda_text, encoding="utf-8")
    wheelhouse = cache / "wheels"
    stamp_path = cache / "wheels.sha256"
    stamp = hashlib.sha256((cpu_text + "\n" + cuda_text).encode("utf-8")).hexdigest()
    if not (
        wheelhouse.is_dir()
        and stamp_path.is_file()
        and stamp_path.read_text(encoding="utf-8") == stamp
        and any(wheelhouse.glob("*.whl"))
    ):
        if wheelhouse.exists():
            shutil.rmtree(wheelhouse)
        pip_download(req_cpu, req_cuda, wheelhouse)
        stamp_path.write_text(stamp, encoding="utf-8")
    wheels = sorted(path.name for path in wheelhouse.iterdir() if path.suffix == ".whl")
    for name in wheels:
        reject_foreign_distribution(name)
    if len(wheels) != len(list(wheelhouse.iterdir())):
        extra = [path.name for path in wheelhouse.iterdir() if path.suffix != ".whl"]
        raise RuntimeError(f"wheelhouse has non-wheels: {extra}")

    full, short, date_time = git_identity(repo)
    folder = f"StarPartyHost-{short}"
    stage_parent = Path(tempfile.mkdtemp(prefix="starparty-win-stage-"))
    try:
        pkg = stage_parent / folder
        pkg.mkdir()
        python_dir = pkg / "python"
        python_dir.mkdir()
        with zipfile.ZipFile(embed) as archive:
            archive.extractall(python_dir)
        (python_dir / "python312._pth").write_bytes(pth_bytes())
        site = python_dir / "Lib" / "site-packages"
        pip_install(req_cpu, req_cuda, wheelhouse, site)
        scripts = python_dir / "Scripts"
        if scripts.exists():
            shutil.rmtree(scripts)
        win = repo / "packaging" / "windows"
        shutil.copyfile(win / "fcntl_compat.py", site / "fcntl.py")
        shim_root = win / "import_shims"
        for dirpath, dirnames, filenames in os.walk(shim_root):
            dirnames[:] = sorted(dirnames)
            rel = Path(dirpath).relative_to(shim_root)
            target = site / rel
            target.mkdir(parents=True, exist_ok=True)
            for name in sorted(filenames):
                if name.endswith(".pyc"):
                    continue
                shutil.copyfile(Path(dirpath) / name, target / name)
        for name in ROOT_FILES:
            data = (win / name).read_bytes()
            if name in TEXT_CRLF:
                data = to_crlf(data)
            (pkg / name).write_bytes(data)
        (pkg / "python-for-nvidia-setting.txt").write_bytes(b"python\\python.exe\r\n")
        version = (
            f"Star Party Host\ncommit {short}\nbuilt {datetime(*date_time, tzinfo=timezone.utc).strftime('%Y-%m-%dT%H:%MZ')}\n"
            f"python {PYTHON_VERSION} embeddable amd64\n"
            "target Windows x64, ASUS TUF Gaming A15\n"
        )
        (pkg / "VERSION.txt").write_bytes(to_crlf(version.encode("utf-8")))
        copy_tree(repo / "backend" / "app", pkg / "app" / "backend" / "app")
        copy_tree(repo / "host", pkg / "app" / "host")
        tests = pkg / "app" / "host" / "tests"
        tests.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(
            repo / "host" / "tests" / "test_busy_port.py",
            tests / "test_busy_port.py",
        )
        for rel in EXTRA_APP_FILES:
            dest = pkg / "app" / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(repo / rel, dest)
        bench = repo / "backend" / "tools" / "cuda_bench" / "benchmark.py"
        dest = pkg / "app" / "backend" / "tools" / "cuda_bench"
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(bench, dest / "benchmark.py")
        bin_dir = pkg / "bin"
        bin_dir.mkdir()
        shutil.copyfile(cloud, bin_dir / "cloudflared.exe")
        for path in pkg.rglob("*"):
            if path.is_file():
                path.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)
        audit_tree(pkg)
        for rel in BAT_PATHS:
            if not (pkg / rel).is_file():
                raise RuntimeError(f"bat path missing from the layout: {rel}")
        zip_path = out_dir / f"{folder}-win64.zip"
        write_zip(pkg, zip_path, date_time)
    finally:
        shutil.rmtree(stage_parent, ignore_errors=True)

    size = zip_path.stat().st_size
    if size < MIN_ZIP_BYTES or size > MAX_ZIP_BYTES:
        raise RuntimeError(
            f"zip is {size} bytes, budget is {MIN_ZIP_BYTES}..{MAX_ZIP_BYTES}"
        )
    digest = sha256_file(zip_path)
    (out_dir / f"{zip_path.name}.sha256").write_text(f"{digest}  {zip_path.name}\n", encoding="utf-8")
    info = {
        "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "cloudflared_sha256": CLOUDFLARED_WINDOWS_AMD64_SHA256,
        "git_sha": full,
        "python_embed_sha256": PYTHON_EMBED_SHA256,
        "python_version": PYTHON_VERSION,
        "source_date": datetime(*date_time, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "version": short,
        "wheels": wheels,
        "zip_bytes": size,
        "zip_sha256": digest,
    }
    (out_dir / "build_info.json").write_text(
        json.dumps(info, indent=2, sort_keys=True) + "\n", encoding="utf-8",
    )
    print(zip_path)
    print(f"bytes {size}")
    print(f"sha256 {digest}")
    return zip_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Star Party Host Windows zip on Linux")
    parser.add_argument("--out", type=Path, default=None, help="directory for the zip (default: dist-win)")
    parser.add_argument("--cache", type=Path, default=None, help="download cache (default: ~/.cache/starparty-win)")
    args = parser.parse_args(argv)
    out = args.out or (repo_root() / "dist-win")
    build(out, cache=args.cache)
    return 0


if __name__ == "__main__":
    sys.exit(main())
