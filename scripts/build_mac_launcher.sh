#!/usr/bin/env bash
# Build StarParty-Mac.zip: mac-launcher/ (server.mjs, Start Star Party.command, launcher.html, README.txt) + the web
# export (backend/app/static/webapp, from scripts/build_webapp.sh) as StarParty-Mac/dist inside the zip.
# Python zipfile (no zip CLI needed); keeps 0755 on the .command and server.mjs. Staged in a temp dir, swapped in.
# Usage: scripts/build_mac_launcher.sh [OUT_DIR]   (default /workspace/astro/mac-launcher)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT_DIR="${1:-/workspace/astro/mac-launcher}"
WEBAPP="$ROOT/backend/app/static/webapp"
test -f "$WEBAPP/index.html" || { echo "no web export: run scripts/build_webapp.sh first" >&2; exit 1; }
mkdir -p "$OUT_DIR"
python3 - "$ROOT/mac-launcher" "$WEBAPP" "$OUT_DIR" <<'PY'
import hashlib, os, shutil, stat, sys, tempfile, zipfile
src, webapp, out_dir = sys.argv[1:4]
FILES = {"server.mjs": 0o755, "Start Star Party.command": 0o755, "launcher.html": 0o644, "README.txt": 0o644}
tmp = tempfile.mkdtemp(prefix="starparty-mac-")
try:
    stage = os.path.join(tmp, "StarParty-Mac")
    os.makedirs(stage)
    for name, mode in FILES.items():
        shutil.copyfile(os.path.join(src, name), os.path.join(stage, name))
        os.chmod(os.path.join(stage, name), mode)
    shutil.copytree(webapp, os.path.join(stage, "dist"))
    zpath = os.path.join(tmp, "StarParty-Mac.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
        for dp, dn, fn in os.walk(stage):
            dn.sort()
            rel_dir = os.path.relpath(dp, tmp)
            zi = zipfile.ZipInfo(rel_dir + "/", date_time=(2026, 11, 24, 0, 0, 0))
            zi.external_attr = (stat.S_IFDIR | 0o755) << 16 | 0x10
            zf.writestr(zi, b"")
            for name in sorted(fn):
                full = os.path.join(dp, name)
                arc = os.path.relpath(full, tmp)
                mode = FILES.get(name, 0o644) if dp == stage else 0o644
                zi = zipfile.ZipInfo(arc, date_time=(2026, 11, 24, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.create_system = 3  # unix: honour the mode bits
                zi.external_attr = (stat.S_IFREG | mode) << 16
                with open(full, "rb") as fh:
                    zf.writestr(zi, fh.read())
    with zipfile.ZipFile(zpath) as zf:
        assert zf.testzip() is None
        for name in ("StarParty-Mac/server.mjs", "StarParty-Mac/Start Star Party.command"):
            assert (zf.getinfo(name).external_attr >> 16) & 0o777 == 0o755, name
        assert "StarParty-Mac/dist/index.html" in zf.namelist()
        count = len(zf.namelist())
    # refresh the unzipped copy next to the zip (same layout), then the zip itself
    unz = os.path.join(out_dir, "StarParty-Mac")
    if os.path.isdir(unz):
        shutil.rmtree(unz)
    shutil.copytree(stage, unz)
    dest = os.path.join(out_dir, "StarParty-Mac.zip")
    shutil.copyfile(zpath, dest + ".new")
    os.replace(dest + ".new", dest)
    digest = hashlib.sha256(open(dest, "rb").read()).hexdigest()
    print(f"{dest}: {os.path.getsize(dest)} bytes, {count} entries, sha256 {digest}")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
PY
