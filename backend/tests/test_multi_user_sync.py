"""Multi-user zero-desync (Nov 23 2026): three people in one party over real websockets.

Host + Guest1 + Guest2: discovery, join, bidirectional chat (REST + WS frames), a stack bump, Guest1's socket drops
and reconnects (missing messages and a delete while offline), Guest2 leaves and rejoins, the host deletes a message.
Each guest runs the same reconcile rules as the app (chatSync / partySync): merge by message id, sticky deletes,
members replaced atomically from `members` events / the hello snapshot, catch-up by after_id on every (re)connect.
At the end every client's chat and member list must equal the server's, exactly.
"""

from __future__ import annotations

import asyncio
import queue
import threading
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.websockets import WebSocketDisconnect

from app import party_logic, party_routes
from app.db import Base
from app.models import User
from app.party_hub import Hub
from app.security import user_token

WAIT = 5.0
_OPEN: list = []  # socket context managers still open; closed on teardown so a failure never hangs the client


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(party_routes, "session", Session)
    monkeypatch.setattr(party_routes, "maybe_close_voting", lambda db, party: party)
    monkeypatch.setattr(party_logic, "allow_chat", lambda *a, **k: True)
    monkeypatch.setattr(party_routes, "allow_chat", lambda *a, **k: True)
    # cookie-less sockets in this test always send the auth frame first; keep the cookie wait short
    monkeypatch.setattr(party_routes, "AUTH_FRAME_WAIT_COOKIE_S", 0.5)
    hub = Hub()
    monkeypatch.setattr(party_routes, "hub", hub)
    db = Session()
    users = [User(email=f"{n.lower()}@example.com", password_hash="x", display_name=n) for n in ("Host", "Guest1", "Guest2")]
    db.add_all(users)
    db.commit()
    ids = {u.display_name: u.id for u in users}
    app = FastAPI()
    app.include_router(party_routes.router)

    @app.on_event("startup")
    async def _bind_loop():
        hub.loop = asyncio.get_running_loop()

    tokens = {u.display_name: user_token(u.id) for u in users}
    with TestClient(app) as client:
        try:
            yield client, tokens, ids, hub
        finally:
            while _OPEN:
                cm = _OPEN.pop()
                try:
                    cm.__exit__(None, None, None)
                except Exception:
                    pass
    db.close()


class Peer:
    """A minimal app client: one socket + the app's reconcile rules."""

    def __init__(self, client: TestClient, name: str, token: str, pid: int):
        self.client, self.name, self.token, self.pid = client, name, token, pid
        self.h = {"Authorization": f"Bearer {token}"}
        self.messages: dict[int, dict] = {}
        self.members: list[dict] = []
        self.member_count = 0
        self.stack_version = 0
        self.events: queue.Queue = queue.Queue()
        self.cm = None
        self.ws = None
        self.closed_code: int | None = None
        self.viewer_id: int | None = None
        self.log: list[dict] = []
        self.cursor = 0

    # -- socket
    def connect(self):
        self.events = queue.Queue()
        self.closed_code = None
        self.mark()
        self.cm = self.client.websocket_connect(f"/ws/parties/{self.pid}")
        self.ws = self.cm.__enter__()
        _OPEN.append(self.cm)
        self.ws.send_json({"type": "auth", "token": self.token})
        q, ws = self.events, self.ws

        def pump():
            while True:
                try:
                    q.put(ws.receive_json())
                except WebSocketDisconnect as exc:
                    q.put({"type": "__closed__", "code": exc.code})
                    return
                except Exception:
                    q.put({"type": "__closed__", "code": None})
                    return

        threading.Thread(target=pump, daemon=True).start()
        hello = self.expect(lambda e: bool(e.get("hello")))
        self.viewer_id = hello["viewer_id"]
        self.catch_up()  # every (re)open: authoritative catch-up

    def drop(self):
        cm, self.cm, self.ws = self.cm, None, None
        if cm in _OPEN:
            _OPEN.remove(cm)
        if cm is not None:
            try:
                cm.__exit__(None, None, None)
            except Exception:
                pass

    def apply(self, e: dict):
        t = e.get("type")
        if t == "chat":
            self._merge([e["message"]])
        elif t == "delete":
            self._delete([e["id"]])
        elif t == "members" and isinstance(e.get("members"), list):
            self.members = e["members"]  # atomic replace
            self.member_count = e.get("member_count", len(e["members"]))
        elif t == "stack":
            self.stack_version = max(self.stack_version, int(e.get("version") or 0))
        elif t == "__closed__":
            self.closed_code = e.get("code")

    def mark(self):
        """Events expected from now on (whatever order the server pushes them in)."""
        self.cursor = len(self.log)

    def expect(self, pred, timeout=WAIT) -> dict:
        end = time.time() + timeout
        while True:
            for e in self.log[self.cursor:]:
                if pred(e):
                    return e
            if time.time() >= end:
                break
            try:
                e = self.events.get(timeout=max(0.01, min(0.2, end - time.time())))
            except queue.Empty:
                continue
            self.apply(e)
            self.log.append(e)
        raise AssertionError(f"{self.name}: expected event not received; got {[x.get('type') for x in self.log[self.cursor:]]}")

    def settle(self, quiet=0.4):
        """Apply everything delivered so far (until the socket is quiet)."""
        while True:
            try:
                e = self.events.get(timeout=quiet)
            except queue.Empty:
                return
            self.apply(e)
            self.log.append(e)

    # -- REST
    def catch_up(self):
        after = max(self.messages) if self.messages else 0
        r = self.client.get(f"/api/parties/{self.pid}/messages", params={"after_id": after, "limit": 200} if after else {"tail": 100}, headers=self.h)
        assert r.status_code == 200, r.text
        body = r.json()
        self._merge(body["messages"])
        self._delete(body.get("deleted_ids", []))
        party = self.client.get(f"/api/parties/{self.pid}", headers=self.h).json()
        self.members = party["members"]
        self.member_count = party["party"]["member_count"]

    def _merge(self, rows):
        for m in rows:
            old = self.messages.get(m["id"])
            if old and old.get("deleted"):
                continue  # sticky delete
            self.messages[m["id"]] = m

    def _delete(self, ids):
        for i in ids:
            if i in self.messages:
                self.messages[i] = {**self.messages[i], "deleted": True, "body": ""}

    def view(self):
        return [(i, m.get("deleted", False), "" if m.get("deleted") else m["body"]) for i, m in sorted(self.messages.items())]


def server_view(client, pid, h):
    rows = client.get(f"/api/parties/{pid}/messages", headers=h).json()["messages"]
    return [(m["id"], m.get("deleted", False), "" if m.get("deleted") else m["body"]) for m in rows]


def mark(*peers: "Peer"):
    for p in peers:
        p.mark()


def assert_in_sync(client, pid, peers: list[Peer], expect_members: list[str]):
    for p in peers:
        p.settle()
    truth = server_view(client, pid, peers[0].h)
    party = client.get(f"/api/parties/{pid}", headers=peers[0].h).json()
    names = [m["display_name"] for m in party["members"]]
    assert names == expect_members
    for p in peers:
        assert p.view() == truth, f"{p.name} chat desynced"
        assert [m["display_name"] for m in p.members] == names, f"{p.name} members desynced"
        assert p.member_count == len(names)


def test_three_users_zero_desync(env):
    client, tokens, ids, hub = env
    host_h = {"Authorization": f"Bearer {tokens['Host']}"}
    r = client.post("/api/parties", json={"target": {"name": "IC 342", "ra": 56.70, "dec": 68.10}, "name": "Sync night"}, headers=host_h)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]

    host = Peer(client, "Host", tokens["Host"], pid)
    g1 = Peer(client, "Guest1", tokens["Guest1"], pid)
    g2 = Peer(client, "Guest2", tokens["Guest2"], pid)
    host.connect()
    assert host.viewer_id == ids["Host"]

    # discovery: both guests (and signed-out visitors) see the open party
    for who in ("Guest1", "Guest2"):
        open_ids = [p["id"] for p in client.get("/api/parties?status=open", headers={"Authorization": f"Bearer {tokens[who]}"}).json()["parties"]]
        assert pid in open_ids
    assert pid in [p["id"] for p in client.get("/api/parties?status=open").json()["parties"]]

    # a non-member socket is refused
    cm = client.websocket_connect(f"/ws/parties/{pid}")
    ws = cm.__enter__()
    _OPEN.append(cm)
    ws.send_json({"type": "auth", "token": tokens["Guest1"]})
    with pytest.raises(WebSocketDisconnect) as exc:
        ws.receive_json()
    assert exc.value.code == 4403
    _OPEN.remove(cm)
    cm.__exit__(None, None, None)

    # join: the host's socket gets the authoritative member list + the system row
    mark(host)
    j = client.post(f"/api/parties/{pid}/join", headers=g1.h)
    assert j.status_code == 200 and j.json()["member_count"] == 2
    host.expect(lambda e: e.get("type") == "members" and e.get("member_count") == 2)
    host.expect(lambda e: e.get("type") == "chat" and "Guest1 joined" in e["message"]["body"])
    g1.connect()
    mark(host, g1)
    client.post(f"/api/parties/{pid}/join", headers=g2.h)
    for p in (host, g1):
        p.expect(lambda e: e.get("type") == "members" and e.get("member_count") == 3)
    g2.connect()
    assert_in_sync(client, pid, [host, g1, g2], ["Host", "Guest1", "Guest2"])

    # bidirectional chat over REST and WS frames
    mark(host, g1, g2)
    m1 = client.post(f"/api/parties/{pid}/chat", json={"body": "Clear skies here", "client_id": "h-1"}, headers=host.h).json()
    g1.ws.send_json({"type": "chat", "body": "Guiding at 0.6 arcsec", "client_id": "g1-1"})
    for p in (host, g1, g2):
        p.expect(lambda e: e.get("type") == "chat" and e["message"]["body"] == "Guiding at 0.6 arcsec")
    m3 = client.post(f"/api/parties/{pid}/messages", json={"body": "First IC 342 sub in", "client_id": "g2-1"}, headers=g2.h).json()
    for p in (host, g1, g2):
        p.expect(lambda e: e.get("type") == "chat" and e["message"]["id"] == m3["id"])
    # the same composed message retried (reconnect) is still one message
    again = client.post(f"/api/parties/{pid}/chat", json={"body": "Clear skies here", "client_id": "h-1"}, headers=host.h).json()
    assert again["id"] == m1["id"]

    # stack bump (what the engine publishes when a new Live preview is written)
    mark(host, g1, g2)
    hub.publish(pid, {"type": "stack", "party_id": pid, "stack_id": "s1", "version": 7, "preview": True})
    for p in (host, g1, g2):
        p.expect(lambda e: e.get("type") == "stack" and e.get("version") == 7)
        assert p.stack_version == 7
    assert_in_sync(client, pid, [host, g1, g2], ["Host", "Guest1", "Guest2"])

    # Guest1's socket drops; while it is gone: two messages and a delete
    g1.drop()
    time.sleep(0.2)
    mark(host, g2)
    client.post(f"/api/parties/{pid}/chat", json={"body": "Clouds rolling in", "client_id": "h-2"}, headers=host.h)
    client.post(f"/api/parties/{pid}/chat", json={"body": "Still clear at my site", "client_id": "g2-2"}, headers=g2.h)
    assert client.delete(f"/api/parties/{pid}/messages/{m3['id']}", headers=host.h).status_code == 200
    for p in (host, g2):
        p.expect(lambda e: e.get("type") == "delete" and e.get("id") == m3["id"])
    assert g1.messages[m3["id"]]["deleted"] is False  # stale until it reconnects
    g1.connect()  # hello snapshot + after_id catch-up (deleted_ids carries the missed delete)
    assert g1.messages[m3["id"]]["deleted"] is True
    assert_in_sync(client, pid, [host, g1, g2], ["Host", "Guest1", "Guest2"])

    # Guest2 leaves: its socket is closed (4403), the others get the new list + the system row
    mark(host, g1, g2)
    lv = client.post(f"/api/parties/{pid}/leave", json={"remove_subs": False}, headers=g2.h)
    assert lv.status_code == 200 and lv.json()["member_count"] == 2
    g2.expect(lambda e: e.get("type") == "__closed__")
    assert g2.closed_code == 4403
    for p in (host, g1):
        p.expect(lambda e: e.get("type") == "members" and e.get("member_count") == 2)
        p.expect(lambda e: e.get("type") == "chat" and "Guest2 left" in e["message"]["body"])
    g2.drop()
    assert client.get(f"/api/parties/{pid}/messages", headers=g2.h).status_code == 403
    assert_in_sync(client, pid, [host, g1], ["Host", "Guest1"])
    # a message while Guest2 is out
    client.post(f"/api/parties/{pid}/chat", json={"body": "Guest2 is packing up?", "client_id": "g1-2"}, headers=g1.h)

    # ... and rejoins: fresh socket, catches up everything it missed
    mark(host, g1)
    client.post(f"/api/parties/{pid}/join", headers=g2.h)
    for p in (host, g1):
        p.expect(lambda e: e.get("type") == "members" and e.get("member_count") == 3)
    g2.connect()
    assert_in_sync(client, pid, [host, g1, g2], ["Host", "Guest1", "Guest2"])

    # host deletes a message: every socket converges
    mark(host, g1, g2)
    assert client.delete(f"/api/parties/{pid}/messages/{m1['id']}", headers=host.h).status_code == 200
    for p in (host, g1, g2):
        p.expect(lambda e: e.get("type") == "delete" and e.get("id") == m1["id"])
    assert_in_sync(client, pid, [host, g1, g2], ["Host", "Guest1", "Guest2"])

    # a late stale tail can never resurrect the delete (sticky), and a full reconcile is a no-op
    before = g1.view()
    g1.catch_up()
    assert g1.view() == before
    for p in (host, g1, g2):
        p.drop()


def test_auth_frame_wins_over_a_shared_browser_cookie(env):
    """Two ?profile= tabs in one browser share the st_session cookie; each tab's own token must win."""
    client, tokens, ids, _hub = env
    host_h = {"Authorization": f"Bearer {tokens['Host']}"}
    pid = client.post("/api/parties", json={"target": {"name": "M31", "ra": 10.68, "dec": 41.27}}, headers=host_h).json()["id"]
    client.post(f"/api/parties/{pid}/join", headers={"Authorization": f"Bearer {tokens['Guest1']}"})
    cm = client.websocket_connect(f"/ws/parties/{pid}", cookies={"st_session": tokens["Host"]})
    ws = cm.__enter__()
    _OPEN.append(cm)
    ws.send_json({"type": "auth", "token": tokens["Guest1"]})
    hello = ws.receive_json()
    assert hello["hello"] and hello["viewer_id"] == ids["Guest1"]
    ws.send_json({"type": "chat", "body": "from the guest tab"})
    _OPEN.remove(cm)
    cm.__exit__(None, None, None)
    rows = client.get(f"/api/parties/{pid}/messages", headers=host_h).json()["messages"]
    mine = [m for m in rows if m["body"] == "from the guest tab"]
    assert mine and mine[0]["user_id"] == ids["Guest1"]
    # a cookie-only socket (no auth frame) still works after the short wait
    cm = client.websocket_connect(f"/ws/parties/{pid}", cookies={"st_session": tokens["Host"]})
    ws = cm.__enter__()
    _OPEN.append(cm)
    hello = ws.receive_json()
    assert hello["viewer_id"] == ids["Host"]
    _OPEN.remove(cm)
    cm.__exit__(None, None, None)


def test_messages_endpoint_catch_up_and_tail(env):
    client, tokens, ids, _hub = env
    h = {"Authorization": f"Bearer {tokens['Host']}"}
    pid = client.post("/api/parties", json={"target": {"name": "M42", "ra": 83.82, "dec": -5.39}}, headers=h).json()["id"]
    sent = [client.post(f"/api/parties/{pid}/chat", json={"body": f"m{i}", "client_id": f"c{i}"}, headers=h).json()["id"] for i in range(5)]
    client.delete(f"/api/parties/{pid}/messages/{sent[1]}", headers=h)
    r = client.get(f"/api/parties/{pid}/messages", params={"after_id": sent[2], "limit": 200}, headers=h).json()
    assert [m["id"] for m in r["messages"]] == sent[3:]
    assert sent[1] in r["deleted_ids"], "a delete of an older row the client holds is reported"
    assert r["last_id"] == sent[-1] and r["can_post"] is True and r["max_length"] > 0
    t = client.get(f"/api/parties/{pid}/messages", params={"tail": 2}, headers=h).json()
    assert [m["id"] for m in t["messages"]] == sent[-2:]
    lim = client.get(f"/api/parties/{pid}/messages", params={"after_id": 0, "limit": 2}, headers=h).json()
    assert len(lim["messages"]) == 2
    room = client.get(f"/api/parties/{pid}", headers=h).json()
    assert room["viewer_id"] == ids["Host"] and room["sync"]["last_message_id"] == sent[-1]


def _ws_close_code(client, pid, frame, cookies=None):
    cm = client.websocket_connect(f"/ws/parties/{pid}", cookies=cookies or {})
    ws = cm.__enter__()
    _OPEN.append(cm)
    try:
        if frame is not None:
            ws.send_json(frame)
        try:
            got = ws.receive_json()
        except WebSocketDisconnect as exc:
            return exc.code, None
        return None, got
    finally:
        _OPEN.remove(cm)
        try:
            cm.__exit__(None, None, None)
        except Exception:
            pass


def test_invalid_auth_frame_never_falls_back_to_the_cookie(env):
    """QA B3 (ff06f8f): cookie=bob + {type:auth, token:"garbage"} was served as bob. It must close 4401."""
    client, tokens, ids, _hub = env
    host_h = {"Authorization": f"Bearer {tokens['Host']}"}
    pid = client.post("/api/parties", json={"target": {"name": "M31", "ra": 10.68, "dec": 41.27}}, headers=host_h).json()["id"]
    client.post(f"/api/parties/{pid}/join", headers={"Authorization": f"Bearer {tokens['Guest1']}"})
    bob = {"st_session": tokens["Guest1"]}  # a valid member cookie from another ?profile= tab
    for frame in ({"type": "auth", "token": "garbage"}, {"type": "auth", "token": ""}, {"type": "auth"},
                  {"type": "auth", "token": tokens["Host"] + "x"}):
        code, hello = _ws_close_code(client, pid, frame, cookies=bob)
        assert code == 4401, (frame, code, hello)
    # without any cookie an invalid frame is 4401 too
    code, _ = _ws_close_code(client, pid, {"type": "auth", "token": "garbage"})
    assert code == 4401
    # a valid frame still wins over the cookie, and a cookie-only legacy socket (no frame) still works
    code, hello = _ws_close_code(client, pid, {"type": "auth", "token": tokens["Host"]}, cookies=bob)
    assert code is None and hello["viewer_id"] == ids["Host"]
    code, hello = _ws_close_code(client, pid, None, cookies=bob)
    assert code is None and hello["viewer_id"] == ids["Guest1"]
    # REST: an invalid bearer is never upgraded by the cookie either
    r = client.get(f"/api/parties/{pid}", headers={"Authorization": "Bearer garbage"}, cookies=bob)
    assert r.status_code == 200 and r.json()["viewer_id"] is None and r.json()["party"]["is_member"] is False


def test_target_change_clears_the_stack_for_host_and_guest(env):
    """QA B4 (ff06f8f): after the host changes the target, Host and Guest must see the old v4 stack go away
    (WS event + REST), and a new engine stack starting at v1 must be a different stack (new engine_stack_id)."""
    import os
    from pathlib import Path

    from app.engine.session import StackSession

    client, tokens, ids, hub = env
    host_h = {"Authorization": f"Bearer {tokens['Host']}"}
    pid = client.post("/api/parties", json={"target": {"name": "M42", "ra": 83.82, "dec": -5.39}}, headers=host_h).json()["id"]
    guest = Peer(client, "Guest1", tokens["Guest1"], pid)
    client.post(f"/api/parties/{pid}/join", headers=guest.h)
    host = Peer(client, "Host", tokens["Host"], pid)
    host.connect()
    guest.connect()

    stacks = Path(os.environ["STACKS_DIR"])
    old = StackSession.create(stacks / "aaaaaaaaaaaa", name="M42", session_id="aaaaaaaaaaaa", party_id=pid)
    with old._locked():
        old.m["version"] = 4
    for p in (host, guest):
        st = client.get(f"/api/parties/{pid}", headers=p.h).json()["party"]["stack"]
        assert st["engine_stack_id"] == "aaaaaaaaaaaa" and st["stack_version"] == 4

    mark(host, guest)
    r = client.patch(f"/api/parties/{pid}", json={"target": {"name": "M13", "ra": 250.42, "dec": 36.46}}, headers=host_h)
    assert r.status_code == 200, r.text
    new_target = r.json()["target_id"]
    assert r.json()["change"]["retired_stacks"][0]["engine_stack_id"] == "aaaaaaaaaaaa"
    for p in (host, guest):
        evt = p.expect(lambda e: e.get("type") == "party" and e.get("event") == "target")
        assert evt["target_id"] == new_target
        assert evt["retired_stacks"] == ["aaaaaaaaaaaa"]
        st = evt["stack"]
        assert st is None or (st.get("engine_stack_id") is None and not st.get("preview_url") and st.get("target_id") == new_target)
        rest = client.get(f"/api/parties/{pid}", headers=p.h).json()["party"]
        assert rest["target_id"] == new_target
        assert rest["stack"] is None or (rest["stack"].get("engine_stack_id") is None and not rest["stack"].get("preview_url"))
        assert "aaaaaaaaaaaa" in [s.get("engine_stack_id") for s in rest["previous_stacks"]]

    # the next upload starts a fresh engine stack at v1: a different identity, so clients take it (lower version)
    new = StackSession.create(stacks / "bbbbbbbbbbbb", name="M13", session_id="bbbbbbbbbbbb", party_id=pid)
    with new._locked():
        new.m["version"] = 1
    for p in (host, guest):
        st = client.get(f"/api/parties/{pid}", headers=p.h).json()["party"]["stack"]
        assert st["engine_stack_id"] == "bbbbbbbbbbbb" and st["stack_version"] == 1
    for p in (host, guest):
        p.drop()
