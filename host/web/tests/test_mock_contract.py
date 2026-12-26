"""Mock routes match DESIGN.md 3.6 shapes. No browser required."""

from __future__ import annotations

import socket
from typing import Any

from host.web.tests.support import as_json, call, load_server, sign_in

SCENARIOS = (
    "idle",
    "searching",
    "connected",
    "frames_ticking",
    "reconnecting",
    "error",
    "disk_full",
    "invite_revoked",
    "cpu_fallback",
    "metal",
    "tunnel_error",
    "status_error",
    "no_party",
    "no_addresses",
)

ASIAIR_KEYS = {
    "state",
    "address",
    "via",
    "share",
    "shares",
    "frames_seen_new",
    "frames_pulled",
    "frames_skipped_calibration",
    "frames_skipped_duplicate",
    "last_frame_at",
    "current_file",
    "current_bytes",
    "current_total",
    "reconnect_attempt",
    "next_retry_in_s",
    "paused_reason",
    "last_error",
    "steps",
}
STATUS_KEYS = {
    "version",
    "api_version",
    "uptime_s",
    "mode",
    "party",
    "backend",
    "storage",
    "network",
    "asiair",
    "ingest",
    "stacks",
}
BACKEND_KEYS = {"requested", "active", "gpu_name", "reason", "max_concurrent_stacks"}
STORAGE_KEYS = {"data_dir", "used_bytes", "cap_bytes", "free_bytes", "full", "full_reason"}
LAN_KEYS = {"enabled", "addresses", "chosen", "url"}
TUNNEL_KEYS = {"state", "url", "error", "restarts"}
INGEST_KEYS = {
    "frames_pulled",
    "frames_uploaded",
    "frames_received_from_guests",
    "last_frame_at",
    "queue",
    "paused_reason",
    "last_error",
}
STACK_KEYS = {"stack_id", "party_id", "subs", "preview_url"}
PARTY_KEYS = {"id", "name", "stack_id", "status", "members"}
INVITE_KEYS = {"id", "label", "created_at", "expires_at", "max_uses", "uses", "revoked", "state"}
ADMIN = (
    ("GET", "/host/api/status", None),
    ("GET", "/host/api/party", None),
    ("PUT", "/host/api/party", {"name": "Friday party", "target": "M42"}),
    ("POST", "/host/api/party/end", None),
    ("POST", "/host/api/asiair/connect", {"manual_host": None}),
    ("POST", "/host/api/asiair/disconnect", None),
    ("GET", "/host/api/asiair", None),
    ("POST", "/host/api/network/lan", {"enabled": False, "address": None}),
    ("POST", "/host/api/network/tunnel", {"enabled": False}),
    ("GET", "/host/api/qr?text=hello", None),
    ("POST", "/host/api/invites", {"label": "Sam"}),
    ("GET", "/host/api/invites", None),
    ("DELETE", "/host/api/invites/inv_missing", None),
    ("POST", "/host/api/logout", None),
)


def _need(body: dict[str, Any], keys: set[str], name: str) -> None:
    missing = keys - set(body)
    if missing:
        raise AssertionError(f"{name} missing {sorted(missing)}")


def test_health_and_static_page_are_public(mock) -> None:
    status, _, raw = call(mock.base, "GET", "/host/api/health")
    assert status == 200
    body = as_json(raw)
    assert body == {
        "ok": True,
        "app": "starparty-host",
        "version": "0.1.0",
        "api_version": 1,
        "mode": "host",
    }
    status, headers, raw = call(mock.base, "GET", "/host/")
    assert status == 200
    assert "text/html" in headers["Content-Type"]
    assert b"Connect to ASIAIR" in raw
    status, _, _ = call(mock.base, "GET", "/host/css/../../mock/server.py")
    assert status == 404
    status, _, _ = call(mock.base, "GET", "/host/css/%2e%2e/%2e%2e/mock/server.py")
    assert status == 404


def test_admin_routes_reject_a_missing_session(mock) -> None:
    for method, path, body in ADMIN:
        status, _, raw = call(mock.base, method, path, body)
        assert status == 401, path
        assert "detail" in as_json(raw)


def test_session_cookie_and_bad_key(mock, capsys) -> None:
    status, _, raw = call(mock.base, "POST", "/host/api/session", {"key": "wrong-key"})
    assert status == 401
    assert "recognized" in as_json(raw)["detail"]
    cookie = sign_in(mock)
    assert mock.fixture_key not in cookie
    logged = mock.requests()
    session_logs = [item for item in logged if item["path"] == "/host/api/session"]
    assert session_logs[-1]["body"]["key"] == "<redacted>"
    captured = capsys.readouterr()
    assert mock.fixture_key not in captured.out
    assert mock.fixture_key not in captured.err
    status, _, raw = call(mock.base, "GET", "/host/api/status", cookie=cookie)
    assert status == 200
    mock.app.sessions[cookie] = 0
    status, _, _ = call(mock.base, "GET", "/host/api/status", cookie=cookie)
    assert status == 401


def test_status_shape_for_each_scenario(mock) -> None:
    cookie = sign_in(mock)
    for name in SCENARIOS:
        mock.set_scenario(name)
        status, _, raw = call(mock.base, "GET", "/host/api/status", cookie=cookie)
        if name == "status_error":
            assert status == 500
            assert as_json(raw)["detail"]
            continue
        assert status == 200, name
        body = as_json(raw)
        _need(body, STATUS_KEYS, name)
        _need(body["backend"], BACKEND_KEYS, name)
        _need(body["storage"], STORAGE_KEYS, name)
        _need(body["network"]["lan"], LAN_KEYS, name)
        _need(body["network"]["tunnel"], TUNNEL_KEYS, name)
        _need(body["asiair"], ASIAIR_KEYS, name)
        _need(body["ingest"], INGEST_KEYS, name)
        assert body["mode"] == "host"
        assert body["api_version"] == 1
        assert body["backend"]["active"] in {"cpu", "cuda", "mps", "metal"}
        for stack in body["stacks"]:
            _need(stack, STACK_KEYS, name)
        if body["party"] is not None:
            _need(body["party"], PARTY_KEYS, name)


def test_named_scenarios_carry_plain_words(mock) -> None:
    cookie = sign_in(mock)
    mock.set_scenario("error")
    body = as_json(call(mock.base, "GET", "/host/api/status", cookie=cookie)[2])
    assert body["asiair"]["state"] == "error"
    assert "Cannot see an ASIAIR" in body["asiair"]["last_error"]
    mock.set_scenario("disk_full")
    body = as_json(call(mock.base, "GET", "/host/api/status", cookie=cookie)[2])
    assert body["storage"]["full"] is True
    assert "disk is full" in body["storage"]["full_reason"]
    assert body["ingest"]["paused_reason"] == "disk_full"
    assert body["asiair"]["paused_reason"] == "disk_full"
    mock.set_scenario("cpu_fallback")
    body = as_json(call(mock.base, "GET", "/host/api/status", cookie=cookie)[2])
    assert body["backend"]["active"] == "cpu"
    assert "CPU" in body["backend"]["reason"]
    mock.set_scenario("metal")
    body = as_json(call(mock.base, "GET", "/host/api/status", cookie=cookie)[2])
    assert body["backend"]["active"] == "metal"
    assert body["backend"]["gpu_name"] == "Apple M1"
    assert body["network"]["hints"]["local_network"]
    mock.set_scenario("frames_ticking")
    first = as_json(call(mock.base, "GET", "/host/api/status", cookie=cookie)[2])
    second = as_json(call(mock.base, "GET", "/host/api/status", cookie=cookie)[2])
    assert second["asiair"]["frames_pulled"] == first["asiair"]["frames_pulled"] + 1
    assert second["stacks"][0]["subs"] == first["stacks"][0]["subs"] + 1
    mock.set_scenario("invite_revoked")
    listed = as_json(call(mock.base, "GET", "/host/api/invites", cookie=cookie)[2])
    assert listed["invites"][0]["state"] == "revoked"
    assert "token" not in listed["invites"][0]


def test_connect_lan_tunnel_party_and_invites(mock) -> None:
    cookie = sign_in(mock)
    status, _, raw = call(
        mock.base,
        "POST",
        "/host/api/asiair/connect",
        {"manual_host": None},
        cookie,
    )
    assert status == 202
    assert as_json(raw)["state"] == "searching"
    status, _, raw = call(
        mock.base,
        "POST",
        "/host/api/asiair/connect",
        {"manual_host": "10.0.0.1/EMMC"},
        cookie,
    )
    assert status == 422
    assert "share path" in as_json(raw)["detail"]
    status, _, raw = call(
        mock.base,
        "POST",
        "/host/api/asiair/connect",
        {"manual_host": "10.0.0.1"},
        cookie,
    )
    assert status == 202
    assert as_json(raw)["address"] == "10.0.0.1"
    assert as_json(raw)["via"] == "manual"
    mock.set_scenario("no_addresses")
    status, _, raw = call(
        mock.base,
        "POST",
        "/host/api/network/lan",
        {"enabled": True, "address": None},
        cookie,
    )
    assert status == 409
    assert "private" in as_json(raw)["detail"]
    mock.set_scenario("idle")
    status, _, raw = call(
        mock.base,
        "POST",
        "/host/api/network/lan",
        {"enabled": True, "address": "10.0.0.5"},
        cookie,
    )
    assert status == 200
    lan = as_json(raw)["lan"]
    _need(lan, LAN_KEYS, "lan")
    assert lan["chosen"] == "10.0.0.5"
    assert lan["url"].endswith(":8741")
    assert "invite=" not in lan["url"]
    status, _, raw = call(
        mock.base,
        "POST",
        "/host/api/network/tunnel",
        {"enabled": True},
        cookie,
    )
    assert status == 202
    assert as_json(raw)["tunnel"]["state"] == "starting"
    mock.set_scenario("no_party")
    status, _, raw = call(
        mock.base,
        "PUT",
        "/host/api/party",
        {"name": "Saturday party", "target": "NGC 224"},
        cookie,
    )
    assert status == 200
    party = as_json(raw)["party"]
    assert party["name"] == "Saturday party"
    assert party["target"] == "NGC 224"
    assert party["status"] == "open"
    status, _, raw = call(
        mock.base,
        "POST",
        "/host/api/invites",
        {"label": "Sam", "ttl_minutes": 4, "max_uses": 10},
        cookie,
    )
    assert status == 422
    status, _, raw = call(
        mock.base,
        "POST",
        "/host/api/invites",
        {"label": "Sam", "ttl_minutes": 240, "max_uses": 10},
        cookie,
    )
    assert status == 201
    created = as_json(raw)
    assert created["token"].startswith("spi_")
    assert len(created["token"]) == 36
    assert set(created["links"]) == {"lan", "tunnel"}
    listed = as_json(call(mock.base, "GET", "/host/api/invites", cookie=cookie)[2])
    assert created["token"] not in str(listed)
    assert listed["invites"][0]["state"] == "active"
    status, _, raw = call(
        mock.base,
        "DELETE",
        f"/host/api/invites/{created['id']}",
        cookie=cookie,
    )
    assert status == 200
    listed = as_json(call(mock.base, "GET", "/host/api/invites", cookie=cookie)[2])
    assert listed["invites"][0]["state"] == "revoked"
    status, headers, raw = call(mock.base, "GET", "/host/api/qr?text=hello", cookie=cookie)
    assert status == 200
    assert "image/svg+xml" in headers["Content-Type"]
    assert raw.startswith(b"<svg")
    status, _, _ = call(mock.base, "GET", "/host/api/qr?text=" + ("x" * 513), cookie=cookie)
    assert status == 422


def test_close_releases_the_port() -> None:
    running = load_server().serve()
    port = running.httpd.server_address[1]
    running.close()
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", port))
    finally:
        sock.close()
