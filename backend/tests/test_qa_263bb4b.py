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


# ---------------------------------------------------------------- P2-2a: saved masters from an earlier stack
def _cal_stack(client, tmp_path, rig, user="justin", n=3):  # noqa: F811
    from engine_helpers import write_calibration
    cal = write_calibration(tmp_path / f"cal_{user}", rig, n=n)
    sid = client.post("/api/stacks", json={}, headers=H(user)).json()["id"]
    for kind, key in (("bias", "bias"), ("dark", "darks"), ("flat", "flats")):
        files = [("files", (p.name, open(p, "rb"), "application/fits")) for p in cal[key]]
        r = client.post(f"/api/stacks/{sid}/calibration", data={"kind": kind, "rig": "asiair"}, files=files, headers=H(user))
        assert r.status_code == 200, r.text
    return sid


def _header(path, **cards):
    from astropy.io import fits
    if cards:
        with fits.open(path, mode="update") as h:
            for k, v in cards.items():
                h[0].header[k] = v
    with fits.open(path) as h:
        return h[0].header.tostring()


def _reuse(client, sid, header, user="justin", kinds=("bias", "dark", "flat")):  # noqa: F811
    r = client.post(f"/api/stacks/{sid}/calibration/reuse", json={"rig": "asiair", "header": header, "kinds": list(kinds)},
                    headers=H(user))
    assert r.status_code == 200, r.text
    return r.json()


def test_matching_saved_masters_calibrate_the_first_light(client, tmp_path):  # noqa: F811
    rig = justin_rig()
    _cal_stack(client, tmp_path, rig)
    sid = _stack(client)
    light = write_lights(tmp_path / "l", rig, 1)[0]
    got = _reuse(client, sid, _header(light))
    assert got["reused"] == ["bias", "dark", "flat"], got
    assert got["from"]["dark"]["temp"] == -10.0 and got["from"]["dark"]["frames"] == 3
    from test_ingest_async import _post
    assert _post(client, sid, light).status_code in (200, 202)
    engine_routes.wait_ingest()
    (rec,) = engine_routes._open(sid).m["subs"].values()
    assert rec["status"] == "accepted" and rec["calibrated"] == ["bias", "dark", "flat"]  # from the very first light
    notes = engine_routes._open(sid).calibration_state()["masters"]["justin"]["asiair"]["notes"]
    assert any(n.startswith("saved master dark (3 frames, -10 C, 60s)") for n in notes), notes


def test_saved_masters_need_a_close_match(client, tmp_path):  # noqa: F811
    rig = justin_rig()
    _cal_stack(client, tmp_path, rig)
    sid = _stack(client)
    warm = write_lights(tmp_path / "w", rig, 1)[0]
    got = _reuse(client, sid, _header(warm, **{"CCD-TEMP": -7.5}))  # 2.5 C warmer: no darks, no bias
    assert got["reused"] == ["flat"] and got["no_match"] == {"bias": "sensor -10 C vs -7.5 C", "dark": "sensor -10 C vs -7.5 C"}
    sid2 = _stack(client)
    ok = _reuse(client, sid2, _header(write_lights(tmp_path / "t", rig, 1)[0], **{"CCD-TEMP": -8.2}))
    assert "dark" in ok["reused"]  # within 2 C
    sid3 = _stack(client)
    other = _reuse(client, sid3, _header(write_lights(tmp_path / "n", rig, 1)[0], **{"DATE-OBS": "2026-11-16T02:00:00.000",
                                                                                      "GAIN": 0, "EXPTIME": 120.0}))
    assert other["reused"] == [] and other["no_match"] == {
        "bias": "different gain", "dark": "different gain", "flat": "flats from another night"}, other
    sid4 = _stack(client)
    filt = _reuse(client, sid4, _header(write_lights(tmp_path / "f", rig, 1)[0], FILTER="L-eXtreme"))
    assert filt["reused"] == ["bias", "dark"] and filt["no_match"]["flat"] == "different filter"


def test_saved_masters_are_only_the_members_own(client, tmp_path):  # noqa: F811
    rig = justin_rig()
    _cal_stack(client, tmp_path, rig, user="justin")
    sid = client.post("/api/stacks", json={}, headers=H("amy")).json()["id"]
    got = _reuse(client, sid, _header(write_lights(tmp_path / "a", rig, 1)[0]), user="amy")
    assert got["reused"] == []


def test_reused_bias_stays_when_this_nights_flats_arrive(client, tmp_path):  # noqa: F811
    from engine_helpers import write_calibration
    rig = justin_rig()
    _cal_stack(client, tmp_path, rig)
    sid = _stack(client)
    light = write_lights(tmp_path / "l", rig, 1)[0]
    assert _reuse(client, sid, _header(light, FILTER="L-eXtreme"))["reused"] == ["bias", "dark"]
    flats = write_calibration(tmp_path / "tonight", rig, n=2)["flats"]
    files = [("files", (p.name, open(p, "rb"), "application/fits")) for p in flats]
    info = client.post(f"/api/stacks/{sid}/calibration", data={"kind": "flat", "rig": "asiair"}, files=files,
                       headers=H("justin")).json()
    assert info["bias"] and info["dark"] and info["flat"], info
    assert "flat bias-subtracted" in info["notes"] and any(n.startswith("saved master bias") for n in info["notes"])
    assert sorted(info["reused"]) == ["bias", "dark"]
    from app.engine.master_library import provenance
    prov = provenance(engine_routes._open(sid).root / "calib" / "justin" / "asiair")
    assert prov["flat"]["frames"] == 2 and prov["dark"]["frames"] == 3  # tonight's flats; the saved darks' record kept


def test_old_stacks_without_provenance_are_read_from_their_first_frame(client, tmp_path):  # noqa: F811
    rig = justin_rig()
    old = _cal_stack(client, tmp_path, rig)
    (engine_routes._open(old).root / "calib" / "justin" / "asiair" / "provenance.json").unlink()
    sid = _stack(client)
    assert _reuse(client, sid, _header(write_lights(tmp_path / "l", rig, 1)[0]))["reused"] == ["bias", "dark", "flat"]
