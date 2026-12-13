import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import engine_routes as routes
import test_party_multi
from test_phase2_access import _user


env = test_party_multi.env


@pytest.fixture
def studio(env, tmp_path, monkeypatch):
    parties, _, auth, session, _ = env
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setattr("app.db.session", session)
    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)
    host = auth["Justin"]
    pid = parties.post("/api/parties", json={"name": "M42", "voting": True}, headers=host).json()["id"]
    parties.post(f"/api/parties/{pid}/join", json={"role": "contributor", "accept_terms": True}, headers=auth["Amy"])
    sid = client.post("/api/stacks", json={"name": "M42", "party_id": pid}, headers=host).json()["id"]
    stack = routes._open(sid)
    for ch in ("R", "G", "B", "L", "Ha", "OIII", "SII"):
        folder = stack._channel_dir(ch)
        folder.mkdir(parents=True)
        np.save(folder / "master_linear.npy", np.random.default_rng(42).random((64, 64)).astype("f"))
    return client, f"/api/stacks/{sid}", auth, pid, stack


def test_party_feature_access(studio, env):
    c, url, auth, pid, stack = studio
    member, outsider = auth["Amy"], auth["Eve"]
    for path in ("", "/outputs/preview", "/masters", "/masters/R/preview", "/studio", "/auto/preview", "/blend/Ha_R/fits"):
        assert c.get(url + path, headers=outsider).status_code == 403
    assert c.get(url + "/studio", headers=member).json()["officer"] is False
    key = c.post(url + "/combine", json={"scope": "group"}, headers=member).json()["key"]
    product = url + "/studio/" + key
    assert c.post(product + "/feature", headers=member).status_code == 403
    assert c.post(product + "/save", headers=member).is_success
    assert c.get(product + "/fits", headers=auth["Justin"]).status_code == 409
    amy = _user(env, "Amy")
    assert env[0].post(f"/api/parties/{pid}/members/{amy}/role", json={"role": "co-host"},
                       headers=auth["Justin"]).is_success
    assert c.post(product + "/feature", headers=member).is_success
    featured = url + "/studio/featured/preview"
    assert c.get(featured, headers=outsider).status_code == 403
    assert c.get(featured, headers=auth["Justin"]).content == c.get(product + "/preview", headers=member).content


@pytest.mark.parametrize("action,body", [
    ("blend", {}), ("blend", {"second": {"target": "L"}}),
    ("combine", {"luminance": True}), ("palette", {"name": "SHO"}), ("auto", {}),
])
def test_products(studio, action, body):
    c, url, auth, _, stack = studio
    host = auth["Justin"]
    original = {p: p.read_bytes() for p in stack.root.rglob("*.npy")}
    result = c.post(url + "/" + action, json={"scope": "group", **body}, headers=host)
    assert result.is_success, result.text
    product = url + "/studio/" + result.json()["key"]
    assert c.post(product + "/feature", headers=host).is_success
    assert c.get(product + "/fits", headers=host).content.startswith(b"SIMPLE")
    for kind in ("before", "preview"):
        assert c.get(product + "/" + kind, headers=host).content.startswith(b"\xff\xd8")
    assert all(p.read_bytes() == data for p, data in original.items())


def test_personal_masters_and_preview_lifetime(studio, env):
    c, url, auth, _, stack = studio
    host = auth["Justin"]
    uid = str(_user(env, "Justin"))
    assert c.get("/api/stacks?studio=true", headers=auth["Eve"]).json()["stacks"] == []
    for ch in ("Ha", "L"):
        folder = stack._member_dir(uid, ch)
        folder.mkdir(parents=True)
        np.save(folder / "master_linear.npy", np.random.default_rng(23).random((64, 64)).astype("f"))
        stack.m["subs"][ch] = {"id": ch, "member": uid, "status": "accepted", "channel": ch,
                              "header": {"exptime": 90}, "weight": 1}
        stack.m.setdefault("member_masters", {}).setdefault(uid, {})[ch] = {"sig": ch + ":0"}
    stack._save()
    info = c.get(url + "/studio", headers=host).json()
    assert set(info["personal"]) == {"Ha", "L"}
    assert info["personal"]["Ha"]["minutes"] == 1.5
    assert c.post(url + "/combine", headers=host, json={"scope": "personal"}).status_code == 409
    body = {"scope": "personal", "target": "L"}
    first = c.post(url + "/blend", headers=host, json=body).json()["key"]
    second = c.post(url + "/blend", headers=host, json={**body, "strength": 0}).json()["key"]
    assert c.post(f"{url}/studio/{first}/save", headers=host).status_code == 409
    assert c.post(f"{url}/studio/{second}/feature", headers=host).status_code == 403
    assert c.post(f"{url}/studio/{second}/save", headers=host).is_success
    assert c.get(url + "/studio", headers=host).json()["latest"]["personal"] == second


def test_studio_validates_both_steps(studio):
    c, url, auth, _, _ = studio
    for setting in ({"source": "L"}, {"second": {"source": "R"}}, {"second": {"target": "Ha"}}):
        result = c.post(url + "/blend", headers=auth["Justin"], json={"scope": "group", **setting})
        assert result.status_code == 400
        assert "Choose" in result.json()["detail"]
