"""Phone telemetry: optional auth, install id, secret scrubbing, size/rate caps, box-only reads."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import diag_routes
from app.db import Base
from app.models import User
from app.security import user_token


@pytest.fixture()
def env(monkeypatch, tmp_path):
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(diag_routes, "session", Session)
    monkeypatch.setattr(diag_routes, "_path", lambda: tmp_path / "events.jsonl")
    diag_routes._hits.clear()
    db = Session()
    u = User(email="diag@example.com", password_hash="x", display_name="Diag")
    db.add(u)
    db.commit()
    app = FastAPI()
    app.include_router(diag_routes.router)
    return TestClient(app), u, tmp_path


def ev(stage, **kw):
    return {"ts": "2026-11-21T20:00:00Z", "stage": stage, "build": "1.0(5)", "platform": "ios 18", "jobId": "job-1", **kw}


def test_post_without_auth_keeps_install_id_and_scrubs_secrets(env):
    c, _u, tmp = env
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJ1aWQiOjF9.sig"
    r = c.post("/api/diag/events", json={"install_id": "i-abc-123", "events": [
        ev("read_progress", file="Light_1.fit", bytes=5_000_000, total=52_000_000, mbps=3.1),
        ev("http_401", tokenSent=True, token=jwt, authorization=f"Bearer {jwt}", error=f"bad Bearer {jwt}"),
    ]})
    assert r.status_code == 200 and r.json()["stored"] == 2
    text = (tmp / "events.jsonl").read_text()
    assert "eyJ" not in text and "sig" not in text.replace("signal", "")
    got = c.get("/api/diag/events").json()["events"]
    assert got[0]["install_id"] == "i-abc-123" and got[0]["user_id"] is None and got[0]["mbps"] == 3.1
    assert got[1]["tokenSent"] is True and "token" not in got[1] and "authorization" not in got[1]


def test_valid_token_ties_events_to_user(env):
    c, u, _ = env
    r = c.post("/api/diag/events", headers={"Authorization": f"Bearer {user_token(u.id)}"}, json={"install_id": "i-1", "events": [ev("login_ok")]})
    assert r.status_code == 200
    assert c.get("/api/diag/events?stage=login_ok").json()["events"][0]["user_id"] == u.id
    # A bad token is not an error: the events still land, unattributed.
    r = c.post("/api/diag/events", headers={"Authorization": "Bearer nope"}, json={"install_id": "i-1", "events": [ev("x")]})
    assert r.status_code == 200
    assert c.get("/api/diag/events?stage=x").json()["events"][0]["user_id"] is None


def test_caps_and_rate_limit(env):
    c, _u, _ = env
    assert c.post("/api/diag/events", content=b"{" + b" " * (300 * 1024) + b"}", headers={"content-type": "application/json"}).status_code == 413
    r = c.post("/api/diag/events", json={"install_id": "i-cap", "events": [ev("e")] * 250})
    assert r.json()["stored"] == 100
    codes = [c.post("/api/diag/events", json={"install_id": "i-rate", "events": [ev("e")]}).status_code for _ in range(70)]
    assert 429 in codes


def test_get_is_box_only(env):
    c, _u, _ = env
    assert c.get("/api/diag/events", headers={"cf-connecting-ip": "1.2.3.4"}).status_code == 403
    assert c.get("/api/diag/events", headers={"cf-ray": "abc"}).status_code == 403
    assert c.get("/api/diag/events").status_code == 200
    lan = TestClient(c.app, client=("10.0.0.8", 40000))
    docker = TestClient(c.app, client=("172.18.0.2", 40000))
    assert lan.get("/api/diag/events").status_code == 403
    assert docker.get("/api/diag/events").status_code == 403


def test_since_filter(env):
    c, _u, _ = env
    c.post("/api/diag/events", json={"install_id": "i-s", "events": [ev("old", ts="2026-01-01T00:00:00Z")]})
    assert c.get("/api/diag/events?since=2999-01-01").json()["count"] == 0
