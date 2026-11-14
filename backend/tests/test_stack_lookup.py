"""GET /api/stacks?party_id=N: how the phone finds where its ASIAIR subs go."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from app import engine_routes


def _who(request: Request) -> dict:
    uid = request.headers.get("x-test-user")
    if not uid:
        raise HTTPException(401, "Sign in first.")
    return {"id": uid, "name": uid.title()}


def test_lookup_by_party(tmp_path, monkeypatch):
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    c = TestClient(app)
    assert c.get("/api/stacks?party_id=7").status_code == 401
    assert c.get("/api/stacks?party_id=7", headers={"x-test-user": "amy"}).json() == {"stacks": []}
    a = c.post("/api/stacks", json={"name": "M42", "party_id": 7}, headers={"x-test-user": "justin"}).json()
    c.post("/api/stacks", json={"name": "Other", "party_id": 8}, headers={"x-test-user": "justin"})
    got = c.get("/api/stacks?party_id=7", headers={"x-test-user": "amy"}).json()["stacks"]
    assert [s["id"] for s in got] == [a["id"]]
    assert got[0]["joined"] is False and got[0]["accepted"] == 0
    c.post(f"/api/stacks/{a['id']}/join", headers={"x-test-user": "amy"})
    assert c.get("/api/stacks?party_id=7", headers={"x-test-user": "amy"}).json()["stacks"][0]["joined"] is True
    assert len(c.get("/api/stacks", headers={"x-test-user": "amy"}).json()["stacks"]) == 2
