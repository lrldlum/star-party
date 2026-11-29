# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Star Party Host.app (macOS 14 arm64, CPU).

Hardened-runtime signing happens later, in sign_and_notarize.sh, and only
when the Apple secrets are present. This spec does not sign with a Developer ID.
"""

import os
import sys
from pathlib import Path

SPECPATH_DIR = Path(SPECPATH).resolve()
ROOT = SPECPATH_DIR.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SPECPATH_DIR))

from info_plist import info_plist  # noqa: E402

cloudflared = os.environ.get("STARPARTY_CLOUDFLARED", "")
if not cloudflared or not os.path.isfile(cloudflared):
    raise SystemExit("STARPARTY_CLOUDFLARED must point at the verified darwin-arm64 cloudflared binary")

datas = [
    (str(ROOT / "backend" / "app"), "backend/app"),
    (str(ROOT / "host"), "host"),
    (str(SPECPATH_DIR / "ci_smoke_server.py"), "."),
    (cloudflared, "bin"),
]

hiddenimports = [
    "numpy",
    "astropy",
    "astropy.io.fits",
    "scipy",
    "scipy.ndimage",
    "sep",
    "PIL",
    "PIL.Image",
    "tifffile",
    "fastapi",
    "uvicorn",
    "sqlalchemy",
    "bcrypt",
    "jwt",
    "httpx",
    "jinja2",
    "multipart",
    "zeroconf",
    "smbprotocol",
    "smbclient",
    "psutil",
    "ifaddr",
    "reproject",
    "shapely",
    "host.platform.macos",
]

a = Analysis(
    [str(SPECPATH_DIR / "entry.py")],
    pathex=[str(ROOT), str(ROOT / "backend")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "matplotlib", "PyQt5", "PySide6", "IPython"],
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="StarPartyHost",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch="arm64",
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="StarPartyHost",
)

app = BUNDLE(
    coll,
    name="Star Party Host.app",
    icon=None,
    bundle_identifier="com.polaroy.starparty.host",
    info_plist=info_plist(os.environ.get("STARPARTY_VERSION", "0.1.0"), os.environ.get("STARPARTY_BUILD", "1")),
)
