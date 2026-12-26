#!/usr/bin/env python3
"""Write a SHA-256 Star Party desktop update manifest from local artifacts.

Example:
  python scripts/write_update_manifest.py --version 1.0.4 \\
    --windows StarPartySetup.exe --windows-url https://app.polaroystarparty.com/releases/StarPartySetup.exe \\
    --mac StarParty-mac-arm64.zip --mac-url https://app.polaroystarparty.com/releases/StarParty-mac-arm64.zip \\
    --out latest.json
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.update_manifest import build_manifest, sha256_file  # noqa: E402


def asset(path: Path, url: str, installer: str) -> dict:
    return {
        "url": url,
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        "installer": installer,
        "silent": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--notes", default="")
    parser.add_argument("--published-at", default="")
    parser.add_argument("--windows", type=Path)
    parser.add_argument("--windows-url")
    parser.add_argument("--mac", type=Path)
    parser.add_argument("--mac-url")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    platforms = {}
    if args.windows:
        if not args.windows_url:
            raise SystemExit("--windows-url is required with --windows")
        platforms["windows-x64"] = asset(args.windows, args.windows_url, "nsis")
    if args.mac:
        if not args.mac_url:
            raise SystemExit("--mac-url is required with --mac")
        row = asset(args.mac, args.mac_url, "zip")
        row["archive"] = "zip"
        row["app_name"] = "Star Party.app"
        platforms["macos-arm64"] = row
    if not platforms:
        raise SystemExit("provide --windows and/or --mac")
    published = args.published_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = build_manifest(
        version=args.version,
        release_notes=args.notes,
        published_at=published,
        platforms=platforms,
    )
    args.out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
