"""Non-members cannot read or mutate another party's stack."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import engine_routes
from app.models import User
from app.security import user_token
from test_party_multi import env  # noqa: F401


def test_outsider_cannot_read_or_mutate_party_stack(env, monkeypatch, tmp_path):  # noqa: F811
    client, _old, auth, Session, _ = env
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setattr("app.db.session", Session)
    app = FastAPI()
    app.include_router(engine_routes.router)
    stacks = TestClient(app)

    made = client.post("/api/parties", json={
        "target": {"name": "M42", "ra": 83.82, "dec": -5.39},
        "name": "Membership gate",
    }, headers=auth["Justin"])
    assert made.status_code == 200, made.text
    pid = made.json()["id"]
    created = stacks.post("/api/stacks", json={"name": "Night", "party_id": pid}, headers=auth["Justin"])
    assert created.status_code == 200, created.text
    sid = created.json()["id"]

    with Session() as db:
        outsider = User(email="stack-out@example.com", password_hash="x", display_name="Out")
        db.add(outsider)
        db.commit()
        out = {"Authorization": f"Bearer {user_token(outsider.id)}"}

    assert stacks.get(f"/api/stacks/{sid}", headers=auth["Justin"]).status_code == 200
    for path in (
        f"/api/stacks/{sid}",
        f"/api/stacks/{sid}/contributions",
        f"/api/stacks/{sid}/stretch",
        f"/api/stacks/{sid}/masters",
        f"/api/stacks/{sid}/outputs/preview",
    ):
        denied = stacks.get(path, headers=out)
        assert denied.status_code == 403, (path, denied.status_code, denied.text)
    assert stacks.put(f"/api/stacks/{sid}/stretch", json={"target_background": 0.2}, headers=out).status_code == 403
    assert stacks.post(f"/api/stacks/{sid}/join", headers=out).status_code == 403
    listed = stacks.get(f"/api/stacks?party_id={pid}", headers=out).json()["stacks"]
    assert sid not in [row["id"] for row in listed]

    assert client.post(f"/api/parties/{pid}/join", headers=auth["Amy"]).status_code == 200
    assert stacks.get(f"/api/stacks/{sid}", headers=auth["Amy"]).status_code == 200
    assert stacks.post(f"/api/stacks/{sid}/join", headers=auth["Amy"]).status_code == 200
    assert client.post(f"/api/parties/{pid}/leave", headers=auth["Amy"]).status_code == 200
    for method, path, kwargs in (
        ("get", f"/api/stacks/{sid}/jobs", {}),
        ("get", f"/api/stacks/{sid}/display-look", {}),
        ("post", f"/api/stacks/{sid}/jobs/job-left/cancel", {"json": {"reason": "left"}}),
        ("post", f"/api/stacks/{sid}/calibration/plan", {"json": {"kind": "flat", "rig": "asiair", "headers": []}}),
        ("post", f"/api/stacks/{sid}/quick_preview", {"content": b"SIMPLE  ="}),
        ("post", f"/api/stacks/{sid}/stretch/preview", {"json": {}}),
    ):
        denied = getattr(stacks, method)(path, headers=auth["Amy"], **kwargs)
        assert denied.status_code == 403, (path, denied.status_code, denied.text)
