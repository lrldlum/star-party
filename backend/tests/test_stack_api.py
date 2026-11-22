"""HTTP API for party stacks: join, upload, leave (keep by default / opt out), stretch, outputs."""

from __future__ import annotations

import io

import numpy as np
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from PIL import Image

from app import engine_routes

from engine_helpers import friend_rig, justin_rig, write_lights


def _who(request: Request) -> dict:
    uid = request.headers.get("x-test-user")
    if not uid:
        from fastapi import HTTPException

        raise HTTPException(401, "Sign in first.")
    return {"id": uid, "name": uid.title()}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def H(user):
    return {"x-test-user": user}


def _upload(client, sid, user, path):
    with open(path, "rb") as fh:
        return client.post(f"/api/stacks/{sid}/subs", files={"file": (path.name, fh, "application/fits")}, headers=H(user))


@pytest.fixture()
def lights(tmp_path):
    return write_lights(tmp_path / "l", justin_rig(), 3), write_lights(tmp_path / "l", friend_rig(), 2)


def test_full_flow_keep_on_leave_then_opt_out(client, lights):
    a, b = lights
    assert client.post("/api/stacks", json={}).status_code == 401
    created = client.post("/api/stacks", json={"name": "M42 party", "stretch": {"target_background": 0.2}},
                          headers=H("justin")).json()
    sid = created["id"]
    assert created["stretch"]["target_background"] == 0.2
    assert _upload(client, sid, "amy", b[0]).status_code == 403  # must join first
    assert client.post(f"/api/stacks/{sid}/join", headers=H("amy")).status_code == 200
    for p in a:
        assert _upload(client, sid, "justin", p).json()["sub"]["status"] == "accepted"
    for p in b:
        assert _upload(client, sid, "amy", p).json()["sub"]["status"] == "accepted"
    status = client.get(f"/api/stacks/{sid}", headers=H("amy")).json()
    assert status["counts"]["accepted"] == 5 and set(status["outputs"]) == {"fits", "tiff16", "png16", "jpeg", "preview"}

    # Default leave keeps the subs.
    left = client.post(f"/api/stacks/{sid}/leave", headers=H("amy")).json()
    assert left["member"]["subs_on_leave"] == "kept" and left["withdrawn_subs"] == []
    assert left["status"]["counts"]["accepted"] == 5
    assert _upload(client, sid, "amy", b[0]).status_code == 409  # left members can't upload

    # Rejoin, then leave with the opt-out.
    client.post(f"/api/stacks/{sid}/join", headers=H("amy"))
    out = client.post(f"/api/stacks/{sid}/leave", json={"remove_subs": True}, headers=H("amy")).json()
    assert out["member"]["subs_on_leave"] == "withdrawn" and len(out["withdrawn_subs"]) == 2
    assert out["status"]["counts"] == {"accepted": 3, "withdrawn": 2}
    contrib = {c["member"]: c for c in client.get(f"/api/stacks/{sid}/contributions", headers=H("justin")).json()}
    assert contrib["amy"]["subs_in_stack"] == 0 and contrib["justin"]["weight_pct"] == 100.0

    # Members cannot act for someone else: leave only ever applies to the caller.
    assert client.post(f"/api/stacks/{sid}/leave", headers=H("mallory")).status_code == 403


def test_stretch_is_host_only_and_reapplied(client, lights):
    a, _ = lights
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    client.post(f"/api/stacks/{sid}/join", headers=H("amy"))
    for p in a[:2]:
        _upload(client, sid, "justin", p)
    assert client.put(f"/api/stacks/{sid}/stretch", json={"mode": "arcsinh"}, headers=H("amy")).status_code == 403
    assert client.put(f"/api/stacks/{sid}/stretch", json={"target_background": 3}, headers=H("justin")).status_code == 422
    r = client.put(f"/api/stacks/{sid}/stretch", json={"mode": "arcsinh", "linked": False}, headers=H("justin"))
    assert r.status_code == 200 and r.json()["stretch"]["mode"] == "arcsinh"
    got = client.get(f"/api/stacks/{sid}/stretch", headers=H("amy")).json()
    assert got["stretch"]["linked"] is False and got["last_render"]["report"]["params"]["mode"] == "arcsinh"
    # Any member can preview other settings without changing the stored ones.
    prev = client.post(f"/api/stacks/{sid}/stretch/preview", json={"target_background": 0.1}, headers=H("amy"))
    assert prev.status_code == 200 and prev.headers["content-type"] == "image/jpeg"
    Image.open(io.BytesIO(prev.content)).verify()
    assert client.get(f"/api/stacks/{sid}/stretch", headers=H("amy")).json()["stretch"]["target_background"] == 0.25
    for kind, ctype in (("fits", "application/fits"), ("tiff16", "image/tiff"), ("png16", "image/png"),
                        ("jpeg", "image/jpeg"), ("preview", "image/png")):
        resp = client.get(f"/api/stacks/{sid}/outputs/{kind}", headers=H("amy"))
        assert resp.status_code == 200 and resp.headers["content-type"].startswith(ctype) and len(resp.content) > 1000
    assert client.get(f"/api/stacks/{sid}/outputs/../../etc", headers=H("amy")).status_code == 404
    assert client.get("/api/stacks/..%2F..%2Fetc", headers=H("amy")).status_code == 404
    assert client.post(f"/api/stacks/{sid}/integrate", headers=H("amy")).status_code == 403
    assert client.post(f"/api/stacks/{sid}/integrate", headers=H("justin")).json()["mode"] == "full"


def test_calibration_upload(client, tmp_path):
    from engine_helpers import write_calibration

    rig = justin_rig()
    cal = write_calibration(tmp_path / "cal", rig, n=3)
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    for kind, key in (("bias", "bias"), ("dark", "darks"), ("flat", "flats")):
        files = [("files", (p.name, open(p, "rb"), "application/fits")) for p in cal[key]]
        r = client.post(f"/api/stacks/{sid}/calibration", data={"kind": kind}, files=files, headers=H("justin"))
        assert r.status_code == 200, r.text
    info = r.json()
    assert info["bias"] and info["dark"] and info["flat"]
    light = write_lights(tmp_path / "l", rig, 1)[0]
    rec = _upload(client, sid, "justin", light).json()["sub"]
    assert rec["calibrated"] == ["bias", "dark", "flat"]  # the pending rebuild ran before this light
    bad = client.post(f"/api/stacks/{sid}/calibration", data={"kind": "lights"},
                      files=[("files", ("x.fits", b"x", "application/fits"))], headers=H("justin"))
    assert bad.status_code == 422


def test_per_filter_masters_and_ha_blend_api(client, tmp_path):
    from app.engine import synth
    from engine_helpers import SKY

    osc = write_lights(tmp_path / "osc", justin_rig(), 2)
    ha_rig = justin_rig(name="mono_ha", bayer=None, response=(1.0, 0.05, 0.02), seed=31)
    ha = [synth.write_asiair_fits(tmp_path / "ha" / f"ha_{i}.fits",
                                  synth.make_light(SKY, ha_rig, 180.0, (i * 3.0, -i * 2.0), index=i), ha_rig,
                                  exptime=180.0, sky=SKY, index=i, filter_name="H-alpha") for i in range(2)]
    sid = client.post("/api/stacks", json={"name": "M42"}, headers=H("justin")).json()["id"]
    client.post(f"/api/stacks/{sid}/join", headers=H("amy"))
    for p in osc:
        _upload(client, sid, "justin", p)
    assert client.post(f"/api/stacks/{sid}/blend", json={"target": "R"}, headers=H("amy")).status_code == 409
    for p in ha:
        assert _upload(client, sid, "amy", p).json()["sub"]["channel"] == "Ha"
    m = client.get(f"/api/stacks/{sid}/masters", headers=H("amy")).json()
    tabs = {r["channel"]: r for r in m["masters"]}
    assert m["primary"] == "color" and tabs["color"]["subs"] == 2 and tabs["Ha"]["subs"] == 2
    assert tabs["SII"]["empty"]
    assert client.get(f"/api/stacks/{sid}/masters/Ha/preview", headers=H("amy")).headers["content-type"] == "image/jpeg"
    assert client.get(f"/api/stacks/{sid}/masters/SII/preview", headers=H("amy")).status_code == 404
    assert client.get(f"/api/stacks/{sid}/masters/XX/fits", headers=H("amy")).status_code == 404
    r = client.post(f"/api/stacks/{sid}/blend", json={"target": "L", "strength": 0.4, "mode": "add"}, headers=H("amy"))
    assert r.status_code == 200, r.text
    assert r.json()["base"] == "color"  # no mono L master, so Ha goes into the color master's luminance
    assert client.get(f"/api/stacks/{sid}/blend/L/preview", headers=H("amy")).status_code == 200
    bad = client.post(f"/api/stacks/{sid}/blend", json={"target": "R", "mode": "lighten"}, headers=H("amy"))
    assert bad.status_code == 400
    assert client.post(f"/api/stacks/{sid}/blend", json={"target": "R"}, headers=H("mallory")).status_code == 403
    # round 3: any narrowband source, its own key and file
    assert client.post(f"/api/stacks/{sid}/blend", json={"source": "OIII", "target": "G"},
                       headers=H("amy")).status_code == 409  # no OIII master
    g = client.post(f"/api/stacks/{sid}/blend", json={"source": "Ha", "target": "G", "mode": "max"}, headers=H("amy"))
    assert g.status_code == 200 and g.json()["key"] == "Ha_G"
    f = client.get(f"/api/stacks/{sid}/blend/Ha_G/fits", headers=H("amy"))
    assert f.status_code == 200 and "RGB_Ha-to-G" in f.headers["content-disposition"]
    assert client.get(f"/api/stacks/{sid}/blend/Hb_G/fits", headers=H("amy")).status_code == 404
    c = client.post(f"/api/stacks/{sid}/combine", json={}, headers=H("amy"))
    assert c.status_code == 409 and "missing R, G, B" in c.json()["detail"]
    assert client.get(f"/api/stacks/{sid}/combine/rgb/preview", headers=H("amy")).status_code == 404
    a = client.post(f"/api/stacks/{sid}/auto", json={"target": "M42"}, headers=H("amy"))
    assert a.status_code == 200, a.text
    assert a.json()["recipe"] == "HaRGB" and a.json()["compared"] > 0
    assert "not endorsed or certified by AstroBin" in a.json()["notice"]
    assert client.get(f"/api/stacks/{sid}/auto/preview", headers=H("amy")).headers["content-type"] == "image/jpeg"
    assert client.get(f"/api/stacks/{sid}/auto/before", headers=H("amy")).headers["content-type"] == "image/jpeg"
    assert a.json()["band"] in ("Good", "Close", "Weak") and 0 <= a.json()["best"] < len(a.json()["candidates"])
    assert a.json()["picked"] == a.json()["best"]
    other = (a.json()["best"] + 1) % len(a.json()["candidates"])  # a chip next to the recommended one
    v = client.post(f"/api/stacks/{sid}/auto", json={"target": "M42", "pick": other}, headers=H("amy"))
    assert v.status_code == 200 and v.json()["picked"] == other
    assert v.json()["params"] == a.json()["candidates"][other]["params"]
    assert client.post(f"/api/stacks/{sid}/auto", json={"target": "M42", "pick": 99}, headers=H("amy")).status_code == 400
    pal = client.post(f"/api/stacks/{sid}/palette", json={"name": "HOO", "ha_in_green": 0.2}, headers=H("amy"))
    assert pal.status_code == 409 and "OIII" in pal.json()["detail"]  # no OIII master in this stack
    assert client.get(f"/api/stacks/{sid}/palette/XYZ/preview", headers=H("amy")).status_code == 404


def test_calibration_accumulates_one_file_per_request_and_via_subs(client, tmp_path):
    """The phone sends one calibration frame per request (frame_type on /subs); frames must add up, not overwrite."""
    from engine_helpers import write_calibration

    rig = justin_rig()
    cal = write_calibration(tmp_path / "cal1", rig, n=3)
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    for kind, key in (("bias", "bias"), ("dark", "darks"), ("flat", "flats")):
        for p in cal[key]:
            with open(p, "rb") as fh:
                r = client.post(f"/api/stacks/{sid}/subs", data={"frame_type": kind, "rig": "asiair"},
                                files={"file": (p.name, fh, "application/fits")}, headers=H("justin"))
            assert r.status_code == 200, r.text
            assert r.json()["sub"]["status"] == "calibration" and r.json()["sub"]["frame_type"] == kind
    info = r.json()["calibration"]
    assert info["frames"]["bias"] == 3 and info["frames"]["dark"] == 3 and info["frames"]["flat"] == 3
    # Masters are rebuilt once after the last frame (debounced), not once per 50 MB file.
    assert info["pending"] is True
    # A retried upload of the same frame is not counted twice.
    with open(cal["flats"][0], "rb") as fh:
        again = client.post(f"/api/stacks/{sid}/subs", data={"frame_type": "flat", "rig": "asiair"},
                            files={"file": ("again.fits", fh, "application/fits")}, headers=H("justin")).json()
    assert again["calibration"]["frames"]["flat"] == 3 and again["calibration"]["added"] == 0
    light = write_lights(tmp_path / "l", rig, 1)[0]
    with open(light, "rb") as fh:
        rec = client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair"},
                          files={"file": (light.name, fh, "application/fits")}, headers=H("justin")).json()["sub"]
    assert rec["calibrated"] == ["bias", "dark", "flat"]  # the pending rebuild ran before this light
    bad = client.post(f"/api/stacks/{sid}/subs", data={"frame_type": "preview"},
                      files={"file": ("x.fits", b"x", "application/fits")}, headers=H("justin"))
    assert bad.status_code == 422
    from app import engine_routes
    assert not engine_routes._cal_pending  # flushed by the light
    traversal = client.post(f"/api/stacks/{sid}/calibration", data={"kind": "bias", "rig": "../x"},
                            files=[("files", ("x.fits", b"x", "application/fits"))], headers=H("justin"))
    assert traversal.status_code == 422


def test_live_preview_rerenders_after_every_single_sub(client, tmp_path):
    """Live view: each accepted sub is stacked on arrival and the preview image changes after EVERY sub."""
    import hashlib

    from app import party_logic

    created = client.post("/api/stacks", json={"name": "M42 live", "party_id": 77}, headers=H("justin")).json()
    sid = created["id"]
    lights = write_lights(tmp_path / "live", justin_rig(), 5)
    seen_versions, seen_hashes = [], []
    for n, p in enumerate(lights, start=1):
        rec = _upload(client, sid, "justin", p).json()
        assert rec["sub"]["status"] == "accepted"
        summary = party_logic._engine_stack_payload(77)
        assert summary["accepted_count"] == n and summary["received_count"] == n
        url = summary["preview_url"]
        assert url and f"v={summary['preview_version']}" in url and summary["preview_version"] == summary["stack_version"]
        img = client.get(url)
        assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
        seen_versions.append(summary["stack_version"])
        seen_hashes.append(hashlib.sha256(img.content).hexdigest())
    assert seen_versions == sorted(set(seen_versions)), seen_versions  # strictly increasing, one bump per sub
    assert len(set(seen_hashes)) == len(lights), "preview must change after each sub"
    # The image URL is a capability: wrong or missing token -> 404, and no auth header needed with the right one.
    assert client.get(f"/api/stacks/{sid}/live/preview.jpg?v=1&t=bad").status_code == 404
    assert client.get(f"/api/stacks/{sid}/live/preview.jpg").status_code == 404
    # Fullscreen zoom: the full-resolution master with the same token, 1:1 sensor pixels.
    import numpy as np
    from PIL import Image
    from app.engine_routes import stacks_root
    master = stacks_root() / sid / "outputs" / "master_linear.npy"
    if not master.exists():
        assert summary["full_url"] is None  # nothing to zoom into yet: the app keeps the preview
        np.save(master, np.random.default_rng(1).random((300, 450), dtype=np.float32) * 0.1 + 0.05)
    full_url = party_logic._engine_stack_payload(77)["full_url"]
    assert full_url and "/live/full.jpg?t=" in full_url and "&m=" in full_url
    shape = np.load(master, mmap_mode="r").shape
    full = client.get(full_url)
    assert full.status_code == 200 and full.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(full.content)).size == (shape[1], shape[0])
    assert client.get(full_url.replace("t=", "t=x")).status_code == 404


def test_engine_summary_shows_empty_stack_before_first_sub(client, tmp_path):
    from app import party_logic

    client.post("/api/stacks", json={"name": "Empty", "party_id": 78}, headers=H("justin"))
    summary = party_logic._engine_stack_payload(78)
    assert summary["accepted_count"] == 0 and summary["received_count"] == 0
    assert summary["preview_url"] is None and summary["status"] == "waiting"


def test_debounced_calibration_rebuilds_once_on_its_own(client, tmp_path, monkeypatch):
    """With no light following, the masters are still built shortly after the last frame."""
    import time
    from app import engine_routes
    from engine_helpers import write_calibration

    monkeypatch.setattr(engine_routes, "CAL_DEBOUNCE_S", 0.3)
    calls = []
    real = engine_routes._rebuild_calibration
    monkeypatch.setattr(engine_routes, "_rebuild_calibration", lambda *a: calls.append(a) or real(*a))
    cal = write_calibration(tmp_path / "cal2", justin_rig(), n=3)
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    for p in cal["bias"]:
        with open(p, "rb") as fh:
            assert client.post(f"/api/stacks/{sid}/subs", data={"frame_type": "bias", "rig": "asiair"},
                               files={"file": (p.name, fh, "application/fits")}, headers=H("justin")).status_code == 200
    built = False
    for _ in range(100):
        built = any("asiair" in rigs for rigs in engine_routes._open(sid).m["calibration"].values())
        if built:
            break
        time.sleep(0.1)
    assert built and len(calls) == 1


def test_background_integration_answers_before_stacking(client, tmp_path, monkeypatch):
    """Live server mode: the upload answers once the sub is stored; stacking (and the preview) follows in a thread."""
    from app import engine_routes

    monkeypatch.setattr(engine_routes, "BACKGROUND_INTEGRATE", True)
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    lights = write_lights(tmp_path / "bg", justin_rig(), 2)
    for p in lights:
        with open(p, "rb") as fh:
            r = client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair"},
                            files={"file": (p.name, fh, "application/fits")}, headers=H("justin"))
        assert r.status_code == 200 and r.json()["sub"]["status"] == "accepted"
    engine_routes.wait_integrations()
    s = engine_routes._open(sid)
    assert s.m["version"] >= 1
    assert (s.root / "outputs" / "preview.png").exists()
    assert (s.m.get("last_render") or {}).get("version") == s.m["version"]
    assert all(sub.get("integrated") for sub in s.m["subs"].values() if sub["status"] == "accepted")


def test_enhance_api_preview_then_full_members_only(client, tmp_path, monkeypatch):
    """AI Enhance v1: members start it, it never touches the master, results under outputs/enhanced/, memory gate."""
    import hashlib as _h
    import time as _t
    import numpy as np
    from app import enhance_routes
    from app.engine_routes import stacks_root

    client.app.include_router(enhance_routes.router)
    sid = client.post("/api/stacks", json={"name": "Enh", "party_id": 91}, headers=H("justin")).json()["id"]
    for p in write_lights(tmp_path / "enh", justin_rig(), 3):
        assert _upload(client, sid, "justin", p).json()["sub"]["status"] == "accepted"
    assert client.post(f"/api/stacks/{sid}/enhance", json={"size": "preview"}, headers=H("guest")).status_code in (403, 401)
    root = stacks_root() / sid
    master = root / "outputs" / "master_linear.npy"
    sha = _h.sha256(master.read_bytes()).hexdigest() if master.exists() else None
    r = client.post(f"/api/stacks/{sid}/enhance", json={"size": "preview"}, headers=H("justin"))
    assert r.status_code == 202, r.text
    for _ in range(300):
        st = client.get(f"/api/stacks/{sid}/enhance", headers=H("justin")).json()
        if st["preview"]["state"] in ("done", "failed"):
            break
        _t.sleep(0.2)
    assert st["preview"]["state"] == "done", st
    assert st["preview"]["timings_s"]["total"] > 0 and st["preview"]["metrics"]["sky_balance_pct"] < 3
    img = client.get(st["preview"]["url"])
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    assert client.get(st["preview"]["url"].replace("t=", "t=x")).status_code == 404
    if sha:
        assert _h.sha256(master.read_bytes()).hexdigest() == sha, "master untouched"
    written = {p.relative_to(root).parts[:2] for p in root.rglob("*") if p.is_file() and "enhanced" in p.parts}
    assert written and all(w == ("outputs", "enhanced") for w in written)
    monkeypatch.setattr(enhance_routes, "mem_available", lambda: 1 << 30)
    r = client.post(f"/api/stacks/{sid}/enhance", json={"size": "full"}, headers=H("justin"))
    assert r.status_code == 503
