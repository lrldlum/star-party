"""QA ec77050 server fixes: ingest separated from the Live view (parallel ingest, one Live thread folding running
sums, one preview version per accepted light), failed ingest kept under failed/ and retryable by sha256, non-FITS
refused with 415, upload_id kept on the final sub record."""

from __future__ import annotations

import threading

import numpy as np

from app import engine_routes
from app.engine import session as session_mod
from engine_helpers import justin_rig, write_calibration, write_lights
from test_ingest_async import _post, client  # noqa: F401  (fixture)
from test_stack_api import H


def _new(client):  # noqa: F811
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    s = engine_routes._open(sid)
    with s._locked():
        s.m["party_id"] = 77
    return sid


def test_one_live_version_per_accepted_light_and_running_sums_beyond_exact(client, tmp_path, monkeypatch):  # noqa: F811
    from app import party_hub
    sent = []
    monkeypatch.setattr(party_hub.hub, "publish", lambda pid, payload: sent.append(payload))
    monkeypatch.setattr(session_mod, "LIVE_EXACT_MAX", 2)
    sid = _new(client)
    lights = write_lights(tmp_path / "l", justin_rig(), 6)
    for p in lights:  # all at once: ingest runs in parallel, the Live thread renders each one
        assert _post(client, sid, p, upload_id=p.name).status_code == 202
    engine_routes.wait_ingest()
    s = engine_routes._open(sid)
    accepted = [x for x in s.m["subs"].values() if x["status"] == "accepted"]
    assert len(accepted) == 6
    previews = [x for x in sent if x.get("type") == "stack" and x.get("preview")]
    assert len(previews) == 6, previews  # P1-3: one Live version per accepted light, never coalesced
    assert len({x["version"] for x in previews}) == 6
    lp = s.m["live_preview"]
    assert lp["subs"] == 6 and lp["mode"].startswith("running")
    # P3-3: the phone's upload_id is on the final record
    assert sorted(x["upload_id"] for x in accepted) == sorted(p.name for p in lights)
    # the reference was set once (first light alone), every other light registered against it
    assert sum(1 for x in accepted if (x.get("transform") or {}).get("scale") is not None) == 6
    engine_routes.wait_integrations()


def test_running_live_view_matches_a_mean_and_rebuilds_when_a_light_changes(client, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(session_mod, "LIVE_EXACT_MAX", 0)
    sid = _new(client)
    for p in write_lights(tmp_path / "m", justin_rig(), 3):
        _post(client, sid, p)
    engine_routes.wait_ingest()
    s = engine_routes._open(sid)
    ids = s.accepted_ids(s.primary_channel())
    st, have, mode = s._live_running(s.primary_channel(), ids)
    assert have == ids and mode == "fold" and st.count == 3
    # a recalibrated light (its frame rewritten) makes the sums rebuild, not fold stale data
    big = s.root / "cache" / f"{ids[0]}.npy"
    np.save(big, np.load(big) * 1.0)
    st2, _, mode2 = engine_routes._open(sid)._live_running(s.primary_channel(), ids)
    assert mode2 == "rebuild" and st2.count == 3
    engine_routes.wait_integrations()


def test_failed_ingest_keeps_the_files_marks_the_sub_and_a_retry_processes_it(client, tmp_path, monkeypatch):  # noqa: F811
    sid = _new(client)
    light = write_lights(tmp_path / "f", justin_rig(), 1)[0]
    real = session_mod.StackSession.add_sub
    boom = {"n": 1}

    def flaky(self, *a, **k):
        if boom["n"]:
            boom["n"] -= 1
            raise MemoryError("out of memory while registering")
        return real(self, *a, **k)
    monkeypatch.setattr(session_mod.StackSession, "add_sub", flaky)
    r = _post(client, sid, light, upload_id="u-1")
    assert r.status_code == 202
    digest = r.json()["sub"]["sha256"]
    engine_routes.wait_ingest()
    s = engine_routes._open(sid)
    failed = [x for x in s.m["subs"].values() if x["status"] == "failed"]
    assert len(failed) == 1 and failed[0]["ingest_error"] and "processing error" in failed[0]["reason"]
    assert failed[0]["upload_id"] == "u-1" and failed[0]["sha256"] == digest
    assert (s.root / "failed" / f"{digest}.fits").exists()  # P2-2: never deleted
    # the app (or the person) sends it again: processed afresh, the failed record and copy are gone
    r2 = _post(client, sid, light, upload_id="u-1")
    assert r2.status_code == 202 and r2.json()["sub"]["status"] == "processing"
    engine_routes.wait_ingest()
    s = engine_routes._open(sid)
    assert [x["status"] for x in s.m["subs"].values()] == ["accepted"]
    assert not (s.root / "failed" / f"{digest}.fits").exists()
    engine_routes.wait_integrations()


def test_non_fits_is_refused_with_415_for_lights_and_calibration(client, tmp_path):  # noqa: F811
    sid = _new(client)
    junk = tmp_path / "Light_001.fit"
    junk.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 10000)
    r = _post(client, sid, junk)
    assert r.status_code == 415 and "not a FITS file" in r.json()["detail"]
    with open(junk, "rb") as fh:
        r = client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair", "frame_type": "flat"},
                        files={"file": (junk.name, fh, "application/fits")}, headers=H("justin"))
    assert r.status_code == 415
    assert not list((engine_routes.stacks_root() / sid / "incoming").glob("*.fits"))


def test_stack_lock_shared_for_ingest_exclusive_for_background():
    lk = engine_routes._StackLock()
    with lk.shared(), lk.shared():  # two lights side by side
        assert not lk.acquire(blocking=False)  # a master rebuild waits
    got = []
    with lk:
        t = threading.Thread(target=lambda: (lk.shared().__enter__(), got.append(1)))
        t.start(); t.join(0.2)
        assert not got  # a light waits for the (preemptible) writer
    t.join(2)
    assert got


def test_processing_count_does_not_double_count_a_light_waiting_for_its_live_view(client, tmp_path, monkeypatch):  # noqa: F811
    sid = _new(client)
    gate = threading.Event()
    real = engine_routes._live_worker
    monkeypatch.setattr(engine_routes, "_live_worker", lambda stack_id: (gate.wait(10), real(stack_id)))
    light = write_lights(tmp_path / "p", justin_rig(), 1)[0]
    _post(client, sid, light)
    import time
    end = time.time() + 30
    while time.time() < end and not engine_routes._open(sid).m["subs"]:
        time.sleep(0.05)
    assert engine_routes._open(sid).m["subs"]  # stored as a sub, Live view still to come
    assert engine_routes.processing_count(sid) == 0
    gate.set()
    engine_routes.wait_ingest()
    engine_routes.wait_integrations()


def _reduced(src, dst, k=8):
    """What the phone sends for P2-1: every k-th Bayer 2x2 block of the light (pattern kept), header otherwise as is."""
    from astropy.io import fits
    with fits.open(src) as h:
        data, hdr = h[0].data, h[0].header.copy()
    keep_r = np.concatenate([[r, r + 1] for r in range(0, data.shape[0] - 1, 2 * k)])
    keep_c = np.concatenate([[c, c + 1] for c in range(0, data.shape[1] - 1, 2 * k)])
    fits.PrimaryHDU(data[np.ix_(keep_r, keep_c)], header=hdr).writeto(dst, overwrite=True)
    return dst


def test_quick_preview_shows_a_reduced_first_look_until_the_first_light_lands(client, tmp_path, monkeypatch):  # noqa: F811
    from app import party_hub
    sent = []
    monkeypatch.setattr(party_hub.hub, "publish", lambda pid, payload: sent.append(payload))
    sid = _new(client)
    light = write_lights(tmp_path / "q", justin_rig(), 1)[0]
    small = _reduced(light, tmp_path / "quick.fits")
    assert small.stat().st_size < light.stat().st_size / 20
    r = client.post(f"/api/stacks/{sid}/quick_preview", files={"file": ("quick.fits", small.read_bytes())},
                    headers=H("justin"))
    assert r.status_code == 200 and r.json()["used"] is True, r.text
    s = engine_routes._open(sid)
    assert s.m["quick_preview"]["version"] == s.m["last_render"]["version"]
    assert (s.root / "outputs" / "preview.png").exists()
    assert [x for x in sent if x.get("preview")], sent  # pushed to the room like a Live view
    assert not s.accepted_ids()  # never stacked
    # non-FITS refused; and once the first light is accepted the quick look is ignored
    assert client.post(f"/api/stacks/{sid}/quick_preview", files={"file": ("x.jpg", b"\xff\xd8" * 100)},
                       headers=H("justin")).status_code == 415
    _post(client, sid, light)
    engine_routes.wait_ingest()
    r2 = client.post(f"/api/stacks/{sid}/quick_preview", files={"file": ("quick.fits", small.read_bytes())},
                     headers=H("justin"))
    assert r2.json()["used"] is False
    assert engine_routes._open(sid).m["live_preview"]["subs"] == 1
    engine_routes.wait_integrations()
