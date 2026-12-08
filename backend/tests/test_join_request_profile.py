"""Host view of a join request: real rating (stars x hours), Bortle without coordinates, calibration badges."""
from __future__ import annotations

import json

from test_party_multi import env  # noqa: F401
from test_phase2_access import _user, _voting


def _sub(member, stars, minutes, sha, rig="r1"):
    return {"member": str(member), "status": "accepted", "sha256": sha, "received_at": "2026-12-01T01:00:00+00:00",
            "stars": stars, "points": stars * minutes, "header": {"exptime": minutes * 60},
            "rating": {"final": True, "fwhm_as": 2.0}, "rig_profile": {"rig_id": rig}}


def test_join_requests_carry_rating_bortle_and_calibration(env, monkeypatch):  # noqa: F811
    client, _old, auth, _Session, _ = env
    pid = _voting(client, auth, name="Join Profile", visibility="invite")["id"]
    for who in ("Amy", "Eve"):
        assert client.post(f"/api/parties/{pid}/join", json={"accept_terms": True, "role": "contributor"}, headers=auth[who]).json()["status"] == "pending"
    amy, eve = _user(env, "Amy"), _user(env, "Eve")
    manifests = [("aaaaaaaaaaaa", {"party_id": 1, "calibration": {str(amy): {"r1": {"flat": True, "dark": True, "bias": False}}},
                                    "subs": {"s1": _sub(amy, 5, 10, "x1"), "s2": _sub(amy, 3, 20, "x2"), "s3": _sub(amy, 3, 20, "x2")}})]
    monkeypatch.setattr("app.leaderboard._manifests", lambda: iter(manifests))
    reqs = client.get(f"/api/parties/{pid}", headers=auth["Justin"]).json()["party"]["access"]["join_requests"]
    by = {r["display_name"]: r for r in reqs}
    a, e = by["Amy"], by["Eve"]
    # 10 min x 5 stars + 20 min x 3 stars (the duplicate sha counts once) = 110 star-minutes = 1.83 star-hours over 0.5 h
    assert a["rating"]["star_hours"] == 1.83 and a["rating"]["hours"] == 0.5 and a["rating_label"] == "1.8 star-hours"
    assert a["calibration"] == {"known": True, "flats": True, "darks": True, "bias": False}
    assert e["rating"] is None and e["rating_label"] == "No data yet"
    assert e["calibration"]["known"] is False and e["calibration_label"] == "No data yet"
    assert e["bortle"] is None and e["bortle_label"] == "No data yet"
    blob = json.dumps(reqs).lower()
    assert "latitude" not in blob and "longitude" not in blob and "sqm" not in blob
    # a non-approver sees the old minimal shape
    client.post(f"/api/parties/{pid}/members/{amy}/review", json={"decision": "approve"}, headers=auth["Justin"])
    seen = client.get(f"/api/parties/{pid}", headers=auth["Amy"]).json()["party"]["access"]["join_requests"]
    assert seen and "rating" not in seen[0] and "calibration" not in seen[0]


def _rig(Session, user_id, name, focal, pixel=3.76, w=6248, h=4176):
    import json
    from app import rigs as R
    from app.models import Rig
    spec = R.validate({"name": name, "camera": {"model": "ZWO ASI2600MC Pro", "color": "osc", "pixel_um": pixel, "width_px": w, "height_px": h},
                       "telescope": {"model": "Test scope", "aperture_mm": 80, "focal_mm": focal}, "mount": {"model": "AM5"}, "binning": 1})
    with Session() as db:
        db.add(Rig(user_id=user_id, name=name, spec=json.dumps(spec), is_default=True))
        db.commit()


def test_rig_compare_shows_the_gap_never_blocks_and_marks_missing(env, monkeypatch):  # noqa: F811
    client, _old, auth, _Session, _ = env
    monkeypatch.setattr("app.leaderboard._manifests", lambda: iter([]))
    pid = _voting(client, auth, name="Rig Compare", visibility="invite")["id"]
    for who in ("Amy", "Eve"):
        assert client.post(f"/api/parties/{pid}/join", json={"accept_terms": True, "role": "contributor"}, headers=auth[who]).json()["status"] == "pending"
    amy, eve = _user(env, "Amy"), _user(env, "Eve")
    _rig(_Session, _user(env, "Justin"), "Narrow", 1000)      # 0.775 "/px
    _rig(_Session, amy, "Wide", 250)            # 3.10 "/px, 4x the scale
    url = lambda u: f"/api/parties/{pid}/join-requests/{u}/rig"  # noqa: E731
    got = client.get(url(amy), headers=auth["Justin"]).json()
    d = got["disparity"]
    assert d["allowed"] is True and d["level"] == "far" and d["label"] == "Very different scale"
    assert d["scale_ratio"] == 4.0 and d["host_scale"] == 0.78 and d["their_scale"] == 3.1 and d["their_field"] == "wider"
    assert got["theirs"]["focal_mm"] == 250 and got["host"]["focal_mm"] == 1000 and got["theirs"]["filters"] is None
    # Eve has no rig: nothing invented
    e = client.get(url(eve), headers=auth["Justin"]).json()
    assert e["theirs"] is None and e["disparity"]["label"] == "No data yet" and e["disparity"]["allowed"] is True
    # the list carries the same verdict, and a requester can still be approved
    reqs = {r["display_name"]: r for r in client.get(f"/api/parties/{pid}", headers=auth["Justin"]).json()["party"]["access"]["join_requests"]}
    assert reqs["Amy"]["has_rig"] is True and reqs["Amy"]["rig_fit"]["label"] == "Very different scale" and reqs["Eve"]["has_rig"] is False
    # only approvers see rigs
    assert client.get(url(amy), headers=auth["Eve"]).status_code in (401, 403, 404)
    assert client.post(f"/api/parties/{pid}/members/{amy}/review", json={"decision": "approve"}, headers=auth["Justin"]).status_code == 200
    assert "latitude" not in str(got).lower()
