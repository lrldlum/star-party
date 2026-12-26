"""Download the pinned macOS CPython standalone build and the matching cloudflared."""

from __future__ import annotations

import argparse
import hashlib
import sys
import tarfile
import urllib.request
from pathlib import Path

PYTHON_RELEASE = "20261215"
PYTHON_VERSION = "3.12.16"
PYTHON = {
    "arm64": {
        "url": (
            "https://github.com/astral-sh/python-build-standalone/releases/download/"
            f"{PYTHON_RELEASE}/cpython-{PYTHON_VERSION}%2B{PYTHON_RELEASE}-aarch64-apple-darwin-install_only_stripped.tar.gz"
        ),
        "sha256": "608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255",
    },
    "x64": {
        "url": (
            "https://github.com/astral-sh/python-build-standalone/releases/download/"
            f"{PYTHON_RELEASE}/cpython-{PYTHON_VERSION}%2B{PYTHON_RELEASE}-x86_64-apple-darwin-install_only_stripped.tar.gz"
        ),
        "sha256": "c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995",
    },
}

# Official 2026.11.2 release: the pin is the Mach-O inside the tarball, matching the existing Mac host.
CLOUDFLARED = {
    "arm64": {
        "url": "https://github.com/cloudflare/cloudflared/releases/download/2026.11.2/cloudflared-darwin-arm64.tgz",
        "sha256": "8654fbdc9057f3e13e95f7892f417f8643113bee1b91ee2388fd0acb05210d55",
    },
    "x64": {
        "url": "https://github.com/cloudflare/cloudflared/releases/download/2026.11.2/cloudflared-darwin-amd64.tgz",
        "sha256": "870dc2094f98befdd993c455234562be4eee51f8fca6e2e356df4579fa7e6766",
    },
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(url, dest)


def extract_python(archive: Path, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(dest)
    python = dest / "python"
    if not (python / "bin" / "python3").exists():
        raise SystemExit("standalone Python did not contain python/bin/python3")
    return python


def extract_cloudflared(archive: Path, dest: Path, expect_sha: str) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar:
        member = tar.getmember("cloudflared")
        tar.extract(member, dest.parent)
    binary = dest.parent / "cloudflared"
    got = sha256_file(binary)
    if got != expect_sha:
        binary.unlink(missing_ok=True)
        raise SystemExit(f"cloudflared sha256 mismatch: {got}")
    binary.chmod(0o755)
    if binary != dest:
        binary.replace(dest)
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arch", choices=("arm64", "x64"), required=True)
    parser.add_argument("--dest", type=Path, required=True)
    args = parser.parse_args(argv)
    spec = PYTHON[args.arch]
    archive = args.dest / "python.tgz"
    download(spec["url"], archive)
    got = sha256_file(archive)
    if got != spec["sha256"]:
        archive.unlink(missing_ok=True)
        raise SystemExit(f"Python sha256 mismatch: {got}")
    extract_python(archive, args.dest)
    archive.unlink(missing_ok=True)
    cf_spec = CLOUDFLARED[args.arch]
    cf_archive = args.dest / "cloudflared.tgz"
    download(cf_spec["url"], cf_archive)
    extract_cloudflared(cf_archive, args.dest / "bin" / "cloudflared", cf_spec["sha256"])
    cf_archive.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
