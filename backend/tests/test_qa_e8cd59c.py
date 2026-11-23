"""QA e8cd59c server fixes: a cancelled/replaced copy job's streams and uploads are refused (409) and its half-sent
streams dropped (P1-A); upload_id kept up to 128 chars (P3)."""

from __future__ import annotations

from app import engine_routes
from engine_helpers import justin_rig, write_lights
from test_ingest_async import client  # noqa: F401  (fixture)
from test_stack_api import H


def _stack(client):  # noqa: F811
    return client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]


def test_cancelled_job_streams_get_409_and_are_dropped_other_jobs_unaffected(client, tmp_path):  # noqa: F811
    sid = _stack(client)
    a, b = write_lights(tmp_path / "l", justin_rig(), 2)
    data_a = a.read_bytes()
    start = lambda p, job: client.post(f"/api/stacks/{sid}/subs/stream", headers=H("justin"), json={  # noqa: E731
        "upload_id": "x" * 110 + p.name, "filename": p.name, "size": p.stat().st_size, "rig": "asiair", "job_id": job})
    r = start(a, "job-old")
    tok = r.json()["token"]
    url = f"/api/stacks/{sid}/subs/stream/{tok}"
    half = len(data_a) // 2
    assert client.put(url, content=data_a[:half], headers={**H("justin"), "Upload-Offset": "0"}).status_code == 200
    # Replace on the phone: the old job is cancelled on the server
    c = client.post(f"/api/stacks/{sid}/jobs/job-old/cancel", json={"reason": "replaced"}, headers=H("justin"))
    assert c.status_code == 200 and c.json()["streams_dropped"] == 1
    assert client.put(url, content=data_a[half:], headers={**H("justin"), "Upload-Offset": str(half)}).status_code in (404, 409)
    assert client.post(f"{url}/complete", headers=H("justin")).status_code in (404, 409)
    assert start(a, "job-old").status_code == 409
    with open(a, "rb") as fh:  # plain multipart from the old job too
        assert client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair", "job_id": "job-old"},
                           files={"file": (a.name, fh, "application/fits")}, headers=H("justin")).status_code == 409
    # the new job streams and lands normally; its upload_id is kept whole (128)
    r2 = start(b, "job-new")
    tok2 = r2.json()["token"]
    url2 = f"/api/stacks/{sid}/subs/stream/{tok2}"
    assert client.put(url2, content=b.read_bytes(), headers={**H("justin"), "Upload-Offset": "0"}).status_code == 200
    done = client.post(f"{url2}/complete", headers=H("justin"))
    assert done.status_code in (200, 202), done.text
    engine_routes.wait_ingest()
    subs = engine_routes._open(sid).m["subs"].values()
    assert [x["filename"] for x in subs] == [b.name]
    assert [x["upload_id"] for x in subs] == [("x" * 110 + b.name)[:128]]
    engine_routes.wait_integrations()


def test_cancel_is_per_member_and_validates_the_id(client):  # noqa: F811
    sid = _stack(client)
    assert client.post(f"/api/stacks/{sid}/jobs/bad id!/cancel", headers=H("justin")).status_code in (404, 422)
    assert client.post(f"/api/stacks/{sid}/jobs/job-1/cancel", headers=H("justin")).status_code == 200
    assert engine_routes._job_cancelled(sid, "justin", "job-1") or any(
        engine_routes._job_cancelled(sid, k, "job-1") for k in ("1", "justin"))
    assert not engine_routes._job_cancelled(sid, "someone-else", "job-1")


def _jpeg_stats(content: bytes, size=None):
    import io

    import numpy as np
    from PIL import Image
    im = Image.open(io.BytesIO(content)).convert("RGB")
    if size:
        im = im.resize(size, Image.BOX)
    a = np.asarray(im).astype(float)
    h, w = a.shape[:2]
    c = a[h // 4: 3 * h // 4, w // 4: 3 * w // 4]
    return np.median(c.reshape(-1, 3), axis=0), float((a == 0).any(axis=2).mean())


def test_full_jpg_has_the_live_previews_exact_look(client, tmp_path, monkeypatch):  # noqa: F811
    """P2-E: full.jpg was darker (sky 40 vs 56) with a magenta cast; now the preview's exact stretch is reused."""
    import numpy as np
    monkeypatch.setattr(engine_routes, "ASYNC_INGEST", True)
    sid = _stack(client)
    from test_ingest_async import _post
    for p in write_lights(tmp_path / "e", justin_rig(), 4):
        _post(client, sid, p)
    engine_routes.wait_ingest()
    engine_routes.wait_integrations()
    s = engine_routes._open(sid)
    # the Live view as the party sees it right now
    s.write_preview(np.load(s.root / "outputs" / "master_linear.npy"))
    tok = engine_routes.live_preview_token(sid)
    pv = client.get(f"/api/stacks/{sid}/live/preview.jpg?t={tok}")
    full = client.get(f"/api/stacks/{sid}/live/full.jpg?t={tok}")
    assert pv.status_code == 200 and full.status_code == 200
    from PIL import Image
    import io
    w, h = Image.open(io.BytesIO(pv.content)).size
    sky_p, _ = _jpeg_stats(pv.content)
    sky_f, zero_f = _jpeg_stats(full.content, (w, h))
    assert np.abs(sky_p - sky_f).max() <= 4, (sky_p, sky_f)  # same sky level per channel (was 56 vs 40)
    cast_p, cast_f = np.ptp(sky_p), np.ptp(sky_f)
    assert cast_f <= cast_p + 3, (sky_p, sky_f)  # no new colour cast (was magenta 5-6)
    assert zero_f <= 0.01, zero_f  # soft black point: no zeroed-channel speckle at 1:1 (was 5.7 %)


def test_old_parties_get_the_current_live_look_once_at_startup(client, tmp_path, monkeypatch):  # noqa: F811
    """P2-F: an existing party kept the old unstretched Live JPEG until a new sub; now it is re-rendered (new version)."""
    from app import party_hub
    sent = []
    monkeypatch.setattr(party_hub.hub, "publish", lambda pid, payload: sent.append(payload))
    sid = _stack(client)
    from test_ingest_async import _post
    for p in write_lights(tmp_path / "o", justin_rig(), 2):
        _post(client, sid, p)
    engine_routes.wait_ingest()
    engine_routes.wait_integrations()
    s = engine_routes._open(sid)
    with s._locked():
        s.m["party_id"] = 9
    (s.root / "outputs" / "live_stf.npz").unlink(missing_ok=True)  # rendered by the old stretch
    v0 = engine_routes._open(sid).m["version"]
    assert engine_routes._open(sid).live_look_outdated()
    assert engine_routes.refresh_live_looks() >= 1
    s2 = engine_routes._open(sid)
    assert s2.m["version"] == v0 + 1 and not s2.live_look_outdated()
    assert s2.m["last_render"]["version"] == v0 + 1  # new preview URL, so phones fetch it
    assert any(x.get("preview") and x.get("stack_id") == sid for x in sent)
    assert engine_routes.refresh_live_looks() == 0  # once


def test_invalid_bayer_pattern_is_refused_with_422(client, tmp_path):  # noqa: F811 (QA e8cd59c P3)
    sid = _stack(client)
    (a,) = write_lights(tmp_path / "l", justin_rig(), 1)
    raw = a.read_bytes()
    i = raw.find(b"BAYERPAT=")
    assert i >= 0
    bad = raw[:i] + b"BAYERPAT= 'XYZW    '".ljust(80) + raw[i + 80:]
    r = client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair"},
                    files={"file": ("bad.fits", bad, "application/fits")}, headers=H("justin"))
    assert r.status_code == 422 and "Bayer" in r.text
    with open(a, "rb") as fh:
        ok = client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair"},
                         files={"file": (a.name, fh, "application/fits")}, headers=H("justin"))
    assert ok.status_code in (200, 202), ok.text
    engine_routes.wait_ingest()
    engine_routes.wait_integrations()
