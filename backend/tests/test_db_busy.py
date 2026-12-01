"""A locked sqlite database is 503, and last_seen is not rewritten on every reconnect."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.db import DbBusyMiddleware
from app.security import _touch_last_seen


def test_a_lock_before_the_body_is_retried_and_one_after_is_503():
    app = FastAPI()
    app.add_middleware(DbBusyMiddleware)
    calls = {"before": 0, "after": 0}

    @app.get("/before")
    def before():
        calls["before"] += 1
        if calls["before"] == 1:
            raise OperationalError("SELECT", {}, Exception("database is locked"))
        return {"ok": True}

    @app.post("/after")
    async def after(request: Request):
        await request.body()
        calls["after"] += 1
        raise OperationalError("UPDATE", {}, Exception("database is locked"))

    client = TestClient(app, raise_server_exceptions=False)
    early = client.get("/before")
    assert early.status_code == 200, early.text
    assert calls["before"] == 2
    late = client.post("/after", content=b"already-read")
    assert late.status_code == 503, late.text
    assert late.headers["retry-after"] == "2"
    assert calls["after"] == 1


def test_a_locked_database_answers_503_not_500():
    app = FastAPI()
    app.add_middleware(DbBusyMiddleware)

    @app.get("/boom")
    def boom():
        raise OperationalError("UPDATE devices", {}, Exception("database is locked"))

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/boom")
    assert response.status_code == 503, response.text
    assert response.headers["retry-after"] == "2"
    assert "500" not in response.text


def test_unable_to_open_the_database_and_emfile_are_503():
    import errno

    app = FastAPI()
    app.add_middleware(DbBusyMiddleware)

    @app.get("/open")
    def cannot_open():
        raise OperationalError("SELECT", {}, Exception("unable to open database file"))

    @app.get("/fds")
    def too_many():
        raise OSError(errno.EMFILE, "Too many open files")

    client = TestClient(app, raise_server_exceptions=False)
    for path in ("/open", "/fds"):
        response = client.get(path)
        assert response.status_code == 503, response.text
        assert response.headers["retry-after"] == "2"


def test_a_gone_party_socket_close_does_not_raise():
    import asyncio

    from app.party_routes import _close_quietly

    class Gone:
        async def close(self, code: int = 1000):
            raise RuntimeError("already gone")

    asyncio.run(_close_quietly(Gone(), 4403))


def test_last_seen_is_not_rewritten_within_a_minute():
    now = datetime.now(timezone.utc)
    device = SimpleNamespace(last_seen=now - timedelta(seconds=10))
    _touch_last_seen(device, now)
    assert device.last_seen == now - timedelta(seconds=10)
    _touch_last_seen(device, now + timedelta(seconds=70))
    assert device.last_seen == now + timedelta(seconds=70)
