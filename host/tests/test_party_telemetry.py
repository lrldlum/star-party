"""Host live-session telemetry: totals the engine already stored.

A synthetic party has two members who uploaded, plus one who joined and sent
nothing. Frames are the manifest records the stacker writes (accept/reject,
header EXPTIME / FILTER / OBJECT, upload id). An in-flight upload is the
incoming sidecar the ingest path already writes. No new capture path.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from host.core.disk import dir_size
from host.tests.test_gui_flow import _client, _open


def _iso(when: datetime) -> str:
    return when.isoformat(timespec="seconds")


def _frame(sid: str, member: str, status: str, exptime: float, filt: str, target: str, received_at: str) -> dict:
    reason = None if status == "accepted" else "few stars"
    return {
        "id": sid,
        "member": member,
        "rig": "default",
        "filename": f"{sid}.fits",
        "sha256": sid,
        "received_at": received_at,
        "status": status,
        "reason": reason,
        "header": {
            "imagetyp": "light",
            "exptime": exptime,
            "filter_name": filt,
            "object_name": target,
        },
        "quality": {"status": status, "reason": reason},
        "upload_id": sid,
    }


def _seed(root: Path) -> dict:
    """Two uploaders, mixed filters and exposures, one idle joiner with no frames."""
    from app.engine.session import StackSession

    now = datetime.now(timezone.utc).replace(microsecond=0)
    session = StackSession(root)
    host_id = next(mid for mid, mem in session.m["members"].items() if mem.get("host"))
    session.join(host_id, "Alex", host=True)
    session.join("sam", "Sam")
    session.join("pat", "Pat")
    preview_at = _iso(now - timedelta(seconds=30))
    frames = [
        _frame("h-rej", host_id, "rejected", 600, "OIII", "M42", _iso(now - timedelta(seconds=40))),
        _frame("h-ha1", host_id, "accepted", 300, "Ha", "M42", _iso(now - timedelta(seconds=20))),
        _frame("h-ha2", host_id, "accepted", 300, "Ha", "M42", _iso(now - timedelta(seconds=5))),
        _frame("s-l", "sam", "accepted", 120, "L", "M42", _iso(now - timedelta(minutes=50))),
        _frame("s-sii", "sam", "accepted", 180, "SII", "M42", _iso(now - timedelta(minutes=48))),
        _frame("s-rej", "sam", "rejected", 120, "L", "M42", _iso(now - timedelta(minutes=45))),
    ]
    with session._locked():
        for rec in frames:
            session.m["subs"][rec["id"]] = rec
        session.m["live_preview"] = {"at": preview_at, "subs": 4, "version": 9, "channel": "Ha"}
        session.m["last_render"] = {"at": preview_at, "version": 9}
    return {"host_id": host_id, "preview_at": preview_at, "now": now}


def test_party_telemetry_totals_two_members(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    # No route yet: this is 404. After the route, a signed-out caller is 401.
    assert client.get("/host/api/party/telemetry").status_code == 401

    party = _open(client)
    root = tmp_path / "home" / "data" / "stacks" / party["stack_id"]
    seeded = _seed(root)

    import app.party_telemetry as party_telemetry

    class _Usage:
        def __init__(self):
            self.total = 50 * 1024 ** 3
            self.used = 10 * 1024 ** 3
            self.free = 40 * 1024 ** 3

    monkeypatch.setattr(party_telemetry.shutil, "disk_usage", lambda _path: _Usage())
    body = client.get("/host/api/party/telemetry").json()
    assert body["party"]["id"] == party["id"]
    assert body["party"]["name"] == "Cherry Springs"
    assert body["party"]["target"] == "M42"
    assert body["party"]["stack_id"] == party["stack_id"]

    names = [row["name"] for row in body["array"]]
    assert names[0] == "Alex"
    assert "Pat" in names and "Sam" in names
    by_name = {row["name"]: row for row in body["array"]}
    alex, sam, _pat = by_name["Alex"], by_name["Sam"], by_name["Pat"]
    assert _pat["status"] == "offline"
    assert _pat["host"] is False
    assert alex == {
        "member_id": seeded["host_id"],
        "name": "Alex",
        "host": True,
        "status": "imaging",
        "target": "M42",
        "filter": "Ha",
        "exposure_s": 300.0,
        "last_frame_at": _iso(seeded["now"] - timedelta(seconds=5)),
        "upload_state": "accepted",
        "upload_progress": None,
        "queued_count": 0,
        "photo_url": None,
        "camera": None,
        "scope": None,
        "rig_id": None,
        "rig_name": "Alex",
        "hours_accepted": 0.166667,
        "stack_weight": 2.0,
        "stack_weight_pct": 50.0,
        "weight_breakdown": {"noise": 1.0, "sharpness": 1.0, "overlap": 1.0},

        "sky": None,
        "bortle": {"bortle": None, "source": None},
        "frames_received": 3,
        "frames_accepted": 2,
        "frames_rejected": 1,
        "health": "active",
        "last_frame_received_at": _iso(seeded["now"] - timedelta(seconds=5)),
        "hfr_latest_px": None,
        "hfr_latest_as": None,
        "hfr_median_px": None,
        "hfr_median_as": None,
    }
    assert alex["stack_weight_pct"] == 50.0
    assert {row["id"] for row in body["subs"]} == {"h-ha1", "h-ha2", "s-l", "s-sii"}
    assert sam["status"] == "offline"
    assert sam["filter"] == "L"
    assert sam["exposure_s"] == 120.0
    assert sam["upload_state"] == "rejected"
    assert sam["target"] == "M42"
    assert sam["host"] is False
    assert sam["last_frame_at"] == _iso(seeded["now"] - timedelta(minutes=45))

    by_id = {row["member_id"]: row for row in body["members"]}
    assert by_id[seeded["host_id"]] == {
        "member_id": seeded["host_id"],
        "name": "Alex",
        "host": True,
        "rig_id": None,
        "frames_received": 3,
        "frames_accepted": 2,
        "frames_rejected": 1,
        "accept_rate": 0.6667,
        "hours_uploaded": 0.333333,
        "hours_accepted": 0.166667,
        "health": "active",
        "last_frame_at": _iso(seeded["now"] - timedelta(seconds=5)),
        "last_frame_received_at": _iso(seeded["now"] - timedelta(seconds=5)),
        "hfr_latest_px": None,
        "hfr_latest_as": None,
        "hfr_median_px": None,
        "hfr_median_as": None,
    }
    assert by_id["sam"] == {
        "member_id": "sam",
        "name": "Sam",
        "host": False,
        "rig_id": None,
        "frames_received": 3,
        "frames_accepted": 2,
        "frames_rejected": 1,
        "accept_rate": 0.6667,
        "hours_uploaded": 0.116667,
        "hours_accepted": 0.083333,
        "health": "idle",
        "last_frame_at": _iso(seeded["now"] - timedelta(minutes=45)),
        "last_frame_received_at": _iso(seeded["now"] - timedelta(minutes=45)),
        "hfr_latest_px": None,
        "hfr_latest_as": None,
        "hfr_median_px": None,
        "hfr_median_as": None,
    }
    health = {row["name"]: row for row in body["rig_health"]}
    assert health["Alex"]["health"] == "active"
    assert health["Alex"]["frames_accepted"] == 2
    assert health["Alex"]["frames_received"] == 3
    assert health["Pat"]["health"] == "idle"
    assert health["Pat"]["frames_received"] == 0

    totals = body["totals"]
    assert totals["integration_s"] == 900.0
    assert totals["integration_hours"] == 0.25
    assert totals["by_filter"] == {
        "Ha": {"integration_s": 600.0, "integration_hours": 0.166667, "frames_accepted": 2},
        "L": {"integration_s": 120.0, "integration_hours": 0.033333, "frames_accepted": 1},
        "SII": {"integration_s": 180.0, "integration_hours": 0.05, "frames_accepted": 1},
    }
    assert totals["frames_received"] == 6
    assert totals["frames_accepted"] == 4
    assert totals["frames_rejected"] == 2
    assert totals["accept_rate"] == 0.6667
    assert body["last_rejection"]["label"] == "too few stars"
    assert {row["label"] for row in body["rejections"]} == {"too few stars"}
    assert len(body["rejections"]) == 2
    assert totals["online"] == 1
    assert totals["array_size"] == len(body["array"])
    assert totals["online_label"] == f"1/{len(body['array'])}"

    assert body["preview"]["updated_at"] == seeded["preview_at"]
    assert body["preview"]["version"] == 9
    age = body["preview"]["age_s"]
    expected_age = (datetime.now(timezone.utc) - datetime.fromisoformat(seeded["preview_at"])).total_seconds()
    assert isinstance(age, int)
    assert abs(age - expected_age) < 5

    assert body["storage"]["used_bytes"] == dir_size(root)
    assert body["storage"]["free_bytes"] == 40 * 1024 ** 3

    # A joiner reads the same session and does not see host disk figures.
    assert client.get(f"/api/parties/{party['id']}/telemetry").status_code == 401
    created = client.post("/host/api/invites", json={"label": "Guest", "max_uses": 2})
    assert created.status_code == 201, created.text
    joined = client.post("/join", data={"invite": created.json()["token"]}, follow_redirects=False)
    assert joined.status_code == 302, joined.text
    member = client.get(f"/api/parties/{party['id']}/telemetry")
    assert member.status_code == 200, member.text
    member_body = member.json()
    body = client.get("/host/api/party/telemetry").json()
    assert "used_bytes" not in (member_body.get("storage") or {})
    assert "free_bytes" not in (member_body.get("storage") or {})
    assert member_body["storage"]["free_pct"] == round(
        100.0 * body["storage"]["free_bytes"] / (body["storage"]["used_bytes"] + body["storage"]["free_bytes"]), 1
    )
    assert member_body["array"] == body["array"]
    assert member_body["members"] == body["members"]
    assert member_body["totals"] == body["totals"]
    assert member_body["preview"]["version"] == 9
    assert member_body["preview"]["updated_at"] == seeded["preview_at"]

    # A newer in-flight sidecar is an upload record. Counts stay on finished frames.
    incoming = root / "incoming"
    incoming.mkdir()
    processing_at = _iso(datetime.now(timezone.utc))
    (incoming / "abc.json").write_text(json.dumps({
        "id": "pabc",
        "status": "processing",
        "sha256": "abc",
        "member": seeded["host_id"],
        "filename": "Light_new.fits",
        "received_at": processing_at,
        "upload_id": "up-new",
    }), encoding="utf-8")
    again = client.get("/host/api/party/telemetry").json()
    host_row = next(row for row in again["array"] if row["host"])
    assert host_row["upload_state"] == "processing"
    assert host_row["status"] == "imaging"
    assert host_row["last_frame_at"] == processing_at
    assert host_row["filter"] == "Ha"
    assert host_row["exposure_s"] == 300.0
    assert again["totals"]["frames_received"] == 6
    assert again["totals"]["frames_accepted"] == 4
    assert again["totals"]["frames_rejected"] == 2
    assert again["totals"]["accept_rate"] == 0.6667
    again_members = {row["member_id"]: row for row in again["members"]}
    assert again_members[seeded["host_id"]]["frames_received"] == 3
    assert again_members[seeded["host_id"]]["frames_accepted"] == 2
    assert again_members[seeded["host_id"]]["hours_accepted"] == 0.166667
    assert again_members["sam"]["frames_received"] == 3
    assert again_members["sam"]["hours_uploaded"] == 0.116667
