"""Invite contract: format, hash, expiry, revoke, max uses, generic 410, 404, rate limit."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.invites import GENERIC, UNKNOWN, InviteBook, new_token, token_hash
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform


def _app(tmp_path):
    cfg = default_config()
    cfg["port"] = 32111
    cfg["disk_cap_gb"] = 0
    cfg["min_free_gb"] = 0
    save_config(tmp_path / "config.json", cfg)
    secrets = load_or_create_secrets(tmp_path / "secrets.json")
    state = build_state(
        root=tmp_path, config=cfg, secrets_data=secrets, port=32111, platform=FakePlatform(), stubs=True,
    )
    client = TestClient(create_app(state, mount_backend=False), base_url="http://127.0.0.1:32111")
    client.post("/host/api/session", json={"key": secrets["host_key"]})
    client.put("/host/api/party", json={"name": "Friday", "target": "M42"})
    return client, state


def test_token_format_and_hash_at_rest():
    token = new_token()
    assert token.startswith("spi_") and len(token) == 36
    assert "=" not in token
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    book = InviteBook(now=lambda: start)
    created = book.create(party_id=1, label="Sam", ttl_minutes=240, max_uses=10)
    assert not book.contains_plaintext(created["token"])
    assert book._by_id[created["id"]]["token_hash"] == token_hash(created["token"])


def test_expiry_revoke_max_uses_and_messages():
    moment = {"t": datetime(2026, 1, 1, tzinfo=timezone.utc)}
    book = InviteBook(now=lambda: moment["t"])
    created = book.create(party_id=1, ttl_minutes=5, max_uses=1)
    redeemed = book.redeem(created["token"], "Sam's laptop", 1, "ab12cd34ef56")
    assert book.token_usable(redeemed["token"])
    book.revoke(created["id"])
    assert book.token_usable(redeemed["token"])
    moment["t"] = moment["t"] + timedelta(seconds=11)
    assert not book.token_usable(redeemed["token"])
    try:
        book.redeem(created["token"], "Sam", 1, "ab12")
    except Exception as exc:
        assert exc.status == 410 and exc.detail == GENERIC and exc.reason == "revoked"
    else:
        raise AssertionError("revoked invite was accepted")

    moment["t"] = datetime(2026, 1, 1, tzinfo=timezone.utc)
    short = book.create(party_id=1, ttl_minutes=5, max_uses=2)
    moment["t"] = moment["t"] + timedelta(minutes=5)
    try:
        book.redeem(short["token"], "Sam", 1, "ab12")
    except Exception as exc:
        assert exc.status == 410 and exc.detail == GENERIC and exc.reason == "expired"
    else:
        raise AssertionError("expired invite was accepted")

    moment["t"] = datetime(2026, 1, 1, tzinfo=timezone.utc)
    once = book.create(party_id=1, ttl_minutes=30, max_uses=1)
    book.redeem(once["token"], "Sam", 1, "ab12")
    try:
        book.redeem(once["token"], "Sam", 1, "ab12")
    except Exception as exc:
        assert exc.reason == "exhausted" and exc.detail == GENERIC
    else:
        raise AssertionError("exhausted invite was accepted")

    try:
        book.redeem("spi_" + "a" * 32, "Sam", 1, "ab12")
    except Exception as exc:
        assert exc.status == 404 and exc.detail == UNKNOWN
    else:
        raise AssertionError("unknown invite was accepted")


def test_unknown_and_expired_both_hash_before_branching(monkeypatch):
    calls = {"n": 0}
    real = token_hash

    def counting(token: str) -> str:
        calls["n"] += 1
        return real(token)

    monkeypatch.setattr("host.core.invites.token_hash", counting)
    book = InviteBook()
    created = book.create(party_id=1, ttl_minutes=5, max_uses=1)
    book.revoke(created["id"])
    before = calls["n"]
    try:
        book.redeem(created["token"], "Sam", 1, "ab")
    except Exception:
        pass
    after_known = calls["n"]
    try:
        book.redeem("spi_" + "b" * 32, "Sam", 1, "ab")
    except Exception:
        pass
    assert after_known > before
    assert calls["n"] > after_known


def test_expiry_uses_expires_at_and_the_test_clock(monkeypatch, tmp_path):
    monkeypatch.setenv("STARPARTY_TEST_NOW", "1999-01-01T00:00:00Z")
    client, _state = _app(tmp_path)
    made = client.post("/host/api/invites", json={"ttl_minutes": 5})
    token = made.json()["token"]
    assert client.post("/host/api/public/redeem", json={"token": token, "device_name": "Sam"}).status_code == 200
    monkeypatch.setenv("STARPARTY_TEST_MODE", "1")
    monkeypatch.setenv("STARPARTY_TEST_NOW", "2026-06-01T00:00:00Z")
    client, _state = _app(tmp_path)
    made = client.post("/host/api/invites", json={"ttl_minutes": 5})
    token = made.json()["token"]
    assert made.json()["expires_at"] == "2026-06-01T00:05:00Z"
    monkeypatch.setenv("STARPARTY_TEST_NOW", "2026-06-01T00:05:00Z")
    expired = client.post("/host/api/public/redeem", json={"token": token, "device_name": "Sam"})
    assert expired.status_code == 410
    assert expired.json()["reason"] == "expired"


def test_admin_revoke_with_host_key(tmp_path):
    client, state = _app(tmp_path)
    made = client.post("/host/api/invites", json={"max_uses": 2})
    invite_id = made.json()["id"]
    token = made.json()["token"]
    listed = client.get("/host/api/invites").json()["invites"][0]
    assert listed["revoke_url"] == f"/host/api/invites/{invite_id}"
    bare = TestClient(client.app, base_url="http://127.0.0.1:32111")
    assert bare.delete(f"/host/api/invites/{invite_id}").status_code == 401
    revoked = bare.delete(
        f"/host/api/invites/{invite_id}",
        headers={"Authorization": f"Bearer {state.secrets['host_key']}"},
    )
    assert revoked.status_code == 200
    assert revoked.json() == {"ok": True}
    assert not any(row["id"] == invite_id and not row["revoked"] for row in state.invites.list_public())
    again = client.post("/host/api/public/redeem", json={"token": token, "device_name": "Sam"})
    assert again.status_code == 410
    assert again.json()["reason"] == "revoked"


def test_restore_at_five_seconds_keeps_the_device_and_at_fifteen_does_not():
    moment = {"t": datetime(2026, 1, 1, tzinfo=timezone.utc)}
    book = InviteBook(now=lambda: moment["t"])
    created = book.create(party_id=1, ttl_minutes=30, max_uses=2)
    redeemed = book.redeem(created["token"], "Sam's laptop", 1, "ab12cd34ef56")
    book.revoke(created["id"])
    moment["t"] = moment["t"] + timedelta(seconds=5)
    assert book.restore(created["id"])
    assert book.token_usable(redeemed["token"])
    book.revoke(created["id"])
    moment["t"] = moment["t"] + timedelta(seconds=15)
    assert book.restore(created["id"])
    assert not book.token_usable(redeemed["token"])


def test_http_redeem_404_410_and_rate_limit(tmp_path):
    client, state = _app(tmp_path)
    made = client.post("/host/api/invites", json={"label": "Sam", "ttl_minutes": 30, "max_uses": 1})
    token = made.json()["token"]
    ok = client.post("/host/api/public/redeem", json={"token": token, "device_name": "Sam's laptop"})
    assert ok.status_code == 200
    assert set(ok.json()) >= {"token", "user", "party_id", "stack_id", "expires_at"}
    device = ok.json()["token"]
    assert state.invites.token_usable(device)
    again = client.post("/host/api/public/redeem", json={"token": token, "device_name": "Sam"})
    assert again.status_code == 410
    assert again.json()["detail"] == GENERIC
    assert again.json()["reason"] == "exhausted"
    missing = client.post("/host/api/public/redeem", json={"token": "spi_" + "c" * 32, "device_name": "Sam"})
    assert missing.status_code == 404
    assert missing.json()["detail"] == UNKNOWN
    client.delete(f"/host/api/invites/{made.json()['id']}")
    assert state.invites.token_usable(device)

    fresh = client.post("/host/api/invites", json={"max_uses": 1}).json()["token"]
    repeated = "spi_" + "d" * 32
    # Unknown tokens share this client's IP bucket (the missing redeem above
    # already took one). They do not spend the real invite's bucket.
    for _ in range(9):
        assert client.post("/host/api/public/redeem", json={"token": repeated, "device_name": "x"}).status_code == 404
    blocked = client.post("/host/api/public/redeem", json={"token": repeated, "device_name": "x"})
    assert blocked.status_code == 429
    assert blocked.headers.get("retry-after")
    other = client.post("/host/api/public/redeem", json={"token": fresh, "device_name": "x"})
    assert other.status_code == 200
    joined = client.post("/host/api/invites", json={"max_uses": 1}).json()["token"]
    preview = client.get("/join", params={"invite": joined}, follow_redirects=False)
    assert preview.status_code == 200
    assert "Join" in preview.text
    assert "st_session" not in preview.headers.get("set-cookie", "")
    page = client.post("/join", data={"invite": joined}, follow_redirects=False)
    assert page.status_code == 302
    assert page.headers["location"].startswith("/party/")
    assert "st_session" in page.headers["set-cookie"]
