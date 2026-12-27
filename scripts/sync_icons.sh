#!/bin/bash
# Copy an upgraded frames-and-star icon pack into assets/icons/.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${STARPARTY_ICON_PACK:-${1:-}}"
DEST="$ROOT/assets/icons"

if [ -z "$SRC" ]; then
  echo "usage: STARPARTY_ICON_PACK=/path/to/icons bash scripts/sync_icons.sh" >&2
  echo "   or: bash scripts/sync_icons.sh /path/to/icons" >&2
  exit 2
fi
if [ ! -d "$SRC" ]; then
  echo "icon pack not found: $SRC" >&2
  exit 1
fi

mkdir -p "$DEST"
copied=0
for name in \
  starparty_installer.ico starparty_installer.icns starparty_installer_icon.png \
  starparty_app.ico starparty_app.icns starparty_app_icon.png \
  starparty.ico starparty.icns starparty.png starparty-512.png
do
  if [ -f "$SRC/$name" ]; then
    cp -f "$SRC/$name" "$DEST/$name"
    echo "copied $name"
    copied=$((copied + 1))
  fi
done

if [ "$copied" -eq 0 ]; then
  echo "no Star Party icon files found in $SRC" >&2
  exit 1
fi

python3 - << PY
from pathlib import Path
from PIL import Image
import shutil

dest = Path(r"$DEST")
root = Path(r"$ROOT")

def first(*names):
    for name in names:
        path = dest / name
        if path.is_file():
            return path
    return None

app_ico = first("starparty_app.ico", "starparty.ico")
app_icns = first("starparty_app.icns", "starparty.icns")
app_png = first("starparty_app_icon.png", "starparty-512.png", "starparty.png")
inst_png = first("starparty_installer_icon.png", "starparty_installer.png")

if app_ico:
    shutil.copy2(app_ico, dest / "starparty.ico")
    shutil.copy2(app_ico, dest / "starparty_app.ico")
    shutil.copy2(app_ico, root / "packaging/windows/desktop/starparty.ico")
if app_icns:
    shutil.copy2(app_icns, dest / "starparty.icns")
    shutil.copy2(app_icns, dest / "starparty_app.icns")
if app_png:
    image = Image.open(app_png).convert("RGBA")
    image.resize((256, 256), Image.Resampling.LANCZOS).save(dest / "starparty.png")
    image.resize((512, 512), Image.Resampling.LANCZOS).save(dest / "starparty-512.png")
    image.resize((256, 256), Image.Resampling.LANCZOS).save(root / "packaging/windows/desktop/starparty.png")
    image.resize((256, 256), Image.Resampling.LANCZOS).save(root / "packaging/mac/desktop/starparty.png")
    image.resize((48, 48), Image.Resampling.LANCZOS).save(root / "mobile/assets/favicon.png")
    image.resize((1024, 1024), Image.Resampling.LANCZOS).convert("RGB").save(root / "mobile/assets/icon.png")
    image.resize((1024, 1024), Image.Resampling.LANCZOS).convert("RGB").save(root / "backend/app/static/starboard/app-icon.png")
    if not (dest / "starparty_app_icon.png").is_file() and app_png.name != "starparty_app_icon.png":
        image.save(dest / "starparty_app_icon.png")
if inst_png:
    Image.open(inst_png).convert("RGBA").resize((256, 256), Image.Resampling.LANCZOS).save(dest / "starparty_installer.png")
if not (dest / "starparty.icns").is_file():
    src_png = dest / "starparty-512.png"
    if src_png.is_file():
        import subprocess, sys
        subprocess.check_call([sys.executable, str(root / "packaging/mac/desktop/make_icns.py"), str(src_png), str(dest / "starparty.icns")])
print("canonical aliases refreshed")
PY
echo "icons ready in $DEST"
