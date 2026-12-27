#!/usr/bin/env python3
"""Print the Windows launcher icon path. The build embeds starparty_installer.ico via rsrc."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INSTALLER_ICON = ROOT / "assets" / "icons" / "starparty_installer.ico"
FALLBACK_ICON = ROOT / "assets" / "icons" / "starparty.ico"


def main() -> int:
    path = INSTALLER_ICON if INSTALLER_ICON.is_file() else FALLBACK_ICON
    if not path.is_file():
        print(f"missing icon: {INSTALLER_ICON}", file=sys.stderr)
        return 1
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
