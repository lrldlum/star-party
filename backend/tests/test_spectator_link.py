"""Host-controlled spectator links: auth, revoke, read-only, and no private leakage."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import timedelta
from io import BytesIO
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import party_routes, spectator_routes
from app.db import Base
from app.models import Party, PartyMember, User, utcnow
from app.security import user_token
from app.spectator import PRIVATE_KEYS, looks_like_token, public_payload

FAKE_LAT, FAKE_LON = 12.34, -56.78  # invented test site, never a real home


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(party_routes, "session", Session)
    monkeypatch.setattr(spectator_routes, "session", Session)
    monkeypatch.setattr(party_routes, "maybe_close_voting", lambda db, party: party)
    db = Session()
    users = [
        User(email=f"{n.lower()}@example.com", password_hash="x", display_name=n, latitude=FAKE_LAT, longitude=FAKE_LON)
        for n in ("Justin", "Amy", "Eve")
    ]
    db.add_all(users)
    db.commit()
    party = Party(
        host_user_id=users[0].id, status="open", night_label="Spectator night",
        vote_closes_at=utcnow() + timedelta(hours=2), name="Backyard Night",
        target_label="M42 · Orion Nebula", latitude=FAKE_LAT, longitude=FAKE_LON,
        site_name="Secret backyard",
    )
    db.add(party)
    db.commit()
    db.add(PartyMember(party_id=party.id, user_id=users[0].id, role="host"))
    db.add(PartyMember(party_id=party.id, user_id=users[1].id, role="contributor"))
    db.commit()
    app = FastAPI()
    app.include_router(party_routes.router)
    app.include_router(spectator_routes.router)
    client = TestClient(app)
    auth = {u.display_name: {"Authorization": f"Bearer {user_token(u.id)}"} for u in users}
    yield client, party.id, auth, Session, tmp_path / "stacks"
    db.close()


def _walk(node, keys, strings):
    if isinstance(node, dict):
        for key, value in node.items():
            keys.add(str(key).lower())
            _walk(value, keys, strings)
    elif isinstance(node, list):
        for item in node:
            _walk(item, keys, strings)
    elif isinstance(node, str):
        strings.append(node)


def _assert_private_clean(payload, extra_forbidden=()):
    keys, strings = set(), []
    _walk(payload, keys, strings)
    leaked = keys & {key.lower() for key in PRIVATE_KEYS}
    assert not leaked, leaked
    blob = json.dumps(payload)
    for needle in extra_forbidden:
        assert needle not in blob, needle
    assert "example.com" not in blob
    assert "Secret backyard" not in blob
    assert str(FAKE_LAT) not in blob
    assert str(FAKE_LON) not in blob


def _enable(client, pid, auth):
    created = client.post(f"/api/parties/{pid}/spectator-link", headers=auth["Justin"])
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["enabled"] is True
    assert looks_like_token(body["token"])
    assert body["path"] == f"/watch/{body['token']}"
    return body


def test_only_the_host_can_create_or_revoke_a_spectator_link(env):
    client, pid, auth, _Session, _stacks = env
    assert client.post(f"/api/parties/{pid}/spectator-link").status_code == 401
    assert client.get(f"/api/parties/{pid}/spectator-link").status_code == 401
    assert client.delete(f"/api/parties/{pid}/spectator-link").status_code == 401
    assert client.post(f"/api/parties/{pid}/spectator-link", headers=auth["Amy"]).status_code == 403
    assert client.post(f"/api/parties/{pid}/spectator-link", headers=auth["Eve"]).status_code == 403
    assert client.delete(f"/api/parties/{pid}/spectator-link", headers=auth["Amy"]).status_code == 403
    body = _enable(client, pid, auth)
    again = client.post(f"/api/parties/{pid}/spectator-link", headers=auth["Justin"])
    assert again.status_code == 200 and again.json()["token"] == body["token"]
    host = client.get(f"/api/parties/{pid}", headers=auth["Justin"]).json()["party"]
    assert host["spectator_link"] == {"enabled": True}
    member = client.get(f"/api/parties/{pid}", headers=auth["Amy"]).json()["party"]
    assert member.get("spectator_link") in (None, {})
    assert "token" not in json.dumps(member.get("spectator_link"))


def test_invalid_and_revoked_tokens_are_404(env):
    client, pid, auth, _Session, _stacks = env
    body = _enable(client, pid, auth)
    token = body["token"]
    assert client.get("/api/spectate/not-a-token").status_code == 404
    assert client.get("/api/spectate/sps_short").status_code == 404
    assert client.get("/watch/sps_thisisnotavalidtokenvalue12").status_code == 404
    assert client.get(f"/api/spectate/{token}").status_code == 200
    revoked = client.delete(f"/api/parties/{pid}/spectator-link", headers=auth["Justin"])
    assert revoked.status_code == 200 and revoked.json()["enabled"] is False
    api_missing = client.get(f"/api/spectate/{token}")
    assert api_missing.status_code == 404
    assert api_missing.headers["content-type"].startswith("application/json")
    assert api_missing.json()["detail"] == "No such spectator link."
    assert client.get(f"/watch/{token}").status_code == 404
    assert client.get(f"/spectate/{token}").status_code == 404
    assert client.get(f"/api/spectate/{token}/preview.jpg").status_code == 404


def test_public_spectator_api_is_read_only_and_hides_private_fields(env):
    client, pid, auth, Session, stacks = env
    body = _enable(client, pid, auth)
    token = body["token"]
    live = client.get(f"/api/spectate/{token}")
    assert live.status_code == 200, live.text
    payload = live.json()
    assert payload["read_only"] is True
    assert payload["target_name"] == "M42 · Orion Nebula"
    assert payload["party_name"] == "Backyard Night"
    assert "integration_label" in payload and "frame_count" in payload
    names = {row["name"] for row in payload["contributors"]}
    assert "Justin" in names and "Amy" in names
    _assert_private_clean(payload, extra_forbidden=(token, "sps_"))
    page = client.get(f"/watch/{token}")
    assert page.status_code == 200
    assert "Read-only live view" in page.text
    assert "chat" not in page.text.lower() or "cannot chat" in page.text.lower()
    assert "Upload" not in page.text
    assert "Red-Light Mode" in page.text
    assert "Target facts" in page.text
    assert "No login needed" in page.text
    assert "Sign in" not in page.text
    assert "Secret backyard" not in page.text
    assert str(FAKE_LAT) not in page.text
    alias = client.get(f"/spectate/{token}")
    assert alias.status_code == 200 and "Spectator" in alias.text

    for method in ("post", "put", "patch", "delete"):
        blocked = getattr(client, method)(f"/api/spectate/{token}")
        assert blocked.status_code == 405, (method, blocked.status_code, blocked.text)
        blocked_page = getattr(client, method)(f"/watch/{token}")
        assert blocked_page.status_code == 405
    stolen = {"Authorization": f"Bearer {token}"}
    peeked = client.get(f"/api/parties/{pid}", headers=stolen)
    assert peeked.status_code in (200, 401, 403)
    if peeked.status_code == 200:
        party = peeked.json().get("party") or peeked.json()
        assert party.get("is_member") is not True
        assert party.get("is_host") is not True
        site = party.get("site") or {}
        location = party.get("location") or {}
        assert site.get("latitude") in (None, False) and location.get("latitude") in (None, False)
        assert "Secret backyard" not in peeked.text
    assert client.get(f"/api/parties/{pid}/chat", headers=stolen).status_code in (401, 403)
    assert client.post(f"/api/parties/{pid}/chat", json={"body": "hi"}, headers=stolen).status_code in (401, 403)
    assert client.post(f"/api/parties/{pid}/join", headers=stolen).status_code in (401, 403)
    assert client.post(f"/api/parties/{pid}/spectator-link", headers=stolen).status_code in (401, 403)
    assert client.get(f"/api/parties/{pid}/telemetry", headers=stolen).status_code in (401, 403)

    stack_id = "abc123def456"
    root = stacks / stack_id
    (root / "outputs").mkdir(parents=True)
    (root / "manifest.json").write_text(json.dumps({
        "id": stack_id, "party_id": pid, "name": "M42",
        "subs": {"1": {"status": "accepted", "header": {"exptime": 120}, "member": "1"}},
        "last_render": {"version": 2},
    }))
    Image.new("RGB", (12, 8), (20, 40, 80)).save(root / "outputs" / "preview.png")
    preview = client.get(f"/api/spectate/{token}/preview.jpg")
    assert preview.status_code == 200, preview.text
    assert preview.headers["content-type"].startswith("image/")
    Image.open(BytesIO(preview.content)).load()
    refreshed = client.get(f"/api/spectate/{token}").json()
    assert refreshed["has_preview"] is True
    assert refreshed["frame_count"] >= 1
    _assert_private_clean(refreshed, extra_forbidden=(token, stack_id, "sps_"))
    assert client.post(f"/api/spectate/{token}/preview.jpg").status_code == 405

    db = Session()
    try:
        party = db.get(Party, pid)
        clean = public_payload(db, party, token)
        _assert_private_clean(clean, extra_forbidden=(token,))
    finally:
        db.close()


def test_spectator_token_is_unguessable_and_unique_per_party(env):
    client, pid, auth, Session, _stacks = env
    first = _enable(client, pid, auth)["token"]
    client.delete(f"/api/parties/{pid}/spectator-link", headers=auth["Justin"])
    second = _enable(client, pid, auth)["token"]
    assert first != second
    assert looks_like_token(first) and looks_like_token(second)
    db = Session()
    try:
        party = db.get(Party, pid)
        assert party.spectator_token == second
        assert party.spectator_token_hash and party.spectator_token_hash != second
    finally:
        db.close()


def _inline_scripts(html: str) -> list[str]:
    return re.findall(r"<script>(.*?)</script>", html, flags=re.S | re.I)


def test_spectator_page_inline_script_is_valid_javascript(env, tmp_path):
    client, pid, auth, _Session, _stacks = env
    source = (Path(__file__).resolve().parents[1] / "app" / "templates" / "spectator.html").read_text(encoding="utf-8")
    assert 'class=\\"rig\\"' not in source
    assert 'class=\\"empty\\"' not in source
    scripts = _inline_scripts(source.replace("{{TOKEN_JSON}}", json.dumps("sps_abcdefghijklmnopqrstuvwxyz123456")))
    assert scripts, "spectator.html must ship an inline script"
    token = _enable(client, pid, auth)["token"]
    page = client.get(f"/watch/{token}")
    assert page.status_code == 200
    scripts.extend(_inline_scripts(page.text))
    for index, script in enumerate(scripts):
        path = tmp_path / f"spectator-{index}.js"
        path.write_text(script, encoding="utf-8")
        checked = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True)
        assert checked.returncode == 0, checked.stderr or checked.stdout


def test_revoked_and_invalid_watch_pages_return_html_404(env):
    client, pid, auth, _Session, _stacks = env
    token = _enable(client, pid, auth)["token"]
    client.delete(f"/api/parties/{pid}/spectator-link", headers=auth["Justin"])
    for path in (f"/watch/{token}", f"/spectate/{token}", "/watch/sps_thisisnotavalidtokenvalue12", "/spectate/not-a-token"):
        page = client.get(path)
        assert page.status_code == 404, path
        assert page.headers["content-type"].startswith("text/html"), path
        assert "This spectator link is no longer available" in page.text
        assert '{"detail"' not in page.text
        assert "Secret backyard" not in page.text
    api = client.get(f"/api/spectate/{token}")
    assert api.status_code == 404
    assert api.headers["content-type"].startswith("application/json")
    assert api.json()["detail"] == "No such spectator link."


def test_walkup_watch_page_is_zero_login_with_facts_and_red_light(env):
    client, pid, auth, _Session, stacks = env
    body = _enable(client, pid, auth)
    token = body["token"]
    page = client.get(f"/watch/{token}")
    assert page.status_code == 200
    assert "Red-Light Mode" in page.text
    assert 'data-testid="spectator-red-light"' in page.text
    assert 'localStorage.setItem("sp-night"' in page.text
    assert "Target facts" in page.text
    assert "credentials: \"omit\"" in page.text
    live = client.get(f"/api/spectate/{token}")
    assert live.status_code == 200
    payload = live.json()
    assert payload["zero_login"] is True
    assert payload["read_only"] is True
    assert payload["red_light"]["supported"] is True
    assert payload["red_light"]["storage_key"] == "sp-night"
    facts = payload["target_facts"]
    assert facts["object_name"]
    assert "Orion" in (facts.get("constellation") or "") or "Orion" in facts.get("blurb", "")
    assert facts.get("type")
    assert facts.get("blurb")
    assert "sub_count" in facts
    assert "integration_label" in payload
    _assert_private_clean(payload, extra_forbidden=(token, "sps_", "Secret backyard"))
    assert "ra" not in facts and "dec" not in facts
    assert "latitude" not in facts and "longitude" not in facts

    stack_id = "abc123def456"
    root = stacks / stack_id
    (root / "outputs").mkdir(parents=True)
    (root / "manifest.json").write_text(json.dumps({
        "id": stack_id, "party_id": pid, "name": "M42",
        "subs": {"1": {"status": "accepted", "header": {"exptime": 120}, "member": "1"}},
        "last_render": {"version": 2},
    }))
    Image.new("RGB", (12, 8), (20, 40, 80)).save(root / "outputs" / "preview.png")
    refreshed = client.get(f"/api/spectate/{token}").json()
    assert refreshed["has_preview"] is True
    assert refreshed["frame_count"] >= 1
    assert refreshed["target_facts"]["sub_count"] >= 1
    preview = client.get(f"/api/spectate/{token}/preview.jpg")
    assert preview.status_code == 200


def test_rotating_or_revoking_spectator_link_invalidates_watch_url(env):
    client, pid, auth, _Session, _stacks = env
    first = _enable(client, pid, auth)["token"]
    assert client.get(f"/watch/{first}").status_code == 200
    rotated = client.post(f"/api/parties/{pid}/spectator-link/rotate", headers=auth["Justin"])
    assert rotated.status_code == 200, rotated.text
    second = rotated.json()["token"]
    assert second != first
    assert client.get(f"/watch/{first}").status_code == 404
    assert client.get(f"/api/spectate/{first}").status_code == 404
    assert client.get(f"/watch/{second}").status_code == 200
    assert client.post(f"/api/parties/{pid}/spectator-link/rotate", headers=auth["Amy"]).status_code == 403
    client.delete(f"/api/parties/{pid}/spectator-link", headers=auth["Justin"])
    assert client.get(f"/watch/{second}").status_code == 404
    gone = client.get(f"/watch/{second}")
    assert "This spectator link is no longer available" in gone.text
