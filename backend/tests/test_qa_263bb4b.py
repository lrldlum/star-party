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
    lows = [np.percentile(a[..., c], 0.1) for c in range(3)]
    assert max(lows) - min(lows) <= 3, lows  # the same black level in R, G and B


def test_black_floor_is_common_and_small():
    from app.engine.stretch import FULL_BLACK_FLOOR, black_floor
    d = np.zeros((4, 4, 3), np.float32)
    d[..., 1] = 0.25
    d[0, 0] = 1.0
    black_floor(d)
    assert np.allclose(d[1, 1, [0, 2]], FULL_BLACK_FLOOR)
    assert np.isclose(d[0, 0, 0], 1.0)
    assert 2 / 255 <= FULL_BLACK_FLOOR <= 3 / 255
