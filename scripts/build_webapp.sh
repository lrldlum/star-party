#!/usr/bin/env bash
# Unified web: export the v5 Expo app for web and install it where FastAPI serves it (backend/app/static/webapp).
# Exports into a temp dir first, then swaps it in, so a failed export never leaves a half-written app behind.
# (No folder named dist/build/out: the export lives in the backend's static tree.)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/backend/app/static/webapp"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/starparty-webapp.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
cd "$ROOT/mobile"
# Same server pointers as the iPhone app (eas.json "preview" env): the baked API URL + the stable config file the app
# re-reads when a tunnel moves. The Mac launcher overrides the default at runtime (window.__STARPARTY_MAC_LAUNCHER__);
# the FastAPI-hosted copy ignores both (same-origin). No EXPO_PUBLIC_SMB_BRIDGE: only the launcher has a bridge.
eval "$(node -e '
  const env = (require("./eas.json").build?.preview?.env) || {};
  for (const k of ["EXPO_PUBLIC_API_URL", "EXPO_PUBLIC_CONFIG_URL"]) {
    const v = String(env[k] || "");
    if (/^https:\/\/[A-Za-z0-9.\/_-]+$/.test(v)) console.log(`export ${k}=${JSON.stringify(v)}`);
  }
')"
unset EXPO_PUBLIC_SMB_BRIDGE
echo "web export: API=${EXPO_PUBLIC_API_URL:-unset} CONFIG=${EXPO_PUBLIC_CONFIG_URL:-unset}"
npx expo export --platform web --output-dir "$TMP/export" --clear
test -f "$TMP/export/index.html"
python3 - "$TMP/export/index.html" << 'PY'
import pathlib, sys
path = pathlib.Path(sys.argv[1])
html = path.read_text(encoding="utf-8")
boot = (
    "<style>html.night,html.night body{background:#000!important;color:#FF0000!important}"
    "html.night::after{content:'';position:fixed;inset:0;background:#ff0000;mix-blend-mode:multiply;pointer-events:none;z-index:2147483000}"
    "html.night.canvas-color::after{display:none}"
    "html.night.canvas-color [data-testid=live-preview],html.night.canvas-color [data-testid=live-stage-image],html.night.canvas-color [data-testid=live-image],html.night.canvas-color [data-testid=fullscreen-live],html.night.canvas-color [data-testid=theater-live],html.night.canvas-color [data-testid=theater-live-image]{position:relative;z-index:2147483646;isolation:isolate;filter:none!important}"
    "html.night [data-testid=calibration-selected-choice]{border-color:red!important}"
    "html.night [data-testid=calibration-selected-choice]>*{color:red!important}"
    "html.night [data-testid=calibration-save]{background:red!important}"
    "html.night [data-testid=calibration-save]>*{color:black!important}"
    "html.night [data-testid=live-badge]{background:transparent!important;border:1px solid #ff2414!important}"
    "html.night [data-testid=live-badge] *{color:#ff2414!important;background:transparent!important}html.night [data-testid=live-badge] > :first-child{background:#ff2414!important}</style>"
    "<script>try{var n=localStorage.getItem('sp-night');"
    "if(n==='1'){document.documentElement.classList.add('night');"
    "if(localStorage.getItem('sp-night-canvas')==='color')document.documentElement.classList.add('canvas-color');}}"
    "catch(e){}</script>"
    "<link id=\"sp-light-overrides\" rel=\"stylesheet\" href=\"/static/starboard/light_overrides.css\">"
    "<script>try{var p=localStorage.getItem('sp-appearance')||'system';"
    "if(p!=='light'&&p!=='dark'&&p!=='system')p='system';"
    "var sys=window.matchMedia&&window.matchMedia('(prefers-color-scheme: light)').matches?'light':'dark';"
    "var r=localStorage.getItem('sp-night')==='1'?'night':(p==='system'?sys:p);"
    "var el=document.documentElement;el.dataset.appearance=p;el.dataset.theme=r;"
    "el.classList.toggle('light-mode',r==='light');el.classList.toggle('dark-mode',r==='dark');"
    "el.style.colorScheme=r==='light'?'light':'dark';}catch(e){}</script>"
)
if "sp-night" not in html and "</head>" in html:
    html = html.replace("</head>", boot + "</head>", 1)
    path.write_text(html, encoding="utf-8")
PY
rm -rf "$DEST.new"
cp -a "$TMP/export" "$DEST.new"
rm -f "$DEST.new/metadata.json"
rm -rf "$DEST.old"
if [ -d "$DEST" ]; then mv "$DEST" "$DEST.old"; fi
mv "$DEST.new" "$DEST"
rm -rf "$DEST.old"
python3 - "$DEST" "$ROOT/mobile" << 'PY'
import pathlib, re, sys
root = pathlib.Path(sys.argv[1])
mobile = pathlib.Path(sys.argv[2])
modules = mobile / "node_modules"
extras = mobile / "assets"
if not root.is_dir():
    raise SystemExit(0)
index = {}
for base in (modules, extras):
    if not base.is_dir():
        continue
    for path in base.rglob("*.png"):
        index.setdefault(path.name, path)
uris = set()
for js in root.rglob("*.js"):
    uris.update(re.findall(r"/assets/[A-Za-z0-9_@./+-]+\.png", js.read_text(encoding="utf-8", errors="ignore")))
for uri in sorted(uris):
    dest = root / uri.lstrip("/")
    if dest.is_file():
        continue
    name = pathlib.Path(uri).name
    match = re.match(r"^(?P<stem>.+?)\.[0-9a-f]{16,}(?P<scale>@\dx)?\.png$", name)
    stems = [name]
    if match:
        stem, scale = match.group("stem"), match.group("scale") or ""
        stems = [f"{stem}{scale}.png", f"{stem}.png"]
    src = next((index[item] for item in stems if item in index), None)
    if src is None:
        continue
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(src.read_bytes())
PY
echo "web app installed in $DEST ($(du -sh "$DEST" | cut -f1))"
