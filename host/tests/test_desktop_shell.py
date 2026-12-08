"""The native desktop window gets the iPhone UI, and the host key never has to be pasted.

A browser on this computer still lands on the host page. Tunnel traffic does not
get a desktop session. These checks failed while GET / on this PC always
redirected to /host/ and /api/auth/desktop did not exist.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform

PORT = 32111


def _client(tmp_path, monkeypatch):
    root = tmp_path / "home"
    data = root / "data"
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOST_MODE", "1")
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-not-the-default")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str((data / "db" / "host.sqlite").resolve()))
    monkeypatch.setenv("DATA_DIR", str(data.resolve()))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("STACK_BACKEND", "cpu")
    from app.config import get_settings
    get_settings.cache_clear()
    cfg = default_config()
    cfg["port"] = PORT
    cfg["disk_cap_gb"] = 0
    cfg["min_free_gb"] = 0
    save_config(root / "config.json", cfg)
    secrets = load_or_create_secrets(root / "secrets.json")
    state = build_state(
        root=root, config=cfg, secrets_data=secrets, port=PORT, platform=FakePlatform(), stubs=True,
        data_dir=data,
    )
    app = create_app(state, mount_backend=False)
    client = TestClient(app, base_url=f"http://127.0.0.1:{PORT}")
    client.host_key = secrets["host_key"]
    return client


def test_desktop_window_gets_the_phone_ui_not_the_host_page(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    plain = client.get("/", follow_redirects=False)
    assert plain.status_code == 302
    assert plain.headers["location"].rstrip("/").endswith("/host")

    phone = client.get("/", headers={"X-StarParty-Desktop": "1"}, follow_redirects=False)
    assert phone.status_code == 200, phone.status_code
    assert "starparty-desktop" in phone.text
    assert "__STARPARTY_DESKTOP__" in phone.text
    assert "st_boot" in phone.text
    assert 'id="root"' in phone.text
    assert "__STARPARTY_SAME_ORIGIN__" in phone.text
    assert 'data-testid="desktop-sidebar"' in phone.text
    assert 'content="desktop"' in phone.text
    assert "max-width:390px" not in phone.text
    assert "bg_app_starfield_dim" in phone.text
    assert 'role="tablist"' in phone.text or "[role=\"tablist\"]" in phone.text
    assert "Host key" not in phone.text
    assert client.host_key not in phone.text
    assert phone.headers.get("location") in {None, ""}

    tunneled = client.get(
        "/",
        headers={"X-StarParty-Desktop": "1", "Cf-Connecting-Ip": "203.0.113.9"},
        follow_redirects=False,
    )
    assert "starparty-desktop" not in tunneled.text
    assert client.host_key not in tunneled.text


def test_desktop_auth_reads_the_host_key_and_opens_a_party(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    from app.party_routes import router as party_router
    client.app.include_router(party_router)

    hidden = client.post("/api/auth/desktop", json={"key": client.host_key})
    assert hidden.status_code == 404

    refused = client.post(
        "/api/auth/desktop",
        json={"key": client.host_key},
        headers={"X-StarParty-Desktop": "1", "Cf-Connecting-Ip": "203.0.113.9"},
    )
    assert refused.status_code == 403
    assert "token" not in refused.text
    assert client.host_key not in refused.text

    wrong = client.post(
        "/api/auth/desktop",
        json={"key": "not-the-key"},
        headers={"X-StarParty-Desktop": "1"},
    )
    assert wrong.status_code == 401
    assert "token" not in wrong.text

    signed = client.post(
        "/api/auth/desktop",
        json={"key": client.host_key},
        headers={"X-StarParty-Desktop": "1"},
    )
    assert signed.status_code == 200, signed.text
    body = signed.json()
    assert body["ok"] is True
    token = body["token"]
    assert token and client.host_key not in signed.text
    assert "st_session=" in signed.headers["set-cookie"]

    created = client.post(
        "/api/parties",
        json={"name": "Desk", "target": {"name": "M42", "ra": 83.822, "dec": -5.391}},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert created.status_code == 200, created.text
    party = created.json()
    assert party["is_member"] is True
    assert party["is_host"] is True
    assert party["host"]["display_name"] == "Host"
    assert party["status"] in {"live", "open"}
    assert client.host_key not in created.text


def test_fresh_vote_opens_for_the_desktop_host(tmp_path, monkeypatch):
    """A party with no votes and no chosen target used to 500 when the vote page opened.

    SQLite hands back a naive vote_closes_at, and comparing it with an aware clock raised
    TypeError. The desktop host must get the ballot, signed in, with no login wall.
    """
    client = _client(tmp_path, monkeypatch)
    from app.party_routes import router as party_router
    client.app.include_router(party_router)
    signed = client.post(
        "/api/auth/desktop",
        json={"key": client.host_key},
        headers={"X-StarParty-Desktop": "1"},
    )
    token = signed.json()["token"]
    auth = {"Authorization": f"Bearer {token}"}
    created = client.post("/api/parties", json={"voting": True, "tz_offset_min": 0}, headers=auth)
    assert created.status_code == 200, created.text
    party_id = created.json()["id"]
    opened = client.get(f"/api/parties/{party_id}", headers=auth)
    assert opened.status_code == 200, opened.text
    party = opened.json()["party"]
    assert party["status"] == "voting"
    assert party["target"] is None
    assert party["is_host"] is True
    assert party["viewer_signed_in"] is True
    assert party["nominations"]
    assert all(item["votes"] == 0 for item in party["nominations"])
    assert "Log in" not in opened.text


def test_shipped_live_view_uses_the_phone_layout_in_the_desktop_window():
    """The tracked web bundle keeps Live View on the 390-wide column when the desktop flag is set.

    Metro does not emit the old hand-patched text
    ``isSameOriginWeb)()&&globalThis.__STARPARTY_DESKTOP__!==true`` or ``Math.min(390,e.width)``.
    The party screen reads ``globalThis.__STARPARTY_DESKTOP__`` and calls ``desktopPhoneSize``,
    whose body is ``Math.min(n,h)`` with ``n=390``.
    """
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / "backend" / "app" / "static" / "webapp"
    flag = False
    clamp = False
    for js in root.rglob("*.js"):
        text = js.read_text(encoding="utf-8", errors="ignore")
        compact = text.replace(" ", "")
        if "globalThis.__STARPARTY_DESKTOP__" in text and "desktopPhoneSize" in text:
            flag = True
        if "desktopPhoneSize=function" in compact and "Math.min(n,h)" in compact and ",n=390" in compact:
            clamp = True
    assert flag, "the live view bundle does not read __STARPARTY_DESKTOP__"
    assert clamp, "the live view bundle does not clamp the desktop window to the 390-wide column"


def test_desktop_stays_in_colour_until_night_mode_is_turned_on():
    """The phone web boot still follows the clock. The desktop script, which runs after it, does not."""
    from app.webapp import index_html
    plain = index_html(desktop=False)
    desk = index_html(desktop=True)
    assert "h>=18||h<6" not in plain and "getHours" not in plain
    assert "starparty-desktop-night" not in plain
    start = desk.find('id="starparty-desktop-night"')
    assert start > 0
    script = desk[start:desk.find("</script>", start)]
    assert "getHours" not in script
    assert 'localStorage.getItem(KEY)==="1"' in script
    assert 'localStorage.setItem(KEY,next?"1":"0")' in script
    assert "night-mode-toggle" in script
