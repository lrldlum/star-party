"""Info.plist for Star Party Host.app.

Privacy keys are only the Local Network prompt and the SMB Bonjour service.
No other usage-description keys. This app is not sandboxed and is not an
App Store build.
"""

from __future__ import annotations

import plistlib
import sys
from pathlib import Path

_ROOTS = [Path(__file__).resolve().parents[2]]
for _root in _ROOTS:
    if (_root / "host" / "platform" / "macos.py").is_file() and str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

from host.platform.macos import LOCAL_NETWORK_HINT  # noqa: E402

ALLOWED_NS_KEYS = frozenset(
    {
        "NSLocalNetworkUsageDescription",
        "NSBonjourServices",
        "NSHighResolutionCapable",
        "NSHumanReadableCopyright",
    }
)

BUNDLE_ID = "com.polaroy.starparty.host"
EXECUTABLE = "StarPartyHost"


def info_plist(version: str, build: str) -> dict[str, object]:
    return {
        "CFBundleName": "Star Party Host",
        "CFBundleDisplayName": "Star Party Host",
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleVersion": build,
        "CFBundleShortVersionString": version,
        "CFBundlePackageType": "APPL",
        "CFBundleExecutable": EXECUTABLE,
        "CFBundleIconFile": "starparty_app.icns",
        "CFBundleInfoDictionaryVersion": "6.0",
        "LSMinimumSystemVersion": "14.0",
        "LSUIElement": True,
        "NSHighResolutionCapable": True,
        "NSLocalNetworkUsageDescription": LOCAL_NETWORK_HINT,
        "NSBonjourServices": ["_smb._tcp"],
        "NSHumanReadableCopyright": "Copyright © 2026 Polaroy Technologies LLC. All rights reserved.",
    }


def unexpected_privacy_keys(plist: dict[str, object]) -> list[str]:
    return sorted(key for key in plist if key.startswith("NS") and key not in ALLOWED_NS_KEYS)


def assert_plist(plist: dict[str, object]) -> None:
    extra = unexpected_privacy_keys(plist)
    if extra:
        raise SystemExit(f"unexpected privacy keys: {extra}")
    if plist.get("LSMinimumSystemVersion") != "14.0":
        raise SystemExit("LSMinimumSystemVersion must be 14.0")
    if plist.get("LSUIElement") is not True:
        raise SystemExit("LSUIElement must be true")
    services = plist.get("NSBonjourServices")
    if services != ["_smb._tcp"]:
        raise SystemExit("NSBonjourServices must be [_smb._tcp]")
    if plist.get("NSHumanReadableCopyright") != "Copyright © 2026 Polaroy Technologies LLC. All rights reserved.":
        raise SystemExit("NSHumanReadableCopyright must name Polaroy Technologies LLC")
    if plist.get("CFBundleIdentifier") != BUNDLE_ID:
        raise SystemExit("bundle id must be com.polaroy.starparty.host")


def write_info_plist(path: Path, version: str, build: str) -> dict[str, object]:
    payload = info_plist(version, build)
    assert_plist(payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        plistlib.dump(payload, handle, fmt=plistlib.FMT_XML)
    return payload


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        raise SystemExit("usage: info_plist.py INFO_PLIST_PATH VERSION BUILD")
    write_info_plist(Path(argv[0]), argv[1], argv[2])
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
