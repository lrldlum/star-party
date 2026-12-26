# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Star Party Host.app (macOS 14 arm64).

STACK_BACKEND defaults to auto. MLX 0.32.5 (and the mlx-metal metallib) is
bundled; a machine with no Metal device uses the CPU. Hardened-runtime signing
happens later, in sign_and_notarize.sh, and only when the Apple secrets exist.
"""

import importlib.util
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

def _mlx_bundle() -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Keep mlx/lib/libmlx.dylib and mlx/lib/mlx.metallib together.

    The extension loads @rpath/libmlx.dylib and @loader_path/lib. The metallib
    is resolved from the dylib's directory, so it is shipped as data beside it.
    """
    spec = importlib.util.find_spec("mlx")
    if spec is None or not spec.submodule_search_locations:
        raise SystemExit("mlx is not installed (pin mlx==0.32.5)")
    datas: list[tuple[str, str]] = []
    binaries: list[tuple[str, str]] = []
    for root_s in spec.submodule_search_locations:
        root = Path(root_s)
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            dest = str(Path("mlx") / path.relative_to(root).parent)
            if path.suffix in {".so", ".dylib"}:
                binaries.append((str(path), dest))
            elif path.suffix == ".metallib":
                datas.append((str(path), dest))
    if not any(name.endswith("mlx.metallib") for name, _dest in datas):
        raise SystemExit("mlx.metallib was not found; mlx-metal==0.32.5 did not install")
    if not any(name.endswith("libmlx.dylib") for name, _dest in binaries):
        raise SystemExit("libmlx.dylib was not found in the mlx package")
    return datas, binaries


mlx_datas, mlx_binaries = _mlx_bundle()

datas = [
    (str(ROOT / "backend" / "app"), "backend/app"),
    (str(ROOT / "host"), "host"),
    (str(SPECPATH_DIR / "ci_smoke_server.py"), "."),
    (str(SPECPATH_DIR / "metal_probe.py"), "."),
    (cloudflared, "bin"),
    *mlx_datas,
]

hiddenimports = [
    "numpy",
    "astropy.io.fits",
    "scipy.ndimage",
    "mlx",
    "mlx.core",
    "mlx.core.metal",
    "mlx._reprlib_fix",
    "mlx.__array_api_info",
    "astropy.tests",
    "astropy.tests.runner",
    "astropy.tests.helper",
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
try:
    from PyInstaller.utils.hooks import collect_submodules

    hiddenimports += [name for name in collect_submodules("mlx") if "test" not in name]
except Exception:
    pass

a = Analysis(
    [str(SPECPATH_DIR / "entry.py")],
    pathex=[str(ROOT), str(ROOT / "backend")],
    binaries=mlx_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[str(SPECPATH_DIR / "hooks")],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "pytest",
        "matplotlib",
        "PyQt5",
        "PyQt6",
        "PySide2",
        "PySide6",
        "IPython",
        "torch",
        "cupy",
        "cupyx",
        "nvidia",
        "astrometry",
        "numpy.tests",
        "scipy.tests",
        "astropy.visualization",
    ],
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
    icon=str(SPECPATH_DIR / "starparty_app.icns"),
    bundle_identifier="com.polaroy.starparty.host",
    info_plist=info_plist(os.environ.get("STARPARTY_VERSION", "0.1.0"), os.environ.get("STARPARTY_BUILD", "1")),
)
