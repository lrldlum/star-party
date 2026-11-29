"""Every DESIGN.md 3.6 route returns the documented shape. No socket is bound."""

from __future__ import annotations

from fastapi.testclient import TestClient

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform

PORT = 32111


def _client(tmp_path):
    cfg = default_config()
    cfg["port"] = PORT
    cfg["disk_cap_gb"] = 0
    cfg["min_free_gb"] = 0
    save_config(tmp_path / "config.json", cfg)
    secrets = load_or_create_secrets(tmp_path / "secrets.json")
    state = build_state(
        root=tmp_path,
        config=cfg,
        secrets_data=secrets,
        port=PORT,
        platform=FakePlatform(),
        stubs=True,
    )
    app = create_app(state, mount_backend=False)
    client = TestClient(app, base_url=f"http://127.0.0.1:{PORT}")
    client.host_key = secrets["host_key"]
    client.state = state
    return client


def _auth(client: TestClient) -> TestClient:
    response = client.post("/host/api/session", json={"key": client.host_key})
    assert response.status_code == 200, response.text
    assert "sp_host" in response.headers["set-cookie"]
    assert response.json() == {"ok": True}
    return client


def test_public_health_and_start_page_show_the_port(tmp_path):
    client = _client(tmp_path)
    health = client.get("/health")
    assert health.status_code == 200
    body = {
        "ok": True,
        "app": "starparty-host",
        "version": "0.1.0",
        "api_version": 1,
        "mode": "host",
        "network": {"port": PORT},
    }
    assert health.json() == body
    same = client.get("/host/api/health")
    assert same.json() == body
    handlers = [
        route.endpoint
        for route in client.app.routes
        if getattr(route, "path", None) in {"/health", "/host/api/health"}
    ]
    assert len(handlers) == 2 and handlers[0] is handlers[1]
    page = client.get("/host/")
    assert page.status_code == 200
    assert str(PORT) in page.text
    assert "revokeInvite" in page.text
    assert client.get("/api/health").json()["ok"] is True


def test_admin_routes_require_the_host_and_reject_tunnel_headers(tmp_path):
    client = _client(tmp_path)
    assert client.get("/host/api/status").status_code == 401
    foreign = TestClient(client.app, base_url="http://evil.example")
    foreign.cookies = client.cookies
    assert foreign.get("/host/api/status").status_code == 403
    _auth(client)
    tunneled = client.get("/host/api/status", headers={"Cf-Connecting-Ip": "203.0.113.5"})
    assert tunneled.status_code == 403
    forwarded = client.get("/host/api/status", headers={"X-Forwarded-For": "203.0.113.5"})
    assert forwarded.status_code == 403


def test_route_shapes(tmp_path):
    client = _auth(_client(tmp_path))
    status = client.get("/host/api/status")
    assert status.status_code == 200
    body = status.json()
    for key in ("version", "api_version", "uptime_s", "mode", "party", "backend", "storage", "network", "asiair", "ingest", "stacks"):
        assert key in body
    assert body["network"]["port"] == PORT
    assert body["network"]["lan"]["enabled"] is False
    assert body["backend"]["active"] == "cpu"
    assert client.get("/host/api/party").json() == {"party": None}

    created = client.put("/host/api/party", json={"name": "Friday party", "target": "M42"})
    assert created.status_code == 200
    party = created.json()["party"]
    for key in ("id", "name", "stack_id", "target", "status", "members"):
        assert key in party
    assert party["status"] == "open"
    assert party["name"] == "Friday party"
    assert client.get("/host/api/party").json()["party"]["id"] == party["id"]

    connect = client.post("/host/api/asiair/connect", json={"manual_host": None})
    assert connect.status_code == 202
    assert connect.json()["state"] in {"searching", "connected", "reconnecting", "idle", "error"}
    assert "state" in client.get("/host/api/asiair").json()
    assert "state" in client.post("/host/api/asiair/disconnect", json={}).json()

    lan = client.post("/host/api/network/lan", json={"enabled": True, "address": None})
    assert lan.status_code == 200
    assert lan.json()["lan"]["chosen"] == "192.168.1.50"
    assert client.app and client.state.network.bind_addresses()[0] == ("127.0.0.1", PORT)
    tunnel = client.post("/host/api/network/tunnel", json={"enabled": True})
    assert tunnel.status_code == 202
    assert tunnel.json()["tunnel"]["state"] == "starting"

    qr = client.get("/host/api/qr", params={"text": "hello"})
    assert qr.status_code == 200
    assert qr.headers["content-type"].startswith("image/svg+xml")
    assert qr.text.startswith("<?xml")
    assert client.get("/host/api/qr", params={"text": "x" * 513}).status_code == 422

    invite = client.post("/host/api/invites", json={"label": "Sam", "ttl_minutes": 240, "max_uses": 10})
    assert invite.status_code == 201
    token = invite.json()["token"]
    assert token.startswith("spi_") and len(token) == 36
    assert set(invite.json()) >= {"id", "token", "label", "expires_at", "max_uses", "uses", "links"}
    listed = client.get("/host/api/invites").json()["invites"]
    assert listed and "token" not in listed[0]
    assert client.delete(f"/host/api/invites/{listed[0]['id']}").json() == {"ok": True}

    assert client.post("/host/api/party/end", json={}).json() == {"ok": True}
    assert client.post("/host/api/logout", json={}).json() == {"ok": True}
    assert client.get("/host/api/status").status_code == 401


def test_route_auth_enumeration(tmp_path):
    client = _client(tmp_path)
    allow = {
        ("GET", "/health"),
        ("GET", "/host/api/health"),
        ("POST", "/host/api/session"),
        ("GET", "/join"),
        ("POST", "/join"),
        ("POST", "/host/api/public/redeem"),
        ("GET", "/api/health"),
        ("GET", "/host"),
        ("GET", "/host/"),
    }
    checked = 0
    for route in client.app.routes:
        methods = getattr(route, "methods", None) or set()
        path = getattr(route, "path", "") or ""
        for method in sorted(methods - {"HEAD", "OPTIONS"}):
            body = {"json": {}} if method in {"POST", "PUT", "PATCH"} else {}
            if path.startswith("/host/{") or (method, path) in allow:
                response = client.request(method, "/host/" if path.startswith("/host/{") else path, **body)
                assert response.status_code < 500, (method, path, response.status_code)
                continue
            url = path.replace("{invite_id}", "inv_missing")
            response = client.request(method, url, **body)
            assert response.status_code in {401, 403, 404, 405, 422}, (method, path, response.status_code)
            checked += 1
    assert checked >= 8


def test_default_bind_list_is_loopback_only(tmp_path):
    client = _client(tmp_path)
    assert client.state.network.bind_addresses() == [("127.0.0.1", PORT)]
    client.state.network.set_lan_mode(True)
    assert client.state.network.bind_addresses() == [("127.0.0.1", PORT), ("192.168.1.50", PORT)]
    client.state.network.set_lan_mode(False)
    assert client.state.network.bind_addresses() == [("127.0.0.1", PORT)]
