"""Info.plist for the Star Party macOS desktop app."""

from __future__ import annotations

import plistlib
from pathlib import Path

BUNDLE_ID = "com.polaroytech.starparty.desktop"
EXECUTABLE = "Star Party"
MIN_SYSTEM = "14.0"

LOCAL_NETWORK = (
    "Star Party finds your ASIAIR on the local network over SMB and Bonjour. "
    "It reads frames and never changes or deletes anything on the ASIAIR."
)
REMOVABLE = (
    "Star Party reads light frames from ASIAIR USB drives and other removable volumes. "
    "Access is read-only."
)
DOCUMENTS = "Star Party can read FITS folders you choose, including calibration frames."


def info_plist(version: str, build: str) -> dict[str, object]:
    return {
        "CFBundleName": "Star Party",
        "CFBundleDisplayName": "Star Party",
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleVersion": build,
        "CFBundleShortVersionString": version,
        "CFBundlePackageType": "APPL",
        "CFBundleExecutable": EXECUTABLE,
        "CFBundleIconFile": "starparty_app.icns",
        "CFBundleInfoDictionaryVersion": "6.0",
        "LSMinimumSystemVersion": MIN_SYSTEM,
        "LSUIElement": False,
        "NSHighResolutionCapable": True,
        "NSLocalNetworkUsageDescription": LOCAL_NETWORK,
        "NSBonjourServices": ["_smb._tcp"],
        "NSRemovableVolumesUsageDescription": REMOVABLE,
        "NSDocumentsFolderUsageDescription": DOCUMENTS,
        "NSDesktopFolderUsageDescription": DOCUMENTS,
        "NSDownloadsFolderUsageDescription": DOCUMENTS,
        "LSApplicationCategoryType": "public.app-category.photography",
        "NSSupportsAutomaticTermination": False,
        "NSQuitAlwaysKeepsWindows": False,
        "NSHumanReadableCopyright": "Copyright © 2026 Polaroy Technologies LLC. All rights reserved.",
    }


def assert_plist(plist: dict[str, object]) -> None:
    if plist.get("CFBundleIdentifier") != BUNDLE_ID:
        raise SystemExit("bundle id must be com.polaroytech.starparty.desktop")
    if plist.get("NSHumanReadableCopyright") != "Copyright © 2026 Polaroy Technologies LLC. All rights reserved.":
        raise SystemExit("NSHumanReadableCopyright must name Polaroy Technologies LLC")
    if plist.get("LSMinimumSystemVersion") != MIN_SYSTEM:
        raise SystemExit("LSMinimumSystemVersion must be 14.0")
    if plist.get("LSUIElement") is not False:
        raise SystemExit("the desktop app must show a Dock icon")
    if plist.get("NSBonjourServices") != ["_smb._tcp"]:
        raise SystemExit("NSBonjourServices must be [_smb._tcp]")
    for key in (
        "NSLocalNetworkUsageDescription",
        "NSRemovableVolumesUsageDescription",
        "NSDocumentsFolderUsageDescription",
    ):
        if not str(plist.get(key) or "").strip():
            raise SystemExit(f"{key} is required")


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
