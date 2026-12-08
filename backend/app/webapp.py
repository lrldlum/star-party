"""Unified web (Nov 23 2026): the Star Party backend serves the same v5 Expo app the phones run.

The Expo Web export lives in ``app/static/webapp`` (built by ``scripts/build_webapp.sh`` through a temp dir). Every
app route answers with its index.html, with a same-origin marker injected so the app talks to this server (no
server field, cookies and per-tab ``?profile=`` sessions just work). The Mac launcher serves the same bundle without
the marker and keeps its configured server and SMB bridge.

Legacy Jinja party pages (/room/{id}, /history, /parties) redirect into the app, and any other unknown browser path
gets the app too (its not-found screen); /api/* keeps its JSON 404. When no export is present (a dev
checkout), the old templates still render so nothing 404s.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

WEBAPP_DIR = Path(__file__).resolve().parent / "static" / "webapp"
MARKER = '<meta name="starparty-api" content="same-origin"><script>window.__STARPARTY_SAME_ORIGIN__=true</script>'
# The native desktop window is a wide laptop screen with a left sidebar. Full color is the
# default. The public site does not get this frame.
# Same matrix as the iPhone night shots (docs/design/phase1). Applied to every photo,
# badge, and img while the desktop window is in night mode.
NIGHT_IMAGE_FILTER = (
    '<svg id="starparty-redify-svg" width="0" height="0" style="position:absolute" aria-hidden="true">'
    '<filter id="redify" color-interpolation-filters="sRGB">'
    '<feColorMatrix type="matrix" values="0.40 0.75 0.25 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1 0"/>'
    '</filter></svg>'
    '<style id="starparty-night-images">'
    'html.night img,html.night picture,html.night video,html.night canvas,'
    'html.night [data-testid$="-photo"],html.night [data-testid$="-badge"],'
    'html.night [data-testid*="avatar"],html.night [data-testid*="Avatar"],'
    'html.night [role="img"]{filter:url(#redify)!important}'
    '</style>'
)

DESKTOP_STYLE = (
    NIGHT_IMAGE_FILTER +
    '<style id="starparty-desktop">html,body{margin:0;height:100%;background:#04080E '
    'url("/assets/assets/v5/bg_app_starfield_dim.689500293da78249223415c39f8c79c4.webp") center/cover no-repeat fixed;}'
    '#starparty-sidebar{position:fixed;z-index:20;left:0;top:0;bottom:0;width:232px;box-sizing:border-box;'
    'display:flex;flex-direction:column;gap:2px;padding:14px 12px 12px;background:rgba(7,12,19,.92);border-right:1px solid #1E3043;}'
    '#starparty-sidebar .brand{display:flex;align-items:center;gap:10px;padding:2px 8px 12px;color:#EEF3F8;}'
    '#starparty-sidebar .brand b{display:block;font:750 16px Inter,system-ui,sans-serif;}'
    '#starparty-sidebar .brand span{display:block;font:600 11.5px Inter,system-ui,sans-serif;color:#7F93A7;}'
    '#starparty-sidebar .bm{width:32px;height:32px;border-radius:10px;display:grid;place-items:center;'
    'background:linear-gradient(180deg,#FFC184,#F2A65E);color:#1A1007;}'
    '#starparty-sidebar .pty{display:flex;align-items:center;gap:10px;padding:8px 10px;border-radius:14px;'
    'background:rgba(13,24,35,.78);border:1px solid rgba(255,255,255,.08);margin-bottom:10px;color:#EEF3F8;text-decoration:none;}'
    '#starparty-sidebar .pty b{display:block;font:700 13.5px Inter,system-ui,sans-serif;}'
    '#starparty-sidebar .pty span{display:block;font:600 11.5px Inter,system-ui,sans-serif;color:#7F93A7;}'
    '#starparty-sidebar a.ni{display:flex;align-items:center;gap:10px;height:38px;padding:0 10px;border-radius:12px;'
    'color:#A3B4C5;text-decoration:none;font:600 14px Inter,system-ui,sans-serif;border:1px solid transparent;}'
    '#starparty-sidebar a.ni svg{width:18px;height:18px;flex:none;}'
    '#starparty-sidebar a.ni[aria-current="page"]{background:rgba(242,166,94,.14);color:#F2A65E;border-color:rgba(242,166,94,.38);}'
    '#starparty-sidebar .soon{margin-left:auto;font:800 9.5px Inter,system-ui,sans-serif;letter-spacing:.06em;'
    'color:#7F93A7;border:1px solid #2A4058;border-radius:6px;padding:2px 6px;}'
    '#starparty-sidebar .live{margin-left:auto;background:#FF5A7A;color:#fff;border-radius:5px;'
    'font:800 9.5px Inter,system-ui,sans-serif;letter-spacing:.06em;padding:2px 5px;}'
    '#root{margin-left:220px;width:auto;max-width:none;height:100%;background:transparent;}'
    '#root [role="tablist"]{max-width:100%;}</style>'
    '<meta name="starparty-desktop" content="desktop">'
    '<script>window.__STARPARTY_DESKTOP__=true</script>'
    '<script>try{var m=document.cookie.match(/(?:^|; )st_boot=([^;]*)/);'
    'if(m&&m[1])localStorage.setItem("st_token",decodeURIComponent(m[1]));}catch(e){}</script>'
    '<nav id="starparty-sidebar" data-testid="desktop-sidebar" data-color-default="full" aria-label="Star Party">'
    '<div class="brand"><div class="bm"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M12 3l2.6 5.6 6.1.7-4.5 4.2 1.2 6L12 16.5 6.6 19.5l1.2-6L3.3 9.3l6.1-.7z"/></svg></div><div><b>Star Party</b><span>Host app</span></div></div>'
    '<a class="pty" data-testid="party-switcher" data-nav="switcher" href="/host/party-settings"><div><b>Current party</b><span>Open settings</span></div></a>'
    '<a class="ni" data-nav="tonight" href="/host/tonight"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M20 14.5A8 8 0 019.5 4a8 8 0 1010.5 10.5z"/></svg><span>Tonight</span></a>'
    '<a class="ni" data-nav="sky" href="/static/host/sky.html?embed=1"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M7 18a4.5 4.5 0 01-.6-8.96A6 6 0 0118 10.5a3.75 3.75 0 01-.5 7.5z"/></svg><span>Sky</span></a>'
    '<a class="ni" data-nav="bortle" href="/static/host/bortle.html?embed=1"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M12 21s7-5.8 7-11a7 7 0 10-14 0c0 5.2 7 11 7 11z"/></svg><span>Bortle</span></a>'
    '<a class="ni" data-nav="vote" href="/host/vote"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><rect x="3" y="3" width="18" height="18" rx="4"/><path d="M8 12l3 3 5-6"/></svg><span>Vote</span></a>'
    '<a class="ni" data-nav="live" data-live="current" href="/party"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><circle cx="12" cy="12" r="2.2"/><path d="M7.8 7.8a6 6 0 000 8.4M16.2 7.8a6 6 0 010 8.4"/></svg><span>Live</span><span class="live">LIVE</span></a>'
    '<a class="ni" data-nav="array" href="/asiair"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><rect x="3" y="3" width="7.5" height="7.5" rx="2"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="2"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="2"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="2"/></svg><span>Telescopes / Array</span></a>'
    '<a class="ni" data-nav="quality" href="#soon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M4 20V10M10 20V4M16 20v-8M22 20H2"/></svg><span>Quality</span><span class="soon">Soon</span></a>'
    '<a class="ni" data-nav="calib" href="/library"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/></svg><span>Calibration</span></a>'
    '<a class="ni" data-nav="masters" href="/library"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M12 3l9 5-9 5-9-5 9-5z"/><path d="M3 13l9 5 9-5"/></svg><span>Masters</span></a>'
    '<a class="ni" data-nav="archive" href="#soon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v9a2 2 0 002 2h10a2 2 0 002-2V9M10 13h4"/></svg><span>Archive</span><span class="soon">Soon</span></a>'
    '<a class="ni" data-nav="chat" href="/party"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M4 6.5A2.5 2.5 0 016.5 4h11A2.5 2.5 0 0120 6.5v8a2.5 2.5 0 01-2.5 2.5H10l-4.5 3.5V17"/></svg><span>Chat</span></a>'
    '<a class="ni" data-nav="gallery" href="#soon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"><rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="8.5" cy="10" r="1.5"/><path d="M21 16l-5-5-9 9"/></svg><span>Gallery</span><span class="soon">Soon</span></a>'
    '</nav>'
    '<script id="starparty-desktop-nav">(function(){'
    'function mount(){var nav=document.getElementById("starparty-sidebar");if(!nav||!document.body)return;'
    'if(nav.parentNode!==document.body)document.body.insertBefore(nav,document.body.firstChild);'
    'var path=(location.pathname||"/").replace(/\\/$/,"")||"/";'
    'var links=nav.querySelectorAll("a");'
    'for(var i=0;i<links.length;i++){var a=links[i];var href=a.getAttribute("href");var on=false;'
    'if(a.getAttribute("data-live"))on=path.indexOf("/party/")===0;'
    'else if(a.getAttribute("data-nav")==="party")on=path==="/party";'
    'else on=path===href||path.indexOf(href+"/")===0;'
    'if(on)a.setAttribute("aria-current","page");else a.removeAttribute("aria-current");}}'
    'document.addEventListener("click",function(ev){var t=ev.target;if(!t||!t.closest)return;'
    'var a=t.closest("#starparty-sidebar a[data-live]");if(!a)return;ev.preventDefault();'
    'fetch("/api/parties/current",{credentials:"include"}).then(function(r){return r.json();}).then(function(body){'
    'var id=body&&body.party&&body.party.id;location.assign(id?"/party/"+id:"/party");}).catch(function(){location.assign("/party");});});'
    'if(document.body)mount();else document.addEventListener("DOMContentLoaded",mount);'
    'window.addEventListener("popstate",mount);'
    '})();</script>'
    # Full colour is the desktop default, day or night. Red is only the Profile switch.
    # The web boot script no longer follows the clock either: red is only the Profile switch.
    '<script id="starparty-desktop-night">(function(){'
    'var KEY="sp-night";'
    'function on(){try{return localStorage.getItem(KEY)==="1";}catch(e){return false;}}'
    'function skyRed(next){var sky=document.querySelector("#starparty-sidebar a[data-nav=sky]");'
    'if(!sky)return;var href=sky.getAttribute("href")||"";var base=href.replace(/([?&])red=1&?/,"$1").replace(/[?&]$/,"");'
    'if(next)sky.setAttribute("href",base+(base.indexOf("?")>=0?"&":"?")+"red=1");else sky.setAttribute("href",base);}'
    'function apply(next){try{localStorage.setItem(KEY,next?"1":"0");}catch(e){}'
    'document.documentElement.classList.toggle("night",next);skyRed(next);}'
    'apply(on());'
    'var busy=false;'
    'function paint(el){busy=true;var next=on();el.setAttribute("aria-pressed",next?"true":"false");'
    'el.innerHTML="<span>Red night mode</span><span style=\\"width:44px;height:26px;border-radius:13px;background:"+(next?"#F2A65E":"#1A2C40")+'
    '";position:relative;flex:none;display:inline-block\\"><span style=\\"position:absolute;top:3px;width:20px;height:20px;border-radius:10px;background:#fff;left:"+(next?"21px":"3px")+"\\"></span></span>";'
    'busy=false;}'
    'function row(){if(busy)return;var here=/\\/profile\\/?$/.test(location.pathname);'
    'var el=document.getElementById("sp-night-row");'
    'if(!here){if(el)el.remove();return;}'
    'if(el)return;'
    'var card=document.querySelector("[data-testid=profile-avatar-card]");'
    'if(!card||!card.parentElement)return;'
    'el=document.createElement("button");el.id="sp-night-row";el.type="button";'
    'el.setAttribute("data-testid","night-mode-toggle");'
    'el.style.cssText="display:flex;align-items:center;justify-content:space-between;gap:12px;width:100%;margin-top:12px;padding:14px 16px;border-radius:16px;border:1px solid #1E3043;background:rgba(13,24,35,.92);color:#EEF3F8;font:600 15px Inter,system-ui,sans-serif;text-align:left;";'
    'el.onclick=function(){apply(!on());paint(el);};'
    'card.parentElement.insertBefore(el,card.nextSibling);paint(el);}'
    'new MutationObserver(row).observe(document.documentElement,{childList:true,subtree:true});row();'
    '})();</script>'
)

# Every route of the app (expo-router file routes). Unknown deep links still get the app (+not-found screen).
SPA_ROUTES = [
    "/", "/login", "/signup", "/party", "/party/join", "/party/vote", "/party/{party_id}", "/sky", "/master",
    "/library", "/asiair", "/asiair/{rest:path}", "/profile", "/profile/{rest:path}", "/tonight", "/capture",
]

# Never answered with the app: the API, sockets, static files and the engine keep their JSON / plain 404s.
NON_SPA_PREFIXES = ("/api/", "/ws/", "/_expo/", "/assets/", "/static/", "/guide-media/", "/engine/", "/smb-bridge")

_cache: dict[str, tuple[float, str]] = {}


def is_spa_path(path: str) -> bool:
    if path == "/api" or path.startswith(NON_SPA_PREFIXES):
        return False
    last = path.rsplit("/", 1)[-1]
    return "." not in last  # /no-such-page -> app; /missing.js, /robots.txt -> a real 404


def available() -> bool:
    return (WEBAPP_DIR / "index.html").is_file()


def index_html(desktop: bool = False) -> str:
    path = WEBAPP_DIR / "index.html"
    mtime = path.stat().st_mtime
    key = "desktop" if desktop else "plain"
    hit = _cache.get(key)
    if hit and hit[0] == mtime:
        return hit[1]
    raw = path.read_text(encoding="utf-8")
    html = raw.replace("</head>", MARKER + "</head>", 1) if "starparty-api" not in raw else raw
    if desktop and 'id="starparty-desktop"' not in html:
        html = html.replace("</head>", DESKTOP_STYLE + "</head>", 1)
    _cache[key] = (mtime, html)
    return html


def spa_response() -> HTMLResponse:
    return HTMLResponse(index_html(), headers={"Cache-Control": "no-cache"})


class _ImmutableStatic(StaticFiles):
    async def get_response(self, path: str, scope):  # type: ignore[override]
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def register_spa(app: FastAPI) -> bool:
    """Mount the export's /_expo and /assets and claim the app routes. Returns False when no export is present."""
    if not available():
        return False
    if (WEBAPP_DIR / "_expo").is_dir():
        app.mount("/_expo", _ImmutableStatic(directory=str(WEBAPP_DIR / "_expo")), name="webapp-expo")
    if (WEBAPP_DIR / "assets").is_dir():
        app.mount("/assets", _ImmutableStatic(directory=str(WEBAPP_DIR / "assets")), name="webapp-assets")

    async def spa(request: Request) -> Response:
        desktop = request.headers.get("x-starparty-desktop") == "1"
        return HTMLResponse(index_html(desktop=desktop), headers={"Cache-Control": "no-cache"})

    for route in SPA_ROUTES:
        app.add_api_route(route, spa, methods=["GET"], response_class=HTMLResponse, include_in_schema=False)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        icon = WEBAPP_DIR / "favicon.ico"
        if icon.is_file():
            return Response(icon.read_bytes(), media_type="image/x-icon", headers={"Cache-Control": "public, max-age=86400"})
        return Response(status_code=404)

    # Legacy web room / history links (shared before the unified app) land in the same app. QA B5: a non-numeric
    # id (/room/abc) used to answer a raw 422; it now lands on the party list.
    @app.get("/room/{party_id}", include_in_schema=False)
    def legacy_room(party_id: str, request: Request):
        dest = f"/party/{party_id}" if party_id.isdigit() else "/party"
        return RedirectResponse(_with_query(dest, request), status_code=302)

    # QA B5: an unknown browser path (/no-such-page) gets the app (its not-found screen), never FastAPI's JSON 404.
    # Only GET/HEAD for paths no route matched; /api/* and static files keep their JSON / plain 404.
    @app.exception_handler(StarletteHTTPException)
    async def spa_not_found(request: Request, exc: StarletteHTTPException):
        if (exc.status_code == 404 and request.method in ("GET", "HEAD") and "endpoint" not in request.scope
                and is_spa_path(request.url.path)):
            return spa_response()
        return await http_exception_handler(request, exc)

    @app.get("/history", include_in_schema=False)
    def legacy_history(request: Request):
        return RedirectResponse(_with_query("/party", request), status_code=302)

    @app.get("/parties", include_in_schema=False)
    def legacy_parties(request: Request):
        return RedirectResponse(_with_query("/party", request), status_code=302)

    return True


def _with_query(path: str, request: Request) -> str:
    q = request.url.query
    return f"{path}?{q}" if q else path
