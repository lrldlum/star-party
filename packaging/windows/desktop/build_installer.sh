#!/bin/bash
# Build StarPartySetup.exe on Linux. The Python/CUDA runtime is not inside it.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
cd "$HERE"

if [ ! -f starparty.ico ]; then
  echo "starparty.ico is missing" >&2
  exit 1
fi

# Stage the host overlay from this checkout. Do not commit packaging/windows/desktop/overlay.
OVERLAY="$HERE/overlay"
rm -rf "$OVERLAY"
rm -rf "$OVERLAY/app/docs"  # never carry stale docs (design mockups) from an earlier staging
node overlay.js "$ROOT" "$OVERLAY"
git -C "$ROOT" rev-parse HEAD > "$OVERLAY/VERSION.txt"
# sspilib, and tzdata (the embeddable Python has no time zone database; the Sky Checker needs it). smbprotocol, cryptography and pyspnego stay at the versions
# already in the TUF package. --no-deps keeps this from upgrading them.
python3 -m pip install --target "$OVERLAY/python/Lib/site-packages" \
  --platform win_amd64 --python-version 312 --implementation cp --only-binary=:all: \
  --no-deps --no-compile 'sspilib==0.6.0' 'tzdata==2025.2'
rm -rf "$OVERLAY/python/Lib/site-packages/bin" "$OVERLAY/python/Lib/site-packages"/__pycache__

if [ ! -d node_modules/electron ]; then
  npm install --no-audit --no-fund
fi
rm -rf win-unpacked-stage win-unpacked
# No --icon / win32metadata: those need Wine. The window and the shortcuts use starparty.ico directly.
npx electron-packager . StarParty \
  --platform=win32 \
  --arch=x64 \
  --out=win-unpacked-stage \
  --overwrite \
  --asar=false \
  --executable-name=StarParty \
  --ignore=node_modules \
  --ignore=win-unpacked \
  --ignore=StarPartySetup \
  --ignore='\.exe$' \
  --ignore=shot_ \
  --ignore=shot\\.js \
  --ignore=installer\\.nsi \
  --ignore=build_installer \
  --ignore=build_client \
  --ignore=/main\\.js$ \
  --ignore=client-preload\\.js \
  --ignore=\\.test\\.js$ \
  --ignore=shot_fixture \
  --ignore=installer-client\\.nsi \
  --ignore=\\.gitignore$ \
  --ignore=SHA256SUMS \
  --ignore=runtime\\.test\\.js
mv win-unpacked-stage/StarParty-win32-x64 win-unpacked
cp -f starparty.ico starparty.png win-unpacked/
# Embed starparty.ico in StarParty.exe itself (Explorer, taskbar pin, Start menu). Pure-Python PE edit; no Wine.
ICON_PY="$(command -v python3)"
if ! "$ICON_PY" -c "import lief" 2>/dev/null; then
  [ -x /workspace/pe-tools/.venv/bin/python ] && ICON_PY=/workspace/pe-tools/.venv/bin/python
fi
"$ICON_PY" "$HERE/set_exe_icon.py" win-unpacked/StarParty.exe starparty.ico win-unpacked/StarParty.exe.icon
mv -f win-unpacked/StarParty.exe.icon win-unpacked/StarParty.exe
python3 - << PY
import hashlib
from pathlib import Path
here = Path(r"$HERE")
app = here / "win-unpacked" / "StarParty.exe"
digest = hashlib.sha256(app.read_bytes()).hexdigest()
target = here / "win-unpacked" / "resources" / "app" / "SHA256SUMS.txt"
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text(f"{digest}  StarParty.exe\n", encoding="utf-8")
print(f"INAPP SHA256 StarParty.exe {digest}")
PY
rmdir win-unpacked-stage 2>/dev/null || rm -rf win-unpacked-stage
makensis installer.nsi
python3 - << PY
import hashlib, pathlib
here = pathlib.Path(r"$HERE")
setup = here / "StarPartySetup.exe"
app = here / "win-unpacked" / "StarParty.exe"
lines = []
for path in (setup, app):
    if not path.is_file():
        continue
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    lines.append(f"{digest}  {path.name}")
    print(f"BYTES {path.name} {path.stat().st_size}")
    print(f"SHA256 {path.name} {digest}")
(here / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
PY
