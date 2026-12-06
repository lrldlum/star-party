#!/usr/bin/env python3
"""Rebuild the host Sky Checker pages from the approved mockup generators.

The pages in backend/app/static/host/ are the product screens. They reuse the
CSS, icons and type in docs/design/sky_checker/html rather than a second stylesheet.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HTML = ROOT / "docs/design/sky_checker/html"
HOST = ROOT / "backend/app/static/host"
WORK = Path("/tmp/skybuild")
PY = sys.executable

FACE = """@font-face{font-family:Inter;src:url("file:///usr/share/fonts/truetype/macos/Inter-Regular.ttf");font-weight:400}
@font-face{font-family:Inter;src:url("file:///usr/share/fonts/truetype/macos/Inter-Medium.ttf");font-weight:500}
@font-face{font-family:Inter;src:url("file:///usr/share/fonts/truetype/macos/Inter-SemiBold.ttf");font-weight:600}
@font-face{font-family:Inter;src:url("file:///usr/share/fonts/truetype/macos/Inter-Bold.ttf");font-weight:700}
@font-face{font-family:Inter;src:url("file:///usr/share/fonts/truetype/macos/Inter-Bold.ttf");font-weight:800}"""

OLD_FACE = '@font-face{font-family:Inter;src:url("file:///usr/share/fonts/truetype/sand-box/google/Inter/Inter-VariableFont_opsz,wght.ttf");font-weight:100 900}'

STATE_JS = """
<style>
.fl2 input{outline:none;background:transparent}
.fl2 input::placeholder{color:var(--ink3);opacity:1}
.red .hdot{background:#FF0000!important;border-color:#000!important}
.c6 span svg,.mrow .t3 svg{width:12px;height:12px}
html.embed .side,html.embed .tbar{display:none!important}
html.embed .main{left:0!important;top:0!important}
</style>
<script>
(function(){
  if(new URLSearchParams(location.search).get('embed')==='1') document.documentElement.classList.add('embed');
  var KLASS={est:'4',man:'3',sqm:'5'};
  function mark(n){
    document.querySelectorAll('.wscale [data-b]').forEach(function(el){
      el.classList.toggle('on', el.getAttribute('data-b')===String(n));
    });
  }
  function show(st){
    document.querySelectorAll('[data-st]').forEach(function(el){
      el.style.display = el.getAttribute('data-st')===st ? '' : 'none';
    });
    if(KLASS[st]) mark(KLASS[st]);
  }
  document.addEventListener('click', function(e){
    var t = e.target.closest && e.target.closest('.tg2');
    if(t){ show(t.classList.contains('on') ? 'est' : 'man'); }
    var pk = e.target.closest && e.target.closest('.pk');
    if(pk){
      var pick = pk.closest('.pick');
      if(pick && !pick.classList.contains('dis')){
        pick.querySelectorAll('.pk').forEach(function(el){ el.classList.remove('sel'); });
        pk.classList.add('sel');
        mark((pk.textContent||'').trim());
      }
    }
    var a = e.target.closest && e.target.closest('a');
    if(!a) return;
    if(/Clear/.test(a.textContent||'')) show('man');
    if(/Reset/.test(a.textContent||'')) show('est');
  });
  document.addEventListener('change', function(e){
    if(e.target.matches && e.target.matches('[data-sqm]')){
      var v = parseFloat(e.target.value);
      if(v>=16 && v<=22.5) show('sqm');
    }
  });
})();
</script>
"""

GEN = r"""
import sys
red = "--red" in sys.argv
sys.argv = ["build", "--red"] if red else ["build"]
import sky, bortle, ctx
sfx = "_red" if red else ""
open(f"sky_windows{sfx}.html","w").write(sky.win_page())
open(f"sky_moonup{sfx}.html","w").write(sky.win_page(sky.MOONUP))
open(f"sky_iphone{sfx}.html","w").write(sky.phone_page())
open(f"bortle_windows{sfx}.html","w").write(bortle.bortle_windows())
open(f"bortle_iphone{sfx}.html","w").write(bortle.bortle_phone())
open(f"ctx_windows{sfx}.html","w").write(ctx.win_ctx())
open(f"ctx_phone{sfx}.html","w").write(ctx.phone_ctx())
print("generated", sfx or "color")
"""


def patch_sources() -> None:
    if WORK.exists():
        shutil.rmtree(WORK)
    shutil.copytree(HTML, WORK, ignore=shutil.ignore_patterns("*.html", "__pycache__", "*.pyc"))
    for name in ("src/phase1.css", "src/v5_phone.css"):
        p = WORK / name
        text = p.read_text()
        if OLD_FACE not in text:
            raise SystemExit(f"font face not found in {name}")
        p.write_text(text.replace(OLD_FACE, FACE))

    sky = (WORK / "sky.py").read_text()
    sky = sky.replace("<span>Source: TBD</span>", "<span>Open-Meteo · 7Timer!</span>")
    sky = sky.replace(
        "Forecast source: TBD · updated 3:00 PM · °F · mph.",
        "Weather data by Open-Meteo.com · Seeing and transparency by 7Timer! · updated 3:00 PM · °F · mph. Moon and darkness are computed on this device.",
    )
    (WORK / "sky.py").write_text(sky)

    bortle = (WORK / "bortle.py").read_text()
    old_cards = """    cards=''.join(f'<div style="min-width:0">{bcard(s,c,False)}</div>' for s,c in [('est','State 1 · default'),('man','State 2 · override'),('sqm','State 3 · measured')])
    content=f'''<div class="phd"><div class="tt"><div class="h2">Profile</div><div class="sub">Your rig, location and sky darkness · shown to the party on your rig card</div></div><div class="acts"><div class="btn s" style="height:36px;font-size:13px">Cancel</div><div class="btn p" style="height:36px;font-size:13px">Save</div></div></div>
{prof}
<div class="row2"><div class="lbl">Sky darkness · three states of the same card</div><span class="t3" style="font-size:12px">Precedence: <b style="color:var(--ink)">SQM reading</b> › manual pick › location estimate</span></div>
<div class="bcols">{cards}</div>
{scale_strip()}'''"""
    new_cards = """    states=''.join(f'<div data-st="{s}" style="{"" if s=="est" else "display:none"}">{bcard(s,"Sky darkness",False)}</div>' for s in ("est","man","sqm"))
    def _sq(b):
        return ("≥ "+format(BSQM[b][0],".2f")) if b==1 else (("< "+format(BSQM[b][1],".2f")) if b==9 else format(BSQM[b][0],".2f")+"–"+format(BSQM[b][1],".2f"))
    scale=''.join(f'<div class="srow2{" on" if b==EST else ""}" data-b="{b}"><span style="width:40px;flex:none">{bchip(b,"sm")}</span><div class="grow"><div class="t1">{BNAME[b]}</div><div class="t3">SQM {_sq(b)} · limiting mag {BNELM[b]}</div></div></div>' for b in range(1,10))
    content=f'''<div class="phd"><div class="tt"><div class="h2">Profile</div><div class="sub">Your rig, location and sky darkness · shown to the party on your rig card</div></div><div class="acts"><div class="btn s" style="height:36px;font-size:13px">Cancel</div><div class="btn p" style="height:36px;font-size:13px">Save</div></div></div>
{prof}
<div class="brow"><div id="skycard">{states}</div><div class="glass wscale"><div class="lbl">Bortle scale</div><div class="t3 wsub">Darker sky first · your class is marked</div>{scale}</div></div>'''"""
    if old_cards not in bortle:
        raise SystemExit("windows bortle card block not found")
    bortle = bortle.replace(old_cards, new_cards)
    bortle = bortle.replace(
        ".bcard{height:auto}\n.scale{flex:none}\n",
        """.bcard{height:auto}
.scale{flex:none}
.brow{display:flex;gap:14px;align-items:stretch;min-height:0;flex:1}
#skycard{flex:1.08;min-width:0;display:flex}
#skycard>[data-st]{flex:1;display:flex;flex-direction:column}
#skycard .bcw,#skycard .bcard{flex:1}
.wscale{flex:0.92;min-width:320px;padding:12px 12px 8px;border-radius:16px;display:flex;flex-direction:column;min-height:0}
.wscale .wsub{margin:2px 2px 6px;font-size:11.5px}
.wscale .srow2{display:flex;align-items:center;gap:10px;padding:0 8px;border-radius:9px;flex:1}
.wscale .srow2 .t1{font-size:13px;line-height:16px;font-weight:700}
.wscale .srow2 .t3{font-size:11px;line-height:14px;margin-top:1px}
.wscale .srow2.on{background:var(--surf3);box-shadow:inset 0 0 0 1.5px var(--line2)}
.wscale .srow2.on::after{content:"Your class";margin-left:auto;font-size:10px;font-weight:750;letter-spacing:.06em;text-transform:uppercase;color:var(--ink2);flex:none}
.red .wscale .srow2.on{background:#140000;box-shadow:inset 0 0 0 1.5px #FF0000}
.red .wscale .srow2.on::after{color:#FF0000}
""",
    )
    old_phone = """    cards=''.join(bcard(s,c) for s,c in [('est','State 1 · Estimated (default)'),('man','State 2 · Manual override'),('sqm','State 3 · SQM measured')])"""
    new_phone = """    cards=''.join(f'<div data-st="{s}" style="margin-top:8px{"" if s=="est" else ";display:none"}">{bcard(s,"Sky darkness",False)}</div>' for s in ("est","man","sqm"))"""
    if old_phone not in bortle:
        raise SystemExit("phone bortle card block not found")
    bortle = bortle.replace(old_phone, new_phone)
    bortle = bortle.replace(
        '<div class="fl2"><span class="ph3">e.g. 21.30</span><span class="un">mag/arcsec²</span></div>',
        '<label class="fl2"><input data-sqm inputmode="decimal" placeholder="e.g. 21.30" style="all:unset;width:110px;color:inherit;font:inherit;font-weight:550"><span class="un">mag/arcsec²</span></label>',
    )
    bortle = bortle.replace(
        "Light-pollution estimate: data source TBD.",
        "Light-pollution estimate: Natural Earth populated places (public domain).",
    )
    (WORK / "bortle.py").write_text(bortle)

    ctx = (WORK / "ctx.py").read_text()
    old = '{ {"est":"estimated","man":"manual","sqm":"SQM"}[st] }'
    new = '{ {"est":"","man":ic("edit",2.2),"sqm":ic("gauge",2.2)}[st] }'
    if old not in ctx:
        raise SystemExit("phone source words not found")
    ctx = ctx.replace(old, new)
    header = '<div class="c6">Hours ↑ / ✓</div>'
    if header not in ctx:
        raise SystemExit("hours header not found")
    ctx = ctx.replace(header, '<div class="c6" style="display:flex;justify-content:flex-end;gap:4px;align-items:center">Hours <span style="display:inline-flex;width:11px;height:11px">{ic("up",2.2)}</span> / <span style="display:inline-flex;width:11px;height:11px">{ic("check",2.4)}</span></div>')
    (WORK / "ctx.py").write_text(ctx)


def generate() -> None:
    subprocess.check_call([PY, "-c", GEN], cwd=WORK)
    subprocess.check_call([PY, "-c", GEN, "--red"], cwd=WORK)


def publish() -> None:
    assets = HOST / "assets"
    if assets.exists():
        shutil.rmtree(assets)
    shutil.copytree(WORK / "assets", assets)
    mapping = {
        "sky_windows.html": "sky.html",
        "sky_windows_red.html": "sky_red.html",
        "sky_iphone.html": "sky_iphone.html",
        "sky_iphone_red.html": "sky_iphone_red.html",
        "sky_moonup.html": "sky_moonup.html",
        "sky_moonup_red.html": "sky_moonup_red.html",
        "bortle_windows.html": "bortle.html",
        "bortle_windows_red.html": "bortle_red.html",
        "bortle_iphone.html": "bortle_iphone.html",
        "bortle_iphone_red.html": "bortle_iphone_red.html",
        "ctx_windows.html": "ctx_windows.html",
        "ctx_windows_red.html": "ctx_windows_red.html",
        "ctx_phone.html": "ctx_phone.html",
        "ctx_phone_red.html": "ctx_phone_red.html",
    }
    note = "<!-- Sky Checker host page. Generated from docs/design/sky_checker/html. PR #29 sidebar: link Sky under Tonight to /static/host/sky.html?party=<id>&embed=1 so this page does not draw a second sidebar. ?red=1 is sky_red.html. -->\n"
    for src, dest in mapping.items():
        text = (WORK / src).read_text()
        if "sky_windows" in src and not src.endswith("_red.html"):
            text = text.replace("<head>", "<head>" + '<script>if(new URLSearchParams(location.search).get("red")==="1")location.replace("sky_red.html"+location.search);</script>', 1)
        text = text.replace("</body>", STATE_JS + "</body>", 1)
        (HOST / dest).write_text(note + text)
    (HOST / "chips.html").write_text((HOST / "ctx_windows.html").read_text())
    for stale in ("sky.css", "sky_page.js"):
        p = HOST / stale
        if p.exists():
            p.unlink()


def main() -> None:
    patch_sources()
    generate()
    publish()
    print("host pages written to", HOST)


if __name__ == "__main__":
    main()
