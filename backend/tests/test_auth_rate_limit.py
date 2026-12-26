"""Login, signup, and /api/pair return 429 after too many attempts."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import auth_rate_limit
from app.main import app


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("STARPARTY_AUTH_RATE_LIMIT", "1")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "rate.sqlite"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.config import get_settings
    from app import db as app_db

    get_settings.cache_clear()
    app_db._engine_obj = None
    app_db.SessionLocal = None
    from app.db import init_db
    init_db()
    auth_rate_limit.reset()
    yield TestClient(app)
    auth_rate_limit.reset()
    get_settings.cache_clear()


def test_login_rate_limit_returns_429(client):
    last = None
    for i in range(auth_rate_limit.LIMITS["login_account"] + 2):
        last = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"})
        if last.status_code == 429:
            break
    assert last is not None and last.status_code == 429
    assert last.headers.get("retry-after")


def test_signup_rate_limit_returns_429(client):
    last = None
    for i in range(auth_rate_limit.LIMITS["signup_ip"] + 2):
        last = client.post("/api/auth/signup", json={
            "email": f"rate-{i}@example.com",
            "password": "long-enough",
            "display_name": f"Rate {i}",
            "share_consent": True,
        })
        if last.status_code == 429:
            break
    assert last is not None and last.status_code == 429


def test_pair_rate_limit_returns_429(client):
    last = None
    for _ in range(auth_rate_limit.LIMITS["pair_ip"] + 2):
        last = client.post("/api/pair", json={"code": "ABCD2345", "device_name": "bridge"})
        if last.status_code == 429:
            break
    assert last is not None and last.status_code == 429


def test_spoofed_cf_connecting_ip_on_a_direct_connection_still_hits_429(client):
    last = None
    for i in range(auth_rate_limit.LIMITS["login_ip"] + 2):
        last = client.post(
            "/api/auth/login",
            json={"email": f"spoof-{i}@example.com", "password": "wrong-password"},
            headers={"CF-Connecting-IP": f"203.0.113.{i + 1}", "X-Forwarded-For": f"198.51.100.{i + 1}"},
        )
        if last.status_code == 429:
            break
    assert last is not None and last.status_code == 429


def test_disabled_limiter_does_not_block_a_burst(monkeypatch, tmp_path):
    monkeypatch.setenv("STARPARTY_AUTH_RATE_LIMIT", "0")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "rate-off.sqlite"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data-off"))
    from app.config import get_settings
    from app import db as app_db

    get_settings.cache_clear()
    app_db._engine_obj = None
    app_db.SessionLocal = None
    from app.db import init_db
    init_db()
    auth_rate_limit.reset()
    c = TestClient(app)
    codes = [c.post("/api/auth/login", json={"email": "nobody@example.com", "password": "x"}).status_code
             for _ in range(12)]
    assert 429 not in codes


def _spoof_burst(c, action_limit, path, body):
    codes = []
    for i in range(action_limit + 2):
        codes.append(c.post(
            path,
            json=body(i),
            headers={"CF-Connecting-IP": f"203.0.113.{i + 1}", "X-Forwarded-For": f"198.51.100.{i + 1}"},
        ).status_code)
    return codes


def _login_body(i):
    return {"email": f"loopback-spoof-{i}@example.com", "password": "wrong-password"}


def test_direct_loopback_without_tunnel_port_ignores_spoofed_forwarded_ip(client, monkeypatch):
    """QA M-1: a direct 127.0.0.1 caller must not escape the per-IP limit by rotating headers."""
    monkeypatch.delenv("STARPARTY_TUNNEL_ORIGIN_PORT", raising=False)
    monkeypatch.delenv("STARPARTY_TRUST_FORWARDED_HEADERS", raising=False)
    direct = TestClient(app, client=("127.0.0.1", 40100))
    codes = _spoof_burst(direct, auth_rate_limit.LIMITS["login_ip"], "/api/auth/login", _login_body)
    assert 429 in codes, codes
    auth_rate_limit.reset()
    codes = _spoof_burst(direct, auth_rate_limit.LIMITS["signup_ip"], "/api/auth/signup", lambda i: {
        "email": f"loopback-signup-{i}@example.com", "password": "long-enough",
        "display_name": f"Loop {i}", "share_consent": True,
    })
    assert 429 in codes, codes
    auth_rate_limit.reset()
    codes = _spoof_burst(direct, auth_rate_limit.LIMITS["pair_ip"], "/api/pair", lambda i: {"code": "ABCD2345", "device_name": "bridge"})
    assert 429 in codes, codes


def test_loopback_on_other_port_than_tunnel_origin_ignores_spoofed_header(client, monkeypatch):
    monkeypatch.setenv("STARPARTY_TUNNEL_ORIGIN_PORT", "8742")
    monkeypatch.delenv("STARPARTY_TRUST_FORWARDED_HEADERS", raising=False)
    # TestClient requests arrive on server port 80, not the tunnel origin.
    direct = TestClient(app, client=("127.0.0.1", 40100))
    codes = _spoof_burst(direct, auth_rate_limit.LIMITS["login_ip"], "/api/auth/login", _login_body)
    assert 429 in codes, codes


def test_tunnel_origin_port_still_trusts_cf_connecting_ip(client, monkeypatch):
    monkeypatch.setenv("STARPARTY_TUNNEL_ORIGIN_PORT", "80")
    monkeypatch.delenv("STARPARTY_TRUST_FORWARDED_HEADERS", raising=False)
    tunnel = TestClient(app, client=("127.0.0.1", 40100))
    codes = _spoof_burst(tunnel, auth_rate_limit.LIMITS["login_ip"], "/api/auth/login", _login_body)
    assert 429 not in codes, codes


def test_explicit_trusted_proxy_flag_trusts_forwarded_ip_from_loopback_only(client, monkeypatch):
    monkeypatch.delenv("STARPARTY_TUNNEL_ORIGIN_PORT", raising=False)
    monkeypatch.setenv("STARPARTY_TRUST_FORWARDED_HEADERS", "1")
    local = TestClient(app, client=("127.0.0.1", 40100))
    codes = _spoof_burst(local, auth_rate_limit.LIMITS["login_ip"], "/api/auth/login", _login_body)
    assert 429 not in codes, codes
    auth_rate_limit.reset()
    remote = TestClient(app, client=("192.0.2.10", 40100))
    codes = _spoof_burst(remote, auth_rate_limit.LIMITS["login_ip"], "/api/auth/login", _login_body)
    assert 429 in codes, codes
