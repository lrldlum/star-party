"""A locked sqlite database is 503, and last_seen is not rewritten on every reconnect."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.db import DbBusyMiddleware
from app.security import _touch_last_seen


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


def test_last_seen_is_not_rewritten_within_a_minute():
    now = datetime.now(timezone.utc)
    device = SimpleNamespace(last_seen=now - timedelta(seconds=10))
    _touch_last_seen(device, now)
    assert device.last_seen == now - timedelta(seconds=10)
    _touch_last_seen(device, now + timedelta(seconds=70))
    assert device.last_seen == now + timedelta(seconds=70)
