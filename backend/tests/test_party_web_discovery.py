"""Web + API open-party discovery, participant list, room Join/Leave, and preview_url token safety."""
from __future__ import annotations

from pathlib import Path

from app import party_hub
from test_party_multi import env  # noqa: F401  (fixture)


def _create(client, auth, who="Justin", **body):
    r = client.post(
        "/api/parties",
        json={"target": {"name": "M42", "ra": 83.82, "dec": -5.39}, **body},
        headers=auth[who],
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_open_parties_visible_to_other_users_and_signed_out(env):
    client, _old_id, auth, _Session, _ = env
    p = _create(client, auth, who="Justin", name="Mac Test Night")

    # Default status=active remains private to caller's own active parties.
    assert client.get("/api/parties").json()["parties"] == []
    amy_active_ids = [x["id"] for x in client.get("/api/parties", headers=auth["Amy"]).json()["parties"]]
    assert p["id"] not in amy_active_ids

    # status=open exposes all live/voting parties to both signed-out visitors and other signed-in users.
    signed_out = client.get("/api/parties?status=open").json()["parties"]
    found_out = next((x for x in signed_out if x["id"] == p["id"]), None)
    assert found_out is not None
    assert found_out["is_member"] is False
    assert [m["display_name"] for m in found_out["members"]] == ["Justin"]
    assert found_out["members"][0]["is_host"] is True

    amy_open = client.get("/api/parties?status=open", headers=auth["Amy"]).json()["parties"]
    found_amy = next((x for x in amy_open if x["id"] == p["id"]), None)
    assert found_amy is not None
    assert found_amy["is_member"] is False
    assert found_amy["member_count"] == 1


def test_room_members_and_join_leave_unlock_chat(env, monkeypatch):
    client, _old_id, auth, _Session, _ = env
    events = []
    monkeypatch.setattr(party_hub.hub, "publish", lambda pid, payload: events.append((pid, payload)))
    p = _create(client, auth, who="Justin", name="Orion Live")
    pid = p["id"]

    # Signed-out room read: sees host in members, viewer_signed_in=False, no chat.
    r_out = client.get(f"/api/parties/{pid}")
    assert r_out.status_code == 200
    d_out = r_out.json()
    assert d_out["party"]["viewer_signed_in"] is False
    assert d_out["party"]["is_member"] is False
    assert [m["display_name"] for m in d_out["members"]] == ["Justin"]
    assert d_out["messages"] == []

    # Second signed-in user before joining: viewer_signed_in=True, is_member=False, chat blocked with 403.
    r_pre = client.get(f"/api/parties/{pid}", headers=auth["Amy"])
    assert r_pre.status_code == 200
    d_pre = r_pre.json()
    assert d_pre["party"]["viewer_signed_in"] is True
    assert d_pre["party"]["is_member"] is False
    assert [m["display_name"] for m in d_pre["members"]] == ["Justin"]
    assert client.post(f"/api/parties/{pid}/messages", json={"body": "hi"}, headers=auth["Amy"]).status_code == 403

    # Join party: publishes realtime members event, exposes both users, unlocks chat.
    rj = client.post(f"/api/parties/{pid}/join", headers=auth["Amy"])
    assert rj.status_code == 200
    joined = [e for p_, e in events if p_ == pid and e.get("type") == "members"]
    assert joined and joined[-1]["member_count"] == 2
    assert [m["display_name"] for m in joined[-1]["members"]] == ["Justin", "Amy"]
    rows = client.get(f"/api/parties/{pid}/messages", headers=auth["Amy"]).json()["messages"]
    assert any(m["kind"] == "system" and "Amy joined" in m["body"] for m in rows)

    r_in = client.get(f"/api/parties/{pid}", headers=auth["Amy"])
    d_in = r_in.json()
    assert d_in["party"]["is_member"] is True
    assert d_in["party"]["member_count"] == 2
    assert [(m["display_name"], m["is_host"]) for m in d_in["members"]] == [
        ("Justin", True),
        ("Amy", False),
    ]
    assert d_in["party"]["members"] == d_in["members"]

    r_msg = client.post(f"/api/parties/{pid}/messages", json={"body": "Hello from Mac!"}, headers=auth["Amy"])
    assert r_msg.status_code == 200

    # Leave party: removes Amy from active members list and re-locks chat.
    rl = client.post(f"/api/parties/{pid}/leave", json={"remove_subs": False}, headers=auth["Amy"])
    assert rl.status_code == 200
    r_after = client.get(f"/api/parties/{pid}", headers=auth["Amy"])
    d_after = r_after.json()
    assert d_after["party"]["is_member"] is False
    assert d_after["party"]["member_count"] == 1
    assert [m["display_name"] for m in d_after["members"]] == ["Justin"]
    assert client.post(f"/api/parties/{pid}/messages", json={"body": "still here?"}, headers=auth["Amy"]).status_code == 403


def test_web_is_the_unified_v5_app_with_open_discovery_and_preview_url_safety():
    """Nov 23 2026: the Jinja party pages were replaced by the same Expo app the phones run (served by FastAPI from
    app/static/webapp). Checked in the app source when the repo is mounted, else in the exported bundle."""
    root = Path(__file__).resolve().parents[2]
    mobile = root / "mobile"
    webapp_js = Path(__file__).resolve().parents[1] / "app" / "static" / "webapp" / "_expo"
    if (mobile / "app" / "party" / "index.tsx").is_file():
        parties = (mobile / "src" / "parties.ts").read_text()
        index = (mobile / "app" / "party" / "index.tsx").read_text()
        room = (mobile / "app" / "party" / "[id].tsx").read_text()
        login = (mobile / "app" / "login.tsx").read_text()
        zoom = (mobile / "src" / "ZoomableLiveImage.tsx").read_text()
        assert "listOpenParties" in index and "handleJoin" in room and "handleLeave" in room
        assert 'pathname: "/login"' in room and "next" in room and "safeNext" in login
    else:
        bundle = "\n".join(f.read_text(errors="ignore") for f in webapp_js.rglob("*.js"))
        assert bundle, "no exported web app"
        parties = index = room = login = zoom = bundle

    # Discovery: open parties for everyone (signed out too), not just the caller's own active list.
    assert "status=open" in parties
    assert "open-parties-section" in index and "No active parties" in index
    # Room: Join / Leave controls and the member list.
    assert "sheet-join" in room and "leave-party" in room and "party-members" in room
    # preview_url carries its own HMAC token: the app never appends &t= to it.
    for src in (room, zoom):
        assert '+ "&t="' not in src and '+"&t="' not in src

    # The backend serves the export with the same-origin marker; legacy room/history links redirect into it.
    from app import webapp

    assert "/party/{party_id}" in webapp.SPA_ROUTES and "/" in webapp.SPA_ROUTES
    assert 'content="same-origin"' in webapp.MARKER
