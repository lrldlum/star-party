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
MARKER = (
    '<meta name="starparty-api" content="same-origin">'
    '<script>window.__STARPARTY_SAME_ORIGIN__=true;'
    '(function(){'
    'var css="html.night::after{content:\\"\\";position:fixed;inset:0;background:#ff0000;mix-blend-mode:multiply;pointer-events:none;z-index:2147483000}";'
    'var s=document.createElement("style");s.appendChild(document.createTextNode(css));document.head.appendChild(s);'
    'function apply(){var n=null;try{n=localStorage.getItem("sp-night")}catch(e){}'
    'var h=new Date().getHours();'
    'document.documentElement.classList.toggle("night", n==="1"||(n!=="0"&&(h>=18||h<6)));}'
    'apply();'
    'document.addEventListener("keydown",function(ev){if(ev.key==="n"||ev.key==="N"){if(ev.target&&/input|textarea/i.test(ev.target.tagName))return;'
    'var on=!document.documentElement.classList.contains("night");'
    'try{localStorage.setItem("sp-night", on?"1":"0")}catch(e){}apply();}});'
    'var orig=window.fetch;window.fetch=function(input,init){'
    'var profile=false;try{profile=/(?:^|[?&])profile=/.test(location.search)||!!sessionStorage.getItem("sp_active_profile");}catch(e){}'
    'if(!profile){init=Object.assign({},init||{},{credentials:"include"});} '
    'return orig.call(this,input,init);};})();</script>'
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


def index_html() -> str:
    path = WEBAPP_DIR / "index.html"
    mtime = path.stat().st_mtime
    hit = _cache.get("index")
    if hit and hit[0] == mtime:
        return hit[1]
    raw = path.read_text(encoding="utf-8")
    html = raw.replace("</head>", MARKER + "</head>", 1) if "starparty-api" not in raw else raw
    _cache["index"] = (mtime, html)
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
        return spa_response()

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
