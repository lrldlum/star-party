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

import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Match, Route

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
    'html.night.canvas-color::after{display:none}'
    'html.night.canvas-color [data-testid="live-preview"],'
    'html.night.canvas-color [data-testid="live-image"],'
    'html.night.canvas-color img[data-testid="live-image"],'
    'html.night.canvas-color [data-testid="live-stage-image"] img,'
    'html.night.canvas-color [data-testid="fullscreen-live"] img,'
    'html.night.canvas-color [data-testid="theater-live"],'
    'html.night.canvas-color [data-testid="theater-live-image"],'
    'html.night.canvas-color [data-testid="theater-live"] img{filter:none!important}'
    '</style>'
)

DESKTOP_STYLE = (
    NIGHT_IMAGE_FILTER +
    '<link id="starparty-desktop" rel="stylesheet" href="/static/starboard/starboard.css">'
    '<link id="sp-light-overrides" rel="stylesheet" href="/static/starboard/light_overrides.css">'
    '<link id="sp-signin-map" rel="stylesheet" href="/static/starboard/signin_map.css">'
    '<meta name="starparty-desktop" content="desktop">'
    # The local host relays SMB for the ASIAIR connect/browse screens (host/core/smb_bridge.py).
    '<meta name="starparty-smb-bridge" content="same-origin">'
    '<script>window.__STARPARTY_DESKTOP__=true</script>'
    # Packaged desktop sign-in must never show a loopback/debug server line.
    '<script id="starparty-hide-loopback-server">(function(){'
    'function hide(){try{'
    'document.querySelectorAll(".sb-auth-card .sb-hint,.sb-login .sb-hint,[data-testid=server-disclosure]").forEach(function(el){'
    'var t=String(el.textContent||"");'
    'if(/server/i.test(t)&&/(127\\.0\\.0\\.1|localhost|\\[::1\\])/i.test(t)){el.style.display="none";el.setAttribute("hidden","");}'
    '});'
    '}catch(e){}}'
    'hide();'
    'try{new MutationObserver(hide).observe(document.documentElement,{childList:true,subtree:true,characterData:true});}catch(e){}'
    '})();</script>'
    '<script>try{var m=document.cookie.match(/(?:^|; )st_boot=([^;]*)/);'
    'if(m&&m[1])localStorage.setItem("st_token",decodeURIComponent(m[1]));}catch(e){}</script>'
    # Full colour is the desktop default, day or night. Red is only the Profile switch.
    # The web boot script no longer follows the clock either: red is only the Profile switch.
    '<script id="starparty-desktop-night">(function(){'
    'var KEY="sp-night";'
    'function on(){try{return localStorage.getItem(KEY)==="1";}catch(e){return false;}}'
    'function canvas(){try{return localStorage.getItem("sp-night-canvas")==="color";}catch(e){return false;}}'
    'function apply(next){try{localStorage.setItem(KEY,next?"1":"0");}catch(e){}'
    'document.documentElement.classList.toggle("night",next);'
    'document.documentElement.classList.toggle("canvas-color",!!next&&canvas());}'
    'apply(on());'
    'var busy=false;'
    'function paint(el){busy=true;var next=on();el.setAttribute("aria-pressed",next?"true":"false");'
    'el.innerHTML="<span>Red-Light Night Mode</span><span style=\\"width:44px;height:26px;border-radius:13px;background:"+(next?"#FF0000":"rgba(255,255,255,.12)")+'
    '";position:relative;flex:none;display:inline-block\\"><span style=\\"position:absolute;top:3px;width:20px;height:20px;border-radius:10px;background:"+(next?"#140000":"#F5F5F7")+";left:"+(next?"21px":"3px")+"\\"></span></span>";'
    'busy=false;}'
    'function row(){if(busy)return;var here=/\\/profile\\/?$/.test(location.pathname);'
    'var el=document.getElementById("sp-night-row");'
    'if(!here){if(el)el.remove();return;}'
    'if(el)return;'
    'var card=document.querySelector("[data-testid=profile-avatar-card]");'
    'if(!card||!card.parentElement)return;'
    'el=document.createElement("button");el.id="sp-night-row";el.type="button";'
    'el.setAttribute("data-testid","night-mode-toggle");'
    'el.style.cssText="display:flex;align-items:center;justify-content:space-between;gap:12px;width:100%;margin-top:12px;padding:12px 0;border:0;border-top:1px solid rgba(255,255,255,.09);border-bottom:1px solid rgba(255,255,255,.09);background:transparent;color:#F5F5F7;font:600 15px Inter,system-ui,sans-serif;text-align:left;";'
    'el.onclick=function(){apply(!on());paint(el);};'
    'card.parentElement.insertBefore(el,card.nextSibling);paint(el);}'
    'new MutationObserver(row).observe(document.documentElement,{childList:true,subtree:true});row();'
    '})();</script>'
)

# Every route of the app (expo-router file routes). Unknown deep links still get the app (+not-found screen).
SPA_ROUTES = [
    "/", "/login", "/signup", "/party", "/party/create", "/party/host", "/party/join", "/party/vote", "/party/{party_id}", "/sky", "/sky-checker", "/master",
    "/library", "/asiair", "/asiair/{rest:path}", "/profile", "/profile/{rest:path}", "/tonight", "/capture", "/settings",
    "/onboarding", "/fields", "/fields/{target_id}", "/party/settings",
]

# Never answered with the app: the API, sockets, static files and the engine keep their JSON / plain 404s.
NON_SPA_PREFIXES = ("/api/", "/ws/", "/_expo/", "/assets/", "/static/", "/guide-media/", "/engine/", "/smb-bridge", "/watch", "/spectate")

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
    local_host = desktop and os.environ.get("HOST_MODE") == "1"
    key = "desktop-host" if local_host else "desktop" if desktop else "plain"
    hit = _cache.get(key)
    if hit and hit[0] == mtime:
        return hit[1]
    raw = path.read_text(encoding="utf-8")
    html = raw.replace("</head>", MARKER + "</head>", 1) if "starparty-api" not in raw else raw
    if 'id="sp-light-overrides"' not in html:
        html = html.replace(
            "</head>",
            '<link id="sp-light-overrides" rel="stylesheet" href="/static/starboard/light_overrides.css">'
            "<script>try{var p=localStorage.getItem('sp-appearance')||'system';"
            "if(p!=='light'&&p!=='dark'&&p!=='system')p='system';"
            "var sys=window.matchMedia&&window.matchMedia('(prefers-color-scheme: light)').matches?'light':'dark';"
            "var r=localStorage.getItem('sp-night')==='1'?'night':(p==='system'?sys:p);"
            "var el=document.documentElement;el.dataset.appearance=p;el.dataset.theme=r;"
            "el.classList.toggle('light-mode',r==='light');el.classList.toggle('dark-mode',r==='dark');"
            "el.style.colorScheme=r==='light'?'light':'dark';}catch(e){}</script></head>",
            1,
        )
    if desktop and 'id="starparty-desktop"' not in html:
        host_marker = '<meta name="starparty-local-host" content="1">' if local_host else ""
        html = html.replace("</head>", DESKTOP_STYLE + host_marker + "</head>", 1)
    # Any browser on a host-mode server (phones, guests on the LAN) must know signup is disabled there.
    if os.environ.get("HOST_MODE") == "1" and 'name="starparty-host-mode"' not in html:
        html = html.replace("</head>", '<meta name="starparty-host-mode" content="1"></head>', 1)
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


class _DesktopFieldsRoute(Route):
    """Keep the public Fields template and use the SPA for the desktop view."""

    def matches(self, scope):
        match, child_scope = super().matches(scope)
        if match is not Match.NONE and Headers(scope=scope).get("x-starparty-desktop") != "1":
            return Match.NONE, {}
        return match, child_scope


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

    app.router.routes.append(_DesktopFieldsRoute("/fields", spa, methods=["GET"], include_in_schema=False))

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
