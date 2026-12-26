"""Login, signup, and /api/pair return 429 after too many attempts."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import auth_rate_limit
from app.main import app

REPO = Path(__file__).resolve().parents[2]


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


def _loopback_client():
    return TestClient(app, client=("127.0.0.1", 50000))


def _burst_until_429(client, path, payload, limit, headers_for):
    last = None
    for i in range(limit + 2):
        last = client.post(path, json=payload(i), headers=headers_for(i))
        if last.status_code == 429:
            break
    return last


def test_loopback_peer_spoofed_headers_still_hit_429_when_tunnel_port_unset(client, monkeypatch):
    monkeypatch.delenv("STARPARTY_TUNNEL_ORIGIN_PORT", raising=False)
    monkeypatch.delenv("STARPARTY_TRUST_FORWARDED_HEADERS", raising=False)
    loopback = _loopback_client()
    spoof = lambda i: {"CF-Connecting-IP": f"203.0.113.{i + 1}", "X-Forwarded-For": f"198.51.100.{i + 1}"}

    login = _burst_until_429(
        loopback, "/api/auth/login",
        lambda i: {"email": f"lb-login-{i}@example.com", "password": "wrong-password"},
        auth_rate_limit.LIMITS["login_ip"], spoof,
    )
    assert login is not None and login.status_code == 429

    auth_rate_limit.reset()
    signup = _burst_until_429(
        loopback, "/api/auth/signup",
        lambda i: {"email": f"lb-signup-{i}@example.com", "password": "long-enough",
                   "display_name": f"LB {i}", "share_consent": True},
        auth_rate_limit.LIMITS["signup_ip"], spoof,
    )
    assert signup is not None and signup.status_code == 429

    auth_rate_limit.reset()
    pair = _burst_until_429(
        loopback, "/api/pair",
        lambda i: {"code": f"ABCD23{i:02d}", "device_name": "bridge"},
        auth_rate_limit.LIMITS["pair_ip"], spoof,
    )
    assert pair is not None and pair.status_code == 429


def test_matching_tunnel_origin_port_trusts_forwarded_headers(client, monkeypatch):
    monkeypatch.setenv("STARPARTY_TUNNEL_ORIGIN_PORT", "80")
    monkeypatch.delenv("STARPARTY_TRUST_FORWARDED_HEADERS", raising=False)
    loopback = _loopback_client()
    codes = []
    for i in range(auth_rate_limit.LIMITS["login_ip"] + 2):
        codes.append(loopback.post(
            "/api/auth/login",
            json={"email": f"tun-{i}@example.com", "password": "wrong-password"},
            headers={"CF-Connecting-IP": f"203.0.113.{i + 1}"},
        ).status_code)
    assert 429 not in codes


def test_explicit_trust_flag_honors_forwarded_headers(client, monkeypatch):
    monkeypatch.delenv("STARPARTY_TUNNEL_ORIGIN_PORT", raising=False)
    monkeypatch.setenv("STARPARTY_TRUST_FORWARDED_HEADERS", "1")
    loopback = _loopback_client()
    codes = []
    for i in range(auth_rate_limit.LIMITS["login_ip"] + 2):
        codes.append(loopback.post(
            "/api/auth/login",
            json={"email": f"flag-{i}@example.com", "password": "wrong-password"},
            headers={"CF-Connecting-IP": f"198.51.100.{i + 1}"},
        ).status_code)
    assert 429 not in codes


def test_dockerfile_disables_uvicorn_proxy_headers():
    text = (REPO / "Dockerfile").read_text()
    assert "--no-proxy-headers" in text
    assert 'FORWARDED_ALLOW_IPS=""' in text


def test_real_uvicorn_rotating_forwarded_headers_still_hit_429(tmp_path):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO / "backend") + os.pathsep + str(REPO)
    env["STARPARTY_AUTH_RATE_LIMIT"] = "1"
    env.pop("STARPARTY_TUNNEL_ORIGIN_PORT", None)
    env.pop("STARPARTY_TRUST_FORWARDED_HEADERS", None)
    env["FORWARDED_ALLOW_IPS"] = ""
    env["DATABASE_URL"] = "sqlite:///" + str(tmp_path / "uvicorn-rate.sqlite")
    env["DATA_DIR"] = str(tmp_path / "uvicorn-data")
    env["JWT_SECRET"] = env.get("JWT_SECRET") or "test-only-jwt-secret-0123456789abcdef0123456789abcdef"
    env["STORAGE_BACKEND"] = "local"
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app",
         "--host", "127.0.0.1", "--port", str(port), "--no-proxy-headers"],
        cwd=str(REPO / "backend"),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.time() + 20
        last_error = None
        while time.time() < deadline:
            if proc.poll() is not None:
                err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", "replace")
                raise AssertionError(f"uvicorn exited early: {err}")
            try:
                health = httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=0.5)
                if health.status_code == 200:
                    break
            except Exception as exc:  # noqa: BLE001
                last_error = exc
            time.sleep(0.1)
        else:
            raise AssertionError(f"uvicorn did not become ready: {last_error}")

        last = None
        for i in range(auth_rate_limit.LIMITS["login_ip"] + 2):
            last = httpx.post(
                f"http://127.0.0.1:{port}/api/auth/login",
                json={"email": f"uv-{i}@example.com", "password": "wrong-password"},
                headers={
                    "X-Forwarded-For": f"198.51.100.{i + 1}",
                    "CF-Connecting-IP": f"203.0.113.{i + 1}",
                },
                timeout=5.0,
            )
            if last.status_code == 429:
                break
        assert last is not None and last.status_code == 429, getattr(last, "text", last)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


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
