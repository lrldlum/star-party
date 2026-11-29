"""build_info.json for the Mac host build.

``mac_signing`` is ``unsigned`` from the build, ``signed`` once the bundle
is sealed, and ``notarized`` only after notarytool succeeds and stapler
validate passes.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

MAC_SIGNING_UNSIGNED = "unsigned"
MAC_SIGNING_SIGNED = "signed"
MAC_SIGNING_NOTARIZED = "notarized"
_ALLOWED = {MAC_SIGNING_UNSIGNED, MAC_SIGNING_SIGNED, MAC_SIGNING_NOTARIZED}


def build_info_document(*, mac_signing: str, version: str, git: str, arch: str) -> dict[str, str]:
    if mac_signing not in _ALLOWED:
        raise ValueError(f"mac_signing must be one of {sorted(_ALLOWED)}")
    return {
        "version": version,
        "git": git,
        "arch": arch,
        "mac_signing": mac_signing,
    }


def write_build_info(
    path: Path,
    *,
    mac_signing: str,
    version: str,
    git: str,
    arch: str = "arm64",
) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    document = build_info_document(mac_signing=mac_signing, version=version, git=git, arch=arch)
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def read_build_info(path: Path) -> dict[str, str]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("mac_signing") not in _ALLOWED:
        raise ValueError("build_info.json is missing mac_signing")
    return data


def set_mac_signing(path: Path, mac_signing: str) -> None:
    """Set mac_signing and keep the other keys. Creates the file if needed."""
    if mac_signing not in _ALLOWED:
        raise ValueError(f"mac_signing must be one of {sorted(_ALLOWED)}")
    path = Path(path)
    document: dict[str, str] = {}
    if path.is_file():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            document = {str(key): str(value) for key, value in loaded.items()}
    document["mac_signing"] = mac_signing
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    if len(argv) >= 6 and argv[0] == "--write":
        flags = dict(zip(argv[2::2], argv[3::2]))
        write_build_info(
            Path(argv[1]),
            mac_signing=flags["--mac-signing"],
            version=flags["--version"],
            git=flags["--git"],
            arch=flags.get("--arch", "arm64"),
        )
        return 0
    if len(argv) == 3 and argv[0] == "--set":
        set_mac_signing(Path(argv[2]), argv[1])
        return 0
    raise SystemExit(
        "usage: build_info.py --write PATH --mac-signing unsigned|signed|notarized "
        "--version VER --git SHA [--arch arm64]\n"
        "       build_info.py --set unsigned|signed|notarized PATH"
    )


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
