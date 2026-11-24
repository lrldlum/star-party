"""Unified Expo Web served by FastAPI (Nov 23 2026) + QA P3a stale temp sweep."""

from __future__ import annotations

import os
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import webapp
from app.engine.outputs import sweep_stale_tmp


def _fake_export(tmp_path):
    root = tmp_path / "webapp"
    (root / "_expo" / "static" / "js" / "web").mkdir(parents=True)
    (root / "assets" / "assets" / "v5").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><html><head><title>Star Party</title></head><body><div id=\"root\"></div></body></html>")
    (root / "_expo" / "static" / "js" / "web" / "entry-abc.js").write_text("console.log(1)")
    (root / "assets" / "assets" / "v5" / "bg.webp").write_bytes(b"RIFF....WEBP")
    return root


def test_spa_routes_marker_assets_and_legacy_redirects(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp, "WEBAPP_DIR", _fake_export(tmp_path))
    webapp._cache.clear()
    app = FastAPI()

    @app.get("/api/health")
    def health():
        return {"ok": True}

    assert webapp.register_spa(app) is True
    c = TestClient(app)
    for path in ["/", "/login", "/signup", "/party", "/party/45", "/party/join", "/party/vote", "/sky", "/master", "/library",
                 "/asiair", "/asiair/transfer", "/profile", "/profile/rig", "/tonight", "/capture"]:
        r = c.get(path)
        assert r.status_code == 200, path
        assert '<meta name="starparty-api" content="same-origin">' in r.text, path
        assert "window.__STARPARTY_SAME_ORIGIN__=true" in r.text
        assert r.headers["cache-control"] == "no-cache"
    js = c.get("/_expo/static/js/web/entry-abc.js")
    assert js.status_code == 200 and "immutable" in js.headers["cache-control"]
    assert c.get("/assets/assets/v5/bg.webp").status_code == 200
    assert c.get("/api/health").json() == {"ok": True}
    for legacy, dest in [("/room/45", "/party/45"), ("/history", "/party"), ("/parties", "/party"), ("/room/7?profile=guest", "/party/7?profile=guest")]:
        r = c.get(legacy, follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == dest


def test_no_export_keeps_legacy_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp, "WEBAPP_DIR", tmp_path / "missing")
    assert webapp.register_spa(FastAPI()) is False


def test_real_app_serves_the_export_when_present():
    from app.main import app, SPA_SERVED

    c = TestClient(app)
    if not SPA_SERVED:
        return  # dev checkout without an export: legacy templates (covered elsewhere)
    r = c.get("/party/45")
    assert r.status_code == 200 and "starparty-api" in r.text and "/_expo/static/js/web/" in r.text
    assert c.get("/static/app.css").status_code in (200, 404)  # /static stays a plain mount
    from starlette.routing import Match

    def owner(kind: str, path: str):
        scope = {"type": kind, "path": path, "method": "GET", "root_path": "", "headers": [], "query_string": b""}
        for route in app.router.routes:
            match, _ = route.matches(scope)
            if match == Match.FULL:
                return route
        return None

    # API, websocket, health and /static are untouched by the SPA routes (they still resolve to their own handlers).
    for kind, path in (("http", "/api/health"), ("http", "/api/parties/45"), ("websocket", "/ws/parties/45"), ("http", "/static/site.css")):
        r = owner(kind, path)
        assert r is not None, path
        assert getattr(r, "endpoint", None) is None or getattr(r.endpoint, "__name__", "") != "spa", path
    assert getattr(owner("http", "/party/45").endpoint, "__name__", "") == "spa"


def test_sweep_stale_tmp_previews(tmp_path):
    out = tmp_path / "outputs"
    (out / "channels" / "L").mkdir(parents=True)
    old = [out / ".preview.png.123.abcd1234.tmp", out / ".preview.jpg.9.ff.tmp", out / "channels" / "L" / "preview.tmp.npy"]
    fresh = out / ".preview.png.124.beef.tmp"
    keep = out / "preview.png"
    for f in old + [fresh, keep]:
        f.write_bytes(b"x")
    past = time.time() - 3600
    for f in old + [keep]:
        os.utime(f, (past, past))
    removed = sweep_stale_tmp(out)
    assert sorted(removed) == sorted(old)
    assert fresh.exists(), "a write in flight is never touched"
    assert keep.exists()
    assert sweep_stale_tmp(tmp_path / "nope") == []
