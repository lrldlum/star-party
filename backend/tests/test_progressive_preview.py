"""Fast compressed live preview and on-demand full-resolution tiles."""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.engine import progressive
from app.engine.outputs import write_preview_png
from app.engine.progressive import (
    FAST_PREVIEW_MAX_BYTES,
    FAST_PREVIEW_MAX_EDGE,
    FAST_PREVIEW_NAME,
    max_zoom_for,
    render_tile,
    tile_bounds_ok,
    tile_etag,
    write_fast_preview,
)
from app.engine_routes import live_preview_token, router, stacks_root
from test_stack_api import H, _upload, client  # noqa: F401  (pytest fixture)
from engine_helpers import justin_rig, write_lights


def _night_sky(h=900, w=1200) -> np.ndarray:
    rng = np.random.default_rng(3)
    img = np.full((h, w, 3), 0.08, dtype=np.float32)
    img += rng.normal(0, 0.01, img.shape).astype(np.float32)
    for _ in range(40):
        y, x = int(rng.integers(0, h)), int(rng.integers(0, w))
        img[max(0, y - 1):y + 2, max(0, x - 1):x + 2] = 0.9
    return np.clip(img, 0, 1)


def test_fast_preview_is_small_and_uses_atomic_replace(tmp_path, monkeypatch):
    from app.engine import outputs

    calls = []
    real = outputs.atomic_replace

    def wrapped(src, dst, **kw):
        calls.append((str(src), str(dst)))
        return real(src, dst, **kw)

    monkeypatch.setattr(outputs, "atomic_replace", wrapped)
    monkeypatch.setattr(progressive, "atomic_replace", wrapped)
    dest = tmp_path / FAST_PREVIEW_NAME
    write_fast_preview(dest, _night_sky())
    assert dest.is_file()
    assert dest.stat().st_size <= FAST_PREVIEW_MAX_BYTES
    with Image.open(dest) as im:
        assert max(im.size) <= FAST_PREVIEW_MAX_EDGE
        assert min(im.size) >= 1
    assert calls, "fast preview publish must go through atomic_replace"
    assert any(Path(dst).name == FAST_PREVIEW_NAME for _, dst in calls)


def test_write_preview_publishes_fast_file_ahead_of_png(tmp_path, monkeypatch):
    from app.engine.session import StackSession

    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    root = tmp_path / "stacks" / "abcd1234ef56"
    (root / "outputs").mkdir(parents=True)
    session = StackSession.__new__(StackSession)
    session.root = root
    session.m = {"version": 1, "stretch": {}, "live": {}}
    session._lock = __import__("threading").RLock()
    session.on_preview = None
    order = []
    real_fast = progressive.write_fast_preview
    real_png = __import__("app.engine.session", fromlist=["write_preview_png"]).write_preview_png

    def fast(path, display):
        order.append("fast")
        return real_fast(path, display)

    def png(path, display, max_edge=1600):
        order.append("png")
        assert (root / "outputs" / FAST_PREVIEW_NAME).is_file()
        return real_png(path, display, max_edge=max_edge)

    monkeypatch.setattr("app.engine.session.write_fast_preview", fast)
    monkeypatch.setattr("app.engine.session.write_preview_png", png)
    monkeypatch.setattr(session, "_sweep_tmp", lambda: None)
    monkeypatch.setattr(session, "_save_stf", lambda *a, **k: None)
    monkeypatch.setattr(session, "_locked", lambda: __import__("contextlib").nullcontext())
    StackSession.write_preview(session, _night_sky(120, 160))
    assert order[:2] == ["fast", "png"]
    assert (root / "outputs" / FAST_PREVIEW_NAME).is_file()
    assert (root / "outputs" / "preview.png").is_file()


def _client(tmp_path, monkeypatch):
    monkeypatch.setenv("STACK_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    from app import engine_routes
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_fast_preview_endpoint_and_legacy_preview_stay_compatible(tmp_path, monkeypatch):
    client_app = _client(tmp_path, monkeypatch)
    stack_id = "abcd1234ef56"
    out = stacks_root() / stack_id / "outputs"
    out.mkdir(parents=True)
    write_preview_png(out / "preview.png", _night_sky(200, 300))
    write_fast_preview(out / FAST_PREVIEW_NAME, _night_sky(200, 300))
    token = live_preview_token(stack_id)
    fast = client_app.get(f"/api/stacks/{stack_id}/live/preview-fast.webp?v=1&t={token}")
    assert fast.status_code == 200
    assert fast.headers["content-type"] in ("image/webp", "image/jpeg")
    assert len(fast.content) <= FAST_PREVIEW_MAX_BYTES
    assert "immutable" in fast.headers.get("cache-control", "")
    legacy = client_app.get(f"/api/stacks/{stack_id}/live/preview.jpg?v=1&t={token}")
    assert legacy.status_code == 200 and legacy.headers["content-type"] == "image/jpeg"
    assert client_app.get(f"/api/stacks/{stack_id}/live/preview-fast.webp?t=bad").status_code == 404
    assert client_app.get(f"/api/stacks/{stack_id}/live/preview.jpg").status_code == 404


def test_tile_slicing_bounds_etag_cache_and_revision(tmp_path, monkeypatch):
    client_app = _client(tmp_path, monkeypatch)
    stack_id = "abcd1234ef56"
    out = stacks_root() / stack_id / "outputs"
    out.mkdir(parents=True)
    write_preview_png(out / "preview.png", _night_sky(300, 500))
    token = live_preview_token(stack_id)
    size = (500, 300)
    mz = max_zoom_for(*size)
    ok = client_app.get(f"/api/stacks/{stack_id}/tiles/{mz}/0/0?t={token}&v=1")
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/jpeg"
    assert ok.headers.get("etag")
    assert "immutable" in ok.headers.get("cache-control", "")
    with Image.open(io.BytesIO(ok.content)) as im:
        assert im.size == (256, 256)
    etag = ok.headers["etag"]
    cached = client_app.get(
        f"/api/stacks/{stack_id}/tiles/{mz}/0/0?t={token}&v=1",
        headers={"If-None-Match": etag},
    )
    assert cached.status_code == 304
    assert client_app.get(f"/api/stacks/{stack_id}/tiles/{mz}/99/0?t={token}").status_code == 404
    assert client_app.get(f"/api/stacks/{stack_id}/tiles/{mz + 3}/0/0?t={token}").status_code == 404
    assert client_app.get(f"/api/stacks/{stack_id}/tiles/{mz}/0/0?t=nope").status_code == 404
    assert not tile_bounds_ok(500, 300, mz, 99, 0)
    data, tile_tag, rev = render_tile(stacks_root() / stack_id, mz, 0, 0)
    assert data and tile_tag == tile_etag(rev, mz, 0, 0)

    write_preview_png(out / "preview.png", _night_sky(300, 500) * 0.5)
    stale = client_app.get(f"/api/stacks/{stack_id}/tiles/{mz}/0/0?t={token}&r={rev}")
    assert stale.status_code == 404
    fresh = client_app.get(f"/api/stacks/{stack_id}/tiles/{mz}/0/0?t={token}")
    assert fresh.status_code == 200
    assert fresh.headers["etag"] != etag


def test_live_stack_payload_exposes_progressive_url_and_tiles(client, tmp_path):
    from app import party_logic

    created = client.post("/api/stacks", json={"name": "M42 tiles", "party_id": 91}, headers=H("justin")).json()
    sid = created["id"]
    lights = write_lights(tmp_path / "live", justin_rig(), 1)
    rec = _upload(client, sid, "justin", lights[0]).json()
    assert rec["sub"]["status"] == "accepted"
    summary = party_logic._engine_stack_payload(91)
    assert summary["preview_url"] and "/live/preview.jpg?" in summary["preview_url"]
    assert summary["progressive_preview_url"] and "/live/preview-fast.webp?" in summary["progressive_preview_url"]
    tiles = summary["tiles"]
    assert tiles and tiles["tile_size"] == 256 and tiles["width"] > 0 and tiles["max_zoom"] >= 0
    assert "{z}" in tiles["url_template"] and tiles["revision"]
    fast = client.get(summary["progressive_preview_url"])
    assert fast.status_code == 200
    assert len(fast.content) <= FAST_PREVIEW_MAX_BYTES
    status = client.get(f"/api/stacks/{sid}", headers=H("justin")).json()
    assert status["progressive_preview_url"]
    assert status["tiles"]["url_template"]
    legacy = client.get(summary["preview_url"])
    assert legacy.status_code == 200
