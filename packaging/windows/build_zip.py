"""Build the portable Windows zip. Runs on Linux and on windows-latest.

    python packaging/windows/build_zip.py --out <dir>

The zip is code only: no venv, no wheels, no cloudflared. setup.bat fills bin\\.
Scripts and the text files are CRLF. Prints the zip path and its size in bytes.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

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
SKIP_DIRS = {"__pycache__", ".pytest_cache", "tests"}
TEXT_CRLF = {
    "setup.bat", "setup.ps1", "start_host.bat", "start_uploader.bat",
    "run_tests_windows.bat",
    "README.txt", "VERSION.txt", "requirements-host-win.txt",
}


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def git_short_sha(repo: Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
            text=True, stderr=subprocess.DEVNULL,
        )
        return out.strip() or "unknown"
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def git_built_stamp(repo: Path) -> str:
    """Commit time in UTC, so the same commit always produces the same VERSION.txt."""
    try:
        env = os.environ.copy()
        env["TZ"] = "UTC"
        out = subprocess.check_output(
            ["git", "-C", str(repo), "show", "-s", "--format=%cd", "--date=format:%Y-%m-%dT%H:%MZ", "HEAD"],
            text=True, stderr=subprocess.DEVNULL, env=env,
        ).strip()
        if out:
            return out
    except (OSError, subprocess.CalledProcessError):
        pass
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def to_crlf(data: bytes) -> bytes:
    text = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return text.replace(b"\n", b"\r\n")


def copy_tree(src: Path, dst: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        rel = Path(dirpath).relative_to(src)
        target = dst / rel
        target.mkdir(parents=True, exist_ok=True)
        for name in sorted(filenames):
            if name.endswith((".pyc", ".pyo")):
                continue
            shutil.copy2(Path(dirpath) / name, target / name)


def build(out_dir: Path, repo: Path | None = None) -> Path:
    repo = repo or repo_root()
    out_dir.mkdir(parents=True, exist_ok=True)
    sha = git_short_sha(repo)
    folder = f"StarPartyHost-{sha}"
    stage = Path(tempfile.mkdtemp(prefix="starparty-win-zip-"))
    try:
        pkg = stage / folder
        pkg.mkdir()
        win = repo / "packaging" / "windows"
        for name in ROOT_FILES:
            data = (win / name).read_bytes()
            if name in TEXT_CRLF:
                data = to_crlf(data)
            (pkg / name).write_bytes(data)
        shims = win / "import_shims"
        if shims.is_dir():
            copy_tree(shims, pkg / "import_shims")
        built = git_built_stamp(repo)
        version = (
            f"Star Party Host\ncommit {sha}\nbuilt {built}\n"
            "target Windows x64, ASUS TUF Gaming A15\n"
        )
        (pkg / "VERSION.txt").write_bytes(to_crlf(version.encode("utf-8")))
        app = pkg / "app"
        copy_tree(repo / "backend" / "app", app / "backend" / "app")
        host = repo / "host"
        if host.is_dir():
            copy_tree(host, app / "host")
        bench = repo / "backend" / "tools" / "cuda_bench" / "benchmark.py"
        if bench.is_file():
            dest = app / "backend" / "tools" / "cuda_bench"
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copy2(bench, dest / "benchmark.py")
        (pkg / "bin").mkdir()
        zip_path = out_dir / f"{folder}.zip"
        if zip_path.exists():
            zip_path.unlink()
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for dirpath, dirnames, filenames in os.walk(pkg):
                dirnames[:] = sorted(dirnames)
                rel_dir = Path(dirpath).relative_to(stage).as_posix()
                if rel_dir.endswith("/bin") or rel_dir.endswith("bin"):
                    info = zipfile.ZipInfo(rel_dir.rstrip("/") + "/")
                    archive.writestr(info, b"")
                for name in sorted(filenames):
                    full = Path(dirpath) / name
                    arc = Path(dirpath).relative_to(stage).as_posix() + "/" + name
                    archive.write(full, arc)
        return zip_path
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Star Party Host Windows zip")
    parser.add_argument("--out", type=Path, required=True, help="directory to write the zip into")
    args = parser.parse_args(argv)
    path = build(args.out)
    size = path.stat().st_size
    print(f"{path}")
    print(f"bytes {size}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
