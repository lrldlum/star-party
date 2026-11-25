"""SPEC rig_avatars §2.1 + §3 (screens 13, 14, 16-21): the calibration plan before upload, "From now on",
calib_progress events, the host leaving a member out of the group master, every member's own master with the
compare numbers, and Download all with the CDS Q6 names. None of these existed on e8b75fe."""
from __future__ import annotations

import io
import re
import zipfile

import pytest
from astropy.io import fits
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app import engine_routes

from engine_helpers import friend_rig, justin_rig, write_calibration, write_lights


def _who(request: Request) -> dict:
    uid = request.headers.get("x-test-user")
    if not uid:
        from fastapi import HTTPException
        raise HTTPException(401, "Sign in first.")
    return {"id": uid, "name": uid.title()}


def H(u):
    return {"x-test-user": u}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def _up(c, sid, user, p):
    with open(p, "rb") as fh:
        r = c.post(f"/api/stacks/{sid}/subs", files={"file": (p.name, fh, "application/fits")}, headers=H(user))
    assert r.status_code == 200, r.text
    return r.json()["sub"]


@pytest.fixture()
def party(client, tmp_path):
    sid = client.post("/api/stacks", json={"name": "M42"}, headers=H("justin")).json()["id"]
    client.post(f"/api/stacks/{sid}/join", headers=H("amy"))
    for p in write_lights(tmp_path / "j", justin_rig(), 3):
        _up(client, sid, "justin", p)
    for p in write_lights(tmp_path / "a", friend_rig(), 2):
        _up(client, sid, "amy", p)
    engine_routes.wait_integrations()
    return sid


def _built(c, sid, user):
    """F-2: the GET only queues the build; wait for the background worker, then read the status."""
    c.get(f"/api/stacks/{sid}/masters/members", headers=H(user))
    engine_routes.wait_member_masters()
    return c.get(f"/api/stacks/{sid}/masters/members", headers=H(user))


def test_member_masters_and_compare_numbers(client, party):
    r = _built(client, party, "amy")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["group"]["subs"] == 5 and b["group"]["rigs"] == 2
    rows = {m["member"]: m for m in b["members"]}
    assert rows["justin"]["channels"]["color"]["subs"] == 3 and rows["amy"]["channels"]["color"]["subs"] == 2
    for m in rows.values():
        ch = m["channels"]["color"]
        assert ch["has_master"] and ch["metrics"]["noise"] > 0 and ch["metrics"]["corner_falloff"] is not None
    pv = client.get(f"/api/stacks/{party}/masters/member/amy/color/preview", headers=H("justin"))
    assert pv.status_code == 200 and pv.content[:2] == b"\xff\xd8"
    f = client.get(f"/api/stacks/{party}/masters/member/amy/color/fits", headers=H("justin"))
    hdr = fits.getheader(io.BytesIO(f.content))
    assert hdr["SP_MEMBR"] == "Amy" and hdr["SP_CALIB"] == "none" and hdr["NCOMBINE"] == 2
    assert client.get(f"/api/stacks/{party}/masters/member/zed/color/preview", headers=H("justin")).status_code == 404


def test_host_excludes_a_member_from_the_group_only(client, party, tmp_path):
    assert client.post(f"/api/stacks/{party}/group/exclude", json={"member": "justin"}, headers=H("amy")).status_code == 403
    r = client.post(f"/api/stacks/{party}/group/exclude", json={"member": "amy", "excluded": True}, headers=H("justin"))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["changed"] and out["job"] == "restack" and out["preview"] == {"subs": 3, "minutes": 3.0, "rigs": 1}
    engine_routes.wait_integrations()
    m = {x["channel"]: x for x in client.get(f"/api/stacks/{party}/masters", headers=H("amy")).json()["masters"]}
    assert m["color"]["subs"] == 3 and m["color"]["members"] == ["Justin"]
    # a new sub from an excluded member stays out of the group, but is in their own master
    _up(client, party, "amy", write_lights(tmp_path / "a2", friend_rig(), 1, start=5)[0])
    engine_routes.wait_integrations()
    b = _built(client, party, "amy").json()
    rows = {x["member"]: x for x in b["members"]}
    assert b["group"]["subs"] == 3 and rows["amy"]["excluded"] and rows["amy"]["channels"]["color"]["subs"] == 3
    assert client.post(f"/api/stacks/{party}/group/exclude", json={"member": "amy", "excluded": True},
                       headers=H("justin")).json()["changed"] is False
    back = client.post(f"/api/stacks/{party}/group/exclude", json={"member": "amy", "excluded": False}, headers=H("justin")).json()
    assert back["preview"]["subs"] == 6
    engine_routes.wait_integrations()
    m = {x["channel"]: x for x in client.get(f"/api/stacks/{party}/masters", headers=H("amy")).json()["masters"]}
    assert m["color"]["subs"] == 6


def test_download_all_group_and_members_cds_q6_names(client, party):
    _built(client, party, "justin")  # builds the member masters (background job)
    lst = client.get(f"/api/stacks/{party}/downloads", headers=H("amy")).json()
    assert {i["id"] for i in lst["member_items"]} == {"member-justin-color", "member-amy-color"}
    r = client.get(f"/api/stacks/{party}/download-all?include=group,members", headers=H("amy"))
    assert r.status_code == 200, r.text
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    date = lst["date"]
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", date)
    assert any(re.fullmatch(rf".+_{date}_group_color\.fits", n) for n in names), names
    assert any(re.fullmatch(rf".+_{date}_Justin_color\.fits", n) for n in names), names
    assert any(re.fullmatch(rf".+_{date}_Amy_color\.fits", n) for n in names), names
    only = client.get(f"/api/stacks/{party}/download-all?include=members&members=amy", headers=H("amy"))
    assert [n for n in zipfile.ZipFile(io.BytesIO(only.content)).namelist() if n.endswith(".fits")] == \
        [n for n in names if n.endswith("_Amy_color.fits")]
    assert client.get(f"/api/stacks/{party}/download-all?include=bogus", headers=H("amy")).status_code == 422


def _headers(paths):
    return [fits.getheader(p).tostring() for p in paths]


def test_calibration_plan_matches_and_skips(client, party, tmp_path):
    flats = write_calibration(tmp_path / "cj", justin_rig(), n=2)["flats"]
    r = client.post(f"/api/stacks/{party}/calibration/plan", json={"kind": "flat", "headers": _headers(flats)},
                    headers=H("justin"))
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["subs"] == 3 and p["matches"] == 3 and p["can_recalibrate"] and not p["skipped"]
    assert {c["field"]: c["ok"] for c in p["checks"]}["Sensor size"] is True
    # Amy's sensor is a different size: the flats from Justin's rig match none of her subs
    other = client.post(f"/api/stacks/{party}/calibration/plan", json={"kind": "flat", "headers": _headers(flats)},
                        headers=H("amy")).json()
    if True:  # 400x300 vs 320x260
        assert other["matches"] == 0 and other["skipped_by_reason"] == {"different sensor size": 2}
        assert {c["field"]: c["ok"] for c in other["checks"]}["Sensor size"] is False
    assert client.post(f"/api/stacks/{party}/calibration/plan", json={"kind": "lights", "headers": []},
                       headers=H("justin")).status_code == 422


def test_calibration_plan_says_raw_frame_no_longer_available(client, party, tmp_path):
    from app.engine.session import StackSession
    s = engine_routes._open(party)
    first = next(i for i, r in s.m["subs"].items() if r["member"] == "justin")
    s._raw_path(first).unlink()
    flats = write_calibration(tmp_path / "cj", justin_rig(), n=1)["flats"]
    p = client.post(f"/api/stacks/{party}/calibration/plan", json={"kind": "flat", "headers": _headers(flats)},
                    headers=H("justin")).json()
    assert p["matches"] == 2 and p["skipped"] == [{"sub": first, "reason": "raw frame no longer available"}]
    assert isinstance(s, StackSession)


def test_apply_to_future_does_not_recalibrate(client, party, tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "RECALIBRATE", True)
    cal = write_calibration(tmp_path / "c", justin_rig(), n=2)
    files = [("files", (p.name, open(p, "rb"), "application/fits")) for p in cal["flats"]]
    bad = client.post(f"/api/stacks/{party}/calibration", data={"kind": "flat", "apply_to": "later"},
                      files=files, headers=H("justin"))
    assert bad.status_code == 422
    files = [("files", (p.name, open(p, "rb"), "application/fits")) for p in cal["flats"]]
    r = client.post(f"/api/stacks/{party}/calibration", data={"kind": "flat", "apply_to": "future"},
                    files=files, headers=H("justin"))
    assert r.status_code == 200, r.text
    s = engine_routes._open(party)
    assert s.m["calibration_apply"]["justin"]["default"] == "future"
    engine_routes._recal_state.pop((party, "justin", "default"), None)
    engine_routes._schedule_recalibrate(party, "justin", "default")
    assert (party, "justin", "default") not in engine_routes._recal_state  # nothing queued


def test_recalibrate_emits_calib_progress(tmp_path):
    from app.engine.session import StackSession
    s = StackSession.create(tmp_path / "s", name="s")
    s.join("justin", "Justin")
    rig = justin_rig()
    for p in write_lights(tmp_path / "l", rig, 3):
        s.add_sub("justin", p)
    cal = write_calibration(tmp_path / "c", rig, n=2)
    s.set_calibration("justin", flats=cal["flats"], bias=cal["bias"])
    out = s.recalibrate("justin")
    assert out["recalibrated"]
    prog = [e for e in StackSession(s.root).m["events"] if e["kind"] == "calib_progress"]
    phases = [e["phase"] for e in prog]
    assert phases[:3] == ["recalibrate"] * 3 and "restack" in phases and phases[-1] == "done"
    assert [e["done"] for e in prog if e["phase"] == "recalibrate"] == [1, 2, 3] and prog[0]["total"] == 3


def test_master_metrics_falloff_and_noise():
    import numpy as np
    from app.engine.session import master_metrics
    yy, xx = np.mgrid[0:300, 0:400]
    r2 = ((xx - 200) / 200.0) ** 2 + ((yy - 150) / 150.0) ** 2
    vign = (1.0 - 0.2 * r2).astype(np.float32)  # corners (r2 ~ 2 at the very corner) much darker than the centre
    rng = np.random.default_rng(1)
    a = master_metrics(vign + rng.normal(0, 0.01, vign.shape).astype(np.float32))
    b = master_metrics(vign + rng.normal(0, 0.02, vign.shape).astype(np.float32))
    assert -0.45 < a["corner_falloff"] < -0.2
    assert 1.6 < b["noise"] / a["noise"] < 2.4
    flat = master_metrics(np.ones((300, 400), np.float32))
    assert abs(flat["corner_falloff"]) < 1e-6 and flat["noise"] == 0


def test_apply_to_route_and_status_progress(client, party):
    assert client.post(f"/api/stacks/{party}/calibration/apply_to", json={"apply_to": "x"}, headers=H("justin")).status_code == 422
    r = client.post(f"/api/stacks/{party}/calibration/apply_to", json={"apply_to": "future", "rig": "asiair"}, headers=H("justin"))
    assert r.status_code == 200 and r.json() == {"rig": "asiair", "apply_to": "future"}
    assert engine_routes._open(party).m["calibration_apply"]["justin"]["asiair"] == "future"
    st = client.get(f"/api/stacks/{party}", headers=H("justin")).json()
    assert st["calib_progress"] == {} and st["exclude_members"] == []


def test_sub_row_carries_the_details_list():
    from app.engine.quality import sub_row
    row = sub_row("s1", {"header": {"exptime": 240, "filter_name": "L-Pro", "gain": 100, "ccd_temp": -10.0},
                         "quality": {"star_count": 812}, "calibrated": ["flat", "darkflat"],
                         "offset": {"source": "master_flat_dark", "adu": 501}, "rating": {}, "psf": {}})
    assert (row["exptime_s"], row["filter"], row["gain"], row["temp_c"], row["star_count"]) == (240, "L-Pro", 100, -10.0, 812)
    assert row["calibrated"] == ["flat", "darkflat"] and row["offset"]["adu"] == 501


def test_recalibrate_keeps_the_before_render_for_the_slider(tmp_path, monkeypatch):
    from app.engine.session import StackSession
    s = StackSession.create(tmp_path / "abcdef123456", name="s")
    s.join("justin", "Justin")
    rig = justin_rig()
    for p in write_lights(tmp_path / "l", rig, 2):
        s.add_sub("justin", p)
    assert (s.root / "outputs" / "preview.png").exists()
    v0 = s.m["version"]
    cal = write_calibration(tmp_path / "c", rig, n=2)
    s.set_calibration("justin", flats=cal["flats"], bias=cal["bias"])
    s.recalibrate("justin")
    s = StackSession(s.root)
    assert (s.root / "outputs" / "before_recal.png").exists()
    assert s.m["before_recal"]["version"] >= v0 and s.m["before_recal"]["kinds"] == ["bias", "flat"]
    monkeypatch.setattr(engine_routes, "stacks_root", lambda: tmp_path)
    app = FastAPI()
    app.include_router(engine_routes.router)
    c = TestClient(app)
    url = engine_routes.live_before_url("abcdef123456", s.m["before_recal"]["version"])
    r = c.get(url)
    assert r.status_code == 200 and r.content[:2] == b"\xff\xd8"
    assert c.get("/api/stacks/abcdef123456/live/before.jpg?t=nope").status_code == 404
