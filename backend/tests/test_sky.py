"""Sky view geometry: FOV size from sensor + focal length + binning, rotation, overlap and coverage; per-member
frames (pending -> estimated -> solved), live updates and the API."""

from __future__ import annotations

import math

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import engine_routes
from app.engine import sky
from app.engine.session import SessionError, StackSession
from engine_helpers import friend_rig, justin_rig, write_lights
from test_stack_api import H, _who

M42 = (83.82, -5.39)


def test_fov_from_sensor_focal_binning():
    w, h = sky.fov_from_optics(3.76, 6248, 4176, 600)  # ASI2600MC on the 600 mm Newtonian
    assert w * 60 == pytest.approx(134.6, abs=0.3) and h * 60 == pytest.approx(90.0, abs=0.3)
    w2, h2 = sky.fov_from_optics(3.76, 6248, 4176, 600, binning=2)
    assert w2 == pytest.approx(w, rel=1e-3)  # binning changes the scale, not the field
    w3, _ = sky.fov_from_optics(3.76, 6248, 4176, 600, reducer=0.8)
    assert w3 == pytest.approx(w / 0.8, rel=1e-3)


def _sep(a, b):
    (r1, d1), (r2, d2) = [tuple(map(math.radians, x)) for x in (a, b)]
    return math.degrees(math.acos(min(1, math.sin(d1) * math.sin(d2) + math.cos(d1) * math.cos(d2) * math.cos(r1 - r2))))


def test_corners_size_and_rotation():
    c = sky.corners(*M42, 0.0, 2.0, 1.0)
    tl, tr, br, bl = c
    assert _sep(tl, tr) == pytest.approx(2.0, rel=2e-3) and _sep(tr, br) == pytest.approx(1.0, rel=2e-3)
    assert tl[1] > bl[1]  # PA 0: top is north
    assert tl[0] > tr[0]  # east (larger RA) is left
    r = sky.corners(*M42, 90.0, 2.0, 1.0)
    xs = [sky.project(ra, de, *M42) for ra, de in r]
    assert xs[0][0] > 0 and xs[0][1] < 0 and xs[1][1] > 0  # PA 90: "up" points east, "left" points south
    assert sky.polygon_area(xs) == pytest.approx(2.0, rel=1e-3)


def test_projection_round_trip():
    for xi, eta in ((0.3, -0.2), (-1.5, 2.0), (0, 0)):
        assert sky.project(*sky.deproject(xi, eta, *M42), *M42) == pytest.approx((xi, eta), abs=1e-9)


def test_wcs_frame():
    s = 1.29 / 3600
    f = sky.from_wcs(83.8, -5.4, [[-s, 0.0], [0.0, s]], 400, 300)
    assert f["pa_deg"] == pytest.approx(0) and f["scale_arcsec_px"] == pytest.approx(1.29)
    t = math.radians(30)
    f = sky.from_wcs(83.8, -5.4, [[-s * math.cos(t), s * math.sin(t)], [s * math.sin(t), s * math.cos(t)]], 400, 300)
    assert f["pa_deg"] == pytest.approx(30, abs=1e-6) and f["width_deg"] == pytest.approx(400 * 1.29 / 3600)


def test_overlap_math():
    a = {"member": "a", "corners": sky.corners(*M42, 0, 1.0, 1.0)}
    b = {"member": "b", "corners": sky.corners(M42[0] - 0.5 / math.cos(math.radians(M42[1])), M42[1], 0, 1.0, 1.0)}
    far = {"member": "c", "corners": sky.corners(M42[0] + 10, M42[1], 0, 1.0, 1.0)}
    res = sky.analyse([a, b, far], *M42, samples=300)
    pair = {(p["a"], p["b"]): p for p in res["pairs"]}
    assert pair[("a", "b")]["overlap_pct"] == pytest.approx(50, abs=1.0)  # half a frame shifted west
    assert pair[("a", "c")]["overlap_pct"] == 0
    rot = {"member": "r", "corners": sky.corners(*M42, 45, 1.0, 1.0)}
    p = sky.analyse([a, rot], *M42)["pairs"][0]
    assert p["overlap_sq_deg"] == pytest.approx(2 * (math.sqrt(2) - 1), rel=0.02)  # square ∩ same square at 45°
    cov = sky.analyse([a, b], *M42, samples=400)["coverage"]
    assert cov["union_sq_deg"] == pytest.approx(1.5, rel=0.03) and cov["all_members_sq_deg"] == pytest.approx(0.5, rel=0.05)


SNAP_J = {"rig_id": 1, "name": "Backyard Newt", "camera": "ZWO ASI2600MC Pro", "color": "osc", "telescope": "600 mm Newt",
          "binning": 1, "image_scale_arcsec_px": 1.29, "fov_deg": [400 * 1.29 / 3600, 300 * 1.29 / 3600],
          "effective_focal_mm": 600, "binned_px": [400, 300]}
SNAP_F = {**SNAP_J, "rig_id": 2, "name": "80 mm refractor", "image_scale_arcsec_px": 1.94,
          "fov_deg": [320 * 1.94 / 3600, 260 * 1.94 / 3600]}


def test_frames_pending_estimated_solved_and_live(tmp_path):
    s = StackSession.create(tmp_path / "s", name="M42", party_id=3)
    s.join("justin", "Justin", host=True, rig=SNAP_J)
    s.join("amy", "Amy", rig=SNAP_F)
    s.join("bea", "Bea")  # no rig, no subs
    sk = s.sky()
    assert sk["frames"] == [] and {p["member"] for p in sk["pending"]} == {"justin", "amy", "bea"}
    for p in write_lights(tmp_path / "j", justin_rig(), 1):
        s.add_sub("justin", p)
    sk = s.sky()
    (fj,) = sk["frames"]
    assert fj["source"] == "estimated" and fj["member"] == "justin" and fj["rig"]["name"] == "Backyard Newt"
    assert fj["width_deg"] == pytest.approx(400 * 1.29 / 3600, rel=0.02)
    amy = next(p for p in sk["pending"] if p["member"] == "amy")
    assert amy["via"] == "rig size at the target" and len(amy["corners"]) == 4  # pending, sized from her rig
    assert "corners" not in next(p for p in sk["pending"] if p["member"] == "bea")
    v = sk["version"]
    for p in write_lights(tmp_path / "f", friend_rig(), 1):
        s.add_sub("amy", p)
    sk = s.sky()
    fa = next(f for f in sk["frames"] if f["member"] == "amy")
    assert fa["source"] == "estimated" and fa["scale_arcsec_px"] == pytest.approx(1.94, rel=0.05)
    pa = fa["pa_deg"] % 360
    assert abs(pa - 37) < 1  # the friend's camera is rotated 37° (flipped); registration recovers +37° east of north
    assert sk["analysis"]["pairs"][0]["overlap_pct"] > 50 and sk["version"] >= v
    assert set(sk["hints"]) >= {"justin", "amy"} and sk["hints"]["amy"]["scale_low"] < 1.94 < sk["hints"]["amy"]["scale_high"]
    solved = s.post_solve("amy", 83.9, -5.3, 40.0, 1.95, 320, 260, via="ASIAIR")
    assert solved["source"] == "solved"
    assert next(f for f in s.sky()["frames"] if f["member"] == "amy")["pa_deg"] == 40.0
    with pytest.raises(Exception):
        s.post_solve("amy", 400, 0, 0, 1, 10, 10)


def test_header_wcs_counts_as_solved(tmp_path):
    from astropy.io import fits

    p = write_lights(tmp_path / "w", justin_rig(), 1)[0]
    with fits.open(p, mode="update") as h:
        sc = 1.29 / 3600
        h[0].header.update(CTYPE1="RA---TAN", CTYPE2="DEC--TAN", CRVAL1=83.82, CRVAL2=-5.39,
                           CD1_1=-sc, CD1_2=0.0, CD2_1=0.0, CD2_2=sc)
    s = StackSession.create(tmp_path / "s2", name="M42")
    s.join("justin", "Justin", host=True)
    s.add_sub("justin", p)
    (f,) = s.sky()["frames"]
    assert f["source"] == "solved" and f["via"] == "header WCS" and f["pa_deg"] == pytest.approx(0)


def test_sky_api(tmp_path, monkeypatch):
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.include_router(engine_routes.party_router)
    app.dependency_overrides[engine_routes.current_member] = _who
    c = TestClient(app)
    sid = c.post("/api/stacks", json={"name": "M42", "party_id": 5}, headers=H("justin")).json()["id"]
    c.post(f"/api/stacks/{sid}/join", headers=H("amy"))
    sk = c.get(f"/api/stacks/{sid}/sky", headers=H("amy")).json()
    assert sk["frames"] == [] and len(sk["pending"]) == 2
    body = {"ra": 83.82, "dec": -5.39, "pa_deg": 12, "scale_arcsec_px": 1.29, "width_px": 6248, "height_px": 4176}
    r = c.post(f"/api/stacks/{sid}/solves", json=body, headers=H("amy"))
    assert r.status_code == 200 and r.json()["width_deg"] == pytest.approx(6248 * 1.29 / 3600)
    assert c.post(f"/api/stacks/{sid}/solves", json=body, headers=H("mallory")).status_code == 403
    assert c.post(f"/api/stacks/{sid}/solves", json={**body, "dec": 95}, headers=H("amy")).status_code == 422
    assert c.get(f"/api/stacks/{sid}/sky", headers=H("mallory")).status_code == 403
    sk = c.get("/api/parties/5/sky", headers=H("justin")).json()
    assert [f["member"] for f in sk["frames"]] == ["amy"] and sk["frames"][0]["source"] == "solved"
    assert [p["member"] for p in sk["pending"]] == ["justin"]


def test_background_stars_and_credit(tmp_path):
    st = sky.stars_near(*M42, 1.5)
    names = {s.get("name") for s in st}
    assert {"ι Ori", "θ¹ Ori", "42 Ori"} <= names and st == sorted(st, key=lambda s: s["vmag"])
    assert all(_sep((s["ra"], s["dec"]), M42) <= 1.5 for s in st)
    assert sky.pretty_name("44Iot Ori") == "ι Ori" and sky.pretty_name("41The1Ori") == "θ¹ Ori"
    s = StackSession.create(tmp_path / "s", name="M42")
    s.join("justin", "Justin", host=True)
    s.post_solve("justin", *M42, 0.0, 1.29, 6248, 4176)
    out = s.sky()
    assert out["stars"] and "Bright Star Catalogue" in out["catalog"] and "VizieR" in out["catalog"]


def test_rig_names_go_in_the_master_history(tmp_path):
    s = StackSession.create(tmp_path / "s", name="M42")
    s.join("justin", "Justin", host=True, rig=SNAP_J)
    for p in write_lights(tmp_path / "j", justin_rig(), 2):
        rec = s.add_sub("justin", p)
    assert rec["rig_profile"]["name"] == "Backyard Newt"
    assert "Rigs: Backyard Newt" in s._meta()["history"]


def test_a_member_with_two_rigs_gets_two_frames(tmp_path):
    """Dana shoots OSC and mono rigs: Sky view shows one frame per rig, and each can be solved on its own."""
    s = StackSession.create(tmp_path / "s", "M42", "justin")
    s.join("dana", "Dana", rig=SNAP_J)
    sk = s.sky()
    assert [p["key"] for p in sk["pending"] if p["member"] == "dana"] == ["dana"]
    s.join("dana", "Dana", rig=SNAP_J)  # rejoin keeps one rig
    rec = {"id": "x1", "member": "dana", "status": "accepted", "rig_profile": SNAP_F, "header": {}}
    s.m["subs"]["x1"] = rec
    s._save()
    sk = s.sky()
    dana = [p for p in sk["pending"] if p["member"] == "dana"]
    assert [p["key"] for p in dana] == ["dana:1", "dana:2"] and [p["rig"]["name"] for p in dana] == ["Backyard Newt", "80 mm refractor"]
    assert all(p["rig_count"] == 2 for p in dana)
    s.post_solve("dana", *M42, 10.0, 1.29, 6248, 4176)  # no rig_id: her first rig
    s.post_solve("dana", 83.9, -5.3, 40.0, 1.94, 3008, 3008, rig_id=2)
    sk = s.sky()
    got = {f["key"]: f for f in sk["frames"] if f["member"] == "dana"}
    assert set(got) == {"dana:1", "dana:2"} and got["dana:1"]["pa_deg"] == 10.0 and got["dana:2"]["pa_deg"] == 40.0
    assert {(p["a"], p["b"]) for p in sk["analysis"]["pairs"]} >= {("dana:1", "dana:2")}
    assert set(sk["hints"]) >= {"dana:1", "dana:2"}
    with pytest.raises(SessionError):
        s.post_solve("dana", *M42, 0.0, 1.29, 100, 100, rig_id=99)


def test_fov_from_sensor_mm_and_arcmin():
    w, h = sky.fov_from_sensor_mm(23.5, 15.7, 600)
    aw, ah = sky.fov_arcmin(w, h)
    assert aw == pytest.approx(134.6, abs=0.4) and ah == pytest.approx(90.0, abs=0.4)
    w2, _ = sky.fov_from_sensor_mm(23.5, 15.7, 600, reducer=0.8)
    assert w2 == pytest.approx(w / 0.8, rel=0.01)
    optics = sky.fov_from_optics(3.76, 6248, 4176, 600)
    assert optics[0] == pytest.approx(w, rel=0.01)


def test_rig_fov_from_sensor_pixels_and_stored():
    sensor = {"sensor_w_mm": 23.5, "sensor_h_mm": 15.7, "effective_focal_mm": 600}
    assert sky.rig_fov(sensor)[0] == pytest.approx(sky.fov_from_sensor_mm(23.5, 15.7, 600)[0])
    pixels = {"pixel_um": 3.76, "width_px": 6248, "height_px": 4176, "focal_mm": 600, "reducer_factor": 1.0}
    got = sky.rig_fov(pixels)
    assert got is not None and got[0] * 60 == pytest.approx(134.6, abs=0.5)
    stored = {"fov_deg": [1.2, 0.8]}
    assert sky.rig_fov(stored) == (1.2, 0.8)
    assert sky.rig_fov(None) is None and sky.rig_fov({"name": "empty"}) is None


def test_intersection_of_three_members():
    a = {"member": "a", "corners": sky.corners(*M42, 0, 1.0, 1.0)}
    b = {"member": "b", "corners": sky.corners(*M42, 0, 1.0, 1.0)}
    c = {"member": "c", "corners": sky.corners(*M42, 0, 0.5, 0.5)}
    hit = sky.intersection([a, b, c], *M42)
    assert hit["count"] == 3 and hit["sq_deg"] == pytest.approx(0.25, rel=0.03)
    assert len(hit["corners"]) >= 4
    shifted = {"member": "d", "corners": sky.corners(M42[0] + 8, M42[1], 0, 1.0, 1.0)}
    miss = sky.intersection([a, shifted], *M42)
    assert miss["sq_deg"] == 0 and miss["corners"] == []
    analysed = sky.analyse([a, c], *M42)
    assert analysed["intersection"]["sq_deg"] == pytest.approx(0.25, rel=0.03)


def test_pending_fov_from_sensor_without_stored_fov(tmp_path):
    s = StackSession.create(tmp_path / "s", name="M42")
    rig = {"rig_id": 9, "name": "Sensor rig", "sensor_w_mm": 23.5, "sensor_h_mm": 15.7,
           "effective_focal_mm": 600, "pixel_um": 3.76, "width_px": 6248, "height_px": 4176}
    s.join("justin", "Justin", host=True, rig=rig)
    s.post_solve("justin", *M42, 0.0, 1.29, 6248, 4176)
    sk = s.sky()
    assert sk["fov"] and sk["fov"][0]["source"] == "fov"
    assert sk["fov"][0]["width_deg"] * 60 == pytest.approx(134.6, abs=0.5)
    assert sk["survey"]["hips"] == "CDS/P/DSS2/color" and "HiPS2FITS" in sk["survey"]["credit"]
    assert sk["fov_analysis"]["intersection"]["count"] == 1
