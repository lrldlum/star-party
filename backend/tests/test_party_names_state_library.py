"""Party names, active/ended state, the active-only list, admin hide, and the Library (Nov 22 2026)."""
from __future__ import annotations

import json
import os
from datetime import timedelta
from pathlib import Path

import pytest

from app import library_routes, party_logic
from app.models import Party, utcnow
from test_party_multi import env  # noqa: F401  (fixture)


def _create(client, auth, who="Justin", **body):
    r = client.post("/api/parties", json={"target": {"name": "IC 342", "ra": 56.7, "dec": 68.1}, **body}, headers=auth[who])
    assert r.status_code == 200, r.text
    return r.json()


def test_name_defaults_to_target_and_date_and_is_trimmed(env):
    client, _old, auth, Session, _ = env
    p = _create(client, auth)
    assert p["name"].startswith("IC 342 · ") and p["state"] == "active"
    p2 = _create(client, auth, name="   Penobscot   Bay\n star party  ")
    assert p2["name"] == "Penobscot Bay star party"
    p3 = _create(client, auth, name="x" * 200)
    assert len(p3["name"]) == 60
    p4 = _create(client, auth, name="   ")
    assert p4["name"].startswith("IC 342 · ")


def test_rename_is_host_only_and_pushed(env, monkeypatch):
    from app import party_hub

    client, _old, auth, Session, _ = env
    sent = []
    monkeypatch.setattr(party_hub.hub, "publish", lambda pid, payload: sent.append((pid, payload)))
    p = _create(client, auth)
    client.post(f"/api/parties/{p['id']}/join", headers=auth["Amy"])
    r = client.patch(f"/api/parties/{p['id']}", json={"name": "Amy's now"}, headers=auth["Amy"])
    assert r.status_code == 403 and not [s for s in sent if s[1].get("event") == "renamed"]
    r = client.patch(f"/api/parties/{p['id']}", json={"name": "  Dark site  "}, headers=auth["Justin"])
    assert r.status_code == 200 and r.json()["name"] == "Dark site"
    assert sent[-1] == (p["id"], {"type": "party", "event": "renamed", "party_id": p["id"], "name": "Dark site"})
    r = client.patch(f"/api/parties/{p['id']}", json={"name": ""}, headers=auth["Justin"])
    assert r.json()["name"].startswith("IC 342 · ")


def test_list_shows_only_my_active_parties_and_idle_ones_auto_end(env):
    client, old_id, auth, Session, _ = env
    mine = _create(client, auth)
    other = _create(client, auth, who="Eve")
    ids = [p["id"] for p in client.get("/api/parties", headers=auth["Justin"]).json()["parties"]]
    assert mine["id"] in ids and other["id"] not in ids
    assert client.get("/api/parties").json()["parties"] == []  # signed out: nothing
    # Ended by the host: gone from the list (still readable by id).
    client.post(f"/api/parties/{mine['id']}/end", headers=auth["Justin"])
    ids = [p["id"] for p in client.get("/api/parties", headers=auth["Justin"]).json()["parties"]]
    assert mine["id"] not in ids
    assert client.get(f"/api/parties/{mine['id']}", headers=auth["Justin"]).json()["party"]["state"] == "ended"
    # 24 h with no subs, joins, votes, or host actions: auto-ends on the next list.
    with Session() as db:
        old = db.get(Party, old_id)
        old.created_at = utcnow() - timedelta(hours=25)
        db.commit()
    stacks = Path(os.environ["STACKS_DIR"])
    aged = (utcnow() - timedelta(hours=25)).timestamp()
    if stacks.exists():
        for path in stacks.iterdir():
            manifest = path / "manifest.json"
            if manifest.is_file():
                os.utime(manifest, (aged, aged))
    ids = [p["id"] for p in client.get("/api/parties", headers=auth["Justin"]).json()["parties"]]
    assert old_id not in ids
    with Session() as db:
        assert db.get(Party, old_id).status == "closed"
    # The old "every party" listing still works for old callers that ask for it.
    assert old_id in [p["id"] for p in client.get("/api/parties?status=all").json()["parties"]]


def test_recent_stack_writes_keep_a_party_active(env, monkeypatch):
    client, old_id, auth, Session, _ = env
    with Session() as db:
        old = db.get(Party, old_id)
        old.created_at = utcnow() - timedelta(hours=30)
        db.commit()
        assert party_logic.auto_end_if_idle(db, old, {old_id: utcnow() - timedelta(hours=1)}) is False
        assert party_logic.auto_end_if_idle(db, old, {old_id: utcnow() - timedelta(hours=25)}) is True


def test_admin_hide_is_reversible(env):
    client, old_id, auth, Session, _ = env
    with Session() as db:
        p = db.get(Party, old_id)
        party_logic.set_party_state(db, p, "ended")
        assert p.status == "closed"
        party_logic.set_party_state(db, p, "active")
        assert p.status == "live" and p.closed_at is None
        with pytest.raises(ValueError):
            party_logic.set_party_state(db, p, "gone")


def test_backfill_gives_old_parties_a_default_name(env):
    client, old_id, auth, Session, _ = env
    with Session() as db:
        assert db.get(Party, old_id).name is None
        assert party_logic.backfill_party_names(db) >= 1
        assert db.get(Party, old_id).name.startswith("M45 · Pleiades · ")


def test_library_lists_my_stacks_and_calibration_masters(env, monkeypatch):
    client, old_id, auth, Session, stacks = env
    monkeypatch.setattr(library_routes, "session", Session)
    client.app.include_router(library_routes.router)
    with Session() as db:
        from app.models import User
        justin = db.query(User).filter_by(display_name="Justin").one()
    d = stacks / "abcdef123456"
    (d / "outputs").mkdir(parents=True)
    (d / "outputs" / "preview.png").write_bytes(b"png")
    (d / "calib" / str(justin.id) / "asiair" / "raw").mkdir(parents=True)
    (d / "calib" / str(justin.id) / "asiair" / "raw" / "frames.json").write_text(json.dumps([{"kind": "flat"}] * 5))
    (d / "manifest.json").write_text(json.dumps({
        "id": "abcdef123456", "name": "IC 342", "party_id": old_id, "created_at": "2026-11-22T02:18:46+00:00",
        "members": {str(justin.id): {}}, "last_render": {"version": 3},
        "subs": {"a": {"status": "accepted", "member": str(justin.id), "rig": "asiair", "header": {"exptime": 240}},
                 "b": {"status": "rejected"}},
        "calibration": {str(justin.id): {"asiair": {"flat": True, "dark": False, "bias": False,
                                                    "notes": ["master flat from 5 frames"], "updated_at": "2026-11-22T02:22:13+00:00"}}},
    }))
    lib = client.get("/api/library", headers=auth["Justin"]).json()
    assert len(lib["stacks"]) == 1
    s = lib["stacks"][0]
    assert s["subs"] == 1 and s["integration_s"] == 240 and s["thumb_url"] and s["party_name"]
    assert lib["masters"] == [{"kind": "flat", "rig": "asiair", "stack_id": "abcdef123456", "party_id": lib["stacks"][0]["party_id"], "party_name": s["party_name"],
                               "date": "2026-11-22T02:22:13+00:00", "frames": 5, "exptime_s": None,
                               "integration_s": 240, "thumb_url": s["thumb_url"],
                               "notes": ["master flat from 5 frames"]}]
    assert client.get("/api/library", headers=auth["Amy"]).json()["stacks"] == []  # not hers
    assert client.get("/api/library").status_code == 401


def test_default_name_uses_the_device_local_date(env):
    """QA e8cd59c P3: the default name used the server's New York date; the app prefills the device's date."""
    from datetime import datetime, timezone

    client, _old, auth, Session, _ = env
    now = datetime.now(timezone.utc)
    for off in (-840, 720):  # UTC+14 and UTC-12: at least one differs from New York on most days
        want = now - timedelta(minutes=off)
        p = _create(client, auth, tz_offset_min=off)
        day = p["name"].split(" · ")[-1]
        assert day in (f"{want.day} {want.strftime('%b')}",
                       f"{(want - timedelta(minutes=1)).day} {(want - timedelta(minutes=1)).strftime('%b')}"), p["name"]


def test_default_name_without_offset_uses_utc_not_new_york(env, monkeypatch):
    """QA 263bb4b P3: a client that omits tz_offset_min got the New York date; now the UTC date (PARTY_TZ overrides)."""
    from datetime import datetime, timezone

    monkeypatch.delenv("PARTY_TZ", raising=False)
    client, _old, auth, Session, _ = env
    now = datetime.now(timezone.utc)
    p = _create(client, auth)
    day = p["name"].split(" · ")[-1]
    assert day in (f"{now.day} {now.strftime('%b')}",
                   f"{(now - timedelta(minutes=1)).day} {(now - timedelta(minutes=1)).strftime('%b')}"), p["name"]
