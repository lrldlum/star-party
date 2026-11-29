"""Download the pinned darwin-arm64 cloudflared and check its sha256.

Used by the Mac build and by setup.command. A bad hash deletes the download.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path


class HashMismatch(RuntimeError):
    """The download's sha256 did not match the pin. The file was deleted."""


def _ensure_import_path() -> None:
    """Find the repo root or the zip's app/ folder.

    The script lives in packaging/mac, so the repo root is the directory's
    parent once, not twice. The portable zip copies this file to the zip root
    and the sources to app/.
    """
    here = Path(__file__).resolve().parent
    candidates = [here / "app", here, *here.parents]
    for candidate in candidates:
        if (candidate / "host" / "platform" / "macos.py").is_file():
            entry = str(candidate)
            if entry not in sys.path:
                sys.path.insert(0, entry)
            return
    raise ModuleNotFoundError("host.platform.macos is not next to this script or under app/")


def extract_member(archive: Path, member: str, dest: Path) -> None:
    """Extract exactly one archive member. Refuse extra names and path pieces."""
    if member != "cloudflared" or "/" in member or member.startswith("."):
        raise RuntimeError("refusing archive member")
    with tarfile.open(archive, "r:gz") as bundle:
        names = bundle.getnames()
        if names != [member]:
            raise RuntimeError("archive does not contain only the cloudflared binary")
        info = bundle.getmember(member)
        if not info.isfile():
            raise RuntimeError("cloudflared member is not a file")
        extracted = bundle.extractfile(member)
        if extracted is None:
            raise RuntimeError("cloudflared member is missing")
        dest.parent.mkdir(parents=True, exist_ok=True)
        partial = dest.with_name(dest.name + ".partial")
        try:
            with partial.open("wb") as out:
                shutil.copyfileobj(extracted, out)
            os.chmod(partial, 0o755)
            os.replace(partial, dest)
        finally:
            if partial.exists():
                partial.unlink()


def download(spec: object, dest_archive: Path) -> None:
    dest_archive.parent.mkdir(parents=True, exist_ok=True)
    partial = dest_archive.with_suffix(dest_archive.suffix + ".partial")
    try:
        with urllib.request.urlopen(spec.url, timeout=120) as response, partial.open("wb") as out:
            shutil.copyfileobj(response, out)
        os.replace(partial, dest_archive)
    finally:
        if partial.exists():
            partial.unlink()


def verify_sha256(path: Path, expected: str) -> None:
    """The pin is the extracted Mach-O, not the tarball. A mismatch deletes the file."""
    from host.platform.macos import sha256_file

    if sha256_file(path) != expected.lower():
        path.unlink(missing_ok=True)
        raise HashMismatch("cloudflared sha256 does not match the pin; download deleted")


def fetch_to(dest: Path) -> None:
    _ensure_import_path()
    from host.platform.macos import MacOSPlatform

    spec = MacOSPlatform().cloudflared_download()
    archive = dest.parent / spec.filename
    try:
        download(spec, archive)
        extract_member(archive, spec.member or "cloudflared", dest)
        verify_sha256(dest, spec.sha256)
    finally:
        archive.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    _ensure_import_path()
    parser = argparse.ArgumentParser(description="Download the pinned cloudflared darwin-arm64 binary")
    parser.add_argument("--dest", required=True, help="Where to write the cloudflared binary")
    args = parser.parse_args(argv)
    fetch_to(Path(args.dest))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
