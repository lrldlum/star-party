"""QA 263bb4b server fixes: full.jpg black floor (P3); late-light provisional quick look (P2-1); calibration masters
reused from the member's earlier stacks (P2-2a)."""

from __future__ import annotations

import io

import numpy as np

from app import engine_routes
from engine_helpers import justin_rig, write_lights
from test_ingest_async import client  # noqa: F401  (fixture)
from test_stack_api import H


def _stack(client):  # noqa: F811
    return client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]


def test_full_jpg_has_no_zeroed_channels_at_1to1_and_a_neutral_black(client, tmp_path, monkeypatch):  # noqa: F811
    """P3: 3.1 % of full.jpg's pixels had a channel at 0 at 1:1 (soft toe too hard) and a cast of 5."""
    from PIL import Image
    monkeypatch.setattr(engine_routes, "ASYNC_INGEST", True)
    sid = _stack(client)
    from test_ingest_async import _post
    for p in write_lights(tmp_path / "e", justin_rig(), 4):
        _post(client, sid, p)
    engine_routes.wait_ingest()
    engine_routes.wait_integrations()
    s = engine_routes._open(sid)
    s.write_preview(np.load(s.root / "outputs" / "master_linear.npy"))
    tok = engine_routes.live_preview_token(sid)
    full = client.get(f"/api/stacks/{sid}/live/full.jpg?t={tok}")
    assert full.status_code == 200
    a = np.asarray(Image.open(io.BytesIO(full.content)).convert("RGB")).astype(int)
    zero = float((a.min(axis=2) == 0).mean())
    # The display itself has no channel below the floor; what is left after JPEG is ringing next to stars
    # (synthetic field: 0.079 % without the floor, 0.039 % with it).
    assert zero <= 0.0005, f"{zero:.4%} of 1:1 pixels have a channel at 0"
    sky = [float(np.median(a[..., c])) for c in range(3)]
    assert max(sky) - min(sky) <= 3, sky  # neutral sky at 1:1 (QA saw a cast of 5)


def test_black_floor_is_common_and_small():
    from app.engine.stretch import FULL_BLACK_FLOOR, black_floor
    d = np.zeros((4, 4, 3), np.float32)
    d[..., 1] = 0.25
    d[0, 0] = 1.0
    black_floor(d)
    assert np.allclose(d[1, 1, [0, 2]], FULL_BLACK_FLOOR)
    assert np.isclose(d[0, 0, 0], 1.0)
    assert 2 / 255 <= FULL_BLACK_FLOOR <= 3 / 255


def _reduced(src, dst, k=2):
    """Python twin of the phone's reducedFits: every k-th 2x2 Bayer block, same header (NAXIS1/2 rewritten)."""
    from astropy.io import fits
    with fits.open(src) as h:
        d, hdr = h[0].data, h[0].header.copy()
    rows = [r for r in range(0, d.shape[0] - 1, 2 * k)]
    cols = [c for c in range(0, d.shape[1] - 1, 2 * k)]
    out = np.stack([np.concatenate([d[r:r + 2, c:c + 2] for c in cols], axis=1) for r in rows]).reshape(len(rows) * 2, len(cols) * 2)
    fits.writeto(dst, out.astype(d.dtype), hdr, overwrite=True)
    return dst


def test_late_light_quick_look_moves_the_live_view_provisionally(client, tmp_path, monkeypatch):  # noqa: F811
    """P2-1: a light found during calibration on a slow link: its reduced frame moves the Live view at once
    (new version, pushed), is never stored as a sub, and the light's real Live view replaces it."""
    from app import party_hub  # noqa: F401
    monkeypatch.setattr(engine_routes, "ASYNC_INGEST", True)
    sid = _stack(client)
    from test_ingest_async import _post
    lights = write_lights(tmp_path / "e", justin_rig(), 5)
    for p in lights[:4]:
        _post(client, sid, p)
    engine_routes.wait_ingest()
    s = engine_routes._open(sid)
    v0, n0 = s.m["version"], len(s.m["subs"])
    red = _reduced(lights[4], tmp_path / "late.fits")
    r = client.post(f"/api/stacks/{sid}/quick_preview?late=1&filename={lights[4].name}", content=red.read_bytes(),
                    headers={**H("justin"), "Content-Type": "application/fits"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["used"] is True, body
    info = body["late_quick_look"]
    assert info["subs"] == 5 and info["version"] == v0 + 1
    s = engine_routes._open(sid)
    assert len(s.m["subs"]) == n0, "provisional: not a sub"
    assert s.m["last_render"]["version"] == v0 + 1
    # the full light lands: a real Live view (newer version) from real subs only
    _post(client, sid, lights[4])
    engine_routes.wait_ingest()
    s = engine_routes._open(sid)
    assert s.m["version"] > v0 + 1 and s.m["live_preview"]["subs"] == 5
    # once the light is here, its quick look is refused
    r2 = client.post(f"/api/stacks/{sid}/quick_preview?late=1&filename={lights[4].name}", content=red.read_bytes(),
                     headers={**H("justin"), "Content-Type": "application/fits"})
    assert r2.json()["used"] is False


def test_late_quick_look_before_any_light_is_the_first_look(client, tmp_path):  # noqa: F811
    sid = _stack(client)
    lights = write_lights(tmp_path / "f", justin_rig(), 1)
    red = _reduced(lights[0], tmp_path / "first.fits")
    r = client.post(f"/api/stacks/{sid}/quick_preview?late=1&filename=x.fit", content=red.read_bytes(),
                    headers={**H("justin"), "Content-Type": "application/fits"})
    assert r.status_code == 200 and r.json()["used"] is True and "quick_preview" in r.json()
