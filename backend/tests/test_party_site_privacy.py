"""Party site coordinates and site name are only for people in the party (QA, Dec 8 2026). The coordinates below are
made-up test values in a scratch database, never a real site."""
from __future__ import annotations

from test_party_multi import env  # noqa: F401
from test_phase2_access import _voting
from test_join_request_profile import _new_user

FAKE_LAT, FAKE_LON = 12.34, -56.78  # invented


def _sites(node, out):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("site", "location") and isinstance(v, dict) and ("latitude" in v or "longitude" in v):
                out.append(v)
            _sites(v, out)
    elif isinstance(node, list):
        for v in node:
            _sites(v, out)
    return out


def test_site_coordinates_hidden_from_outsiders_pending_and_anonymous(env, monkeypatch):  # noqa: F811
    client, _old, auth, Session, _ = env
    pid = _voting(client, auth, name="Site privacy", visibility="invite")["id"]
    r = client.patch(f"/api/parties/{pid}/site", json={"name": "Test field", "latitude": FAKE_LAT, "longitude": FAKE_LON, "elevation_m": 100}, headers=auth["Justin"])
    assert r.status_code == 200, r.text
    people = {t: _new_user(Session, "site-" + t) for t in ("member", "spectator", "outsider", "requester")}
    for t, role in (("member", "contributor"), ("spectator", "spectator")):
        rr = client.post(f"/api/parties/{pid}/join", json={"accept_terms": True, "role": role}, headers=people[t][0])
        assert rr.status_code == 200, rr.text
        if rr.json().get("status") == "pending":
            assert client.post(f"/api/parties/{pid}/members/{people[t][1]}/review", json={"decision": "approve", "role": role}, headers=auth["Justin"]).status_code == 200
    rr = client.post(f"/api/parties/{pid}/join", json={"accept_terms": True, "role": "contributor"}, headers=people["requester"][0])
    assert rr.json().get("status") == "pending", rr.text

    paths = (f"/api/parties/{pid}", "/api/parties", "/api/parties?status=all", "/api/parties/current")
    # insiders: host and active members (spectator included) still get the site
    for who in (auth["Justin"], people["member"][0], people["spectator"][0]):
        body = client.get(f"/api/parties/{pid}", headers=who).json()["party"]
        assert body["site"] and body["site"]["latitude"] == FAKE_LAT and body["location"]["longitude"] == FAKE_LON
        assert body["site"]["name"] == "Test field"
    # outsiders: anonymous, outsider, pending requester
    for who in ({}, people["outsider"][0], people["requester"][0]):
        for path in paths:
            r = client.get(path, headers=who)
            assert r.status_code == 200, (path, r.status_code)
            for site in _sites(r.json(), []):
                assert site.get("latitude") is None and site.get("longitude") is None, (path, "coordinates leaked")
            assert "Test field" not in r.text, (path, "site name leaked")


def test_version_endpoint_has_commit_and_tag_only(env, monkeypatch, tmp_path):  # noqa: F811
    import json
    from app import version_routes
    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    monkeypatch.delenv("STARPARTY_COMMIT", raising=False); monkeypatch.delenv("STARPARTY_IMAGE_TAG", raising=False)
    f = tmp_path / "build_info.json"; f.write_text(json.dumps({"commit": "abc1234", "image_tag": "join-abc1234"}))
    monkeypatch.setattr(version_routes, "_FILE", f)
    r = client.get("/api/version")
    assert r.status_code == 200 and r.json() == {"commit": "abc1234", "image_tag": "join-abc1234"}
    monkeypatch.setattr(version_routes, "_FILE", tmp_path / "missing.json")
    assert client.get("/api/version").json() == {"commit": None, "image_tag": None}
