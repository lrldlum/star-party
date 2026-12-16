"""Phase 1 dashboard gaps on top of GET /host/api/party/telemetry.

Each check failed on the PR #24 payload (missing field, fixed 2-minute imaging
window, raw filter names, no pause/invite routes, joiner payload with no storage
line) and passes once the dashboard fields are filled in.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from host.tests.test_gui_flow import _client, _open
from host.tests.test_party_telemetry import _frame, _iso, _seed


def _manifest(members: dict, subs: dict, preview_at: str | None = None) -> dict:
    manifest = {"members": members, "subs": subs}
    if preview_at:
        manifest["live_preview"] = {"at": preview_at, "subs": len(subs), "version": 3, "channel": "L"}
        manifest["last_render"] = {"at": preview_at, "version": 3}
    return manifest


def test_upload_percent_and_queue_depth(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    root = tmp_path / "home" / "data" / "stacks" / party["stack_id"]
    seeded = _seed(root)
    incoming = root / "incoming"
    incoming.mkdir()
    now = datetime.now(timezone.utc)
    for index in range(9):
        (incoming / f"q{index}.json").write_text(json.dumps({
            "id": f"q{index}",
            "status": "queued",
            "member": seeded["host_id"],
            "received_at": _iso(now - timedelta(seconds=30 - index)),
        }), encoding="utf-8")
    (incoming / "up.json").write_text(json.dumps({
        "id": "up",
        "status": "processing",
        "member": seeded["host_id"],
        "received_at": _iso(now),
        "bytes_received": 81,
        "size": 100,
    }), encoding="utf-8")
    host_row = next(row for row in client.get("/host/api/party/telemetry").json()["array"] if row["host"])
    assert host_row["upload_state"] == "processing"
    assert host_row["upload_progress"] == 81
    assert host_row["queued_count"] == 9


def test_queued_upload_is_its_own_state(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    root = tmp_path / "home" / "data" / "stacks" / party["stack_id"]
    seeded = _seed(root)
    incoming = root / "incoming"
    incoming.mkdir()
    now = datetime.now(timezone.utc)
    (incoming / "wait.json").write_text(json.dumps({
        "id": "wait",
        "status": "queued",
        "member": seeded["host_id"],
        "received_at": _iso(now),
    }), encoding="utf-8")
    host_row = next(row for row in client.get("/host/api/party/telemetry").json()["array"] if row["host"])
    assert host_row["upload_state"] == "queued"
    assert host_row["queued_count"] == 1
    assert host_row["upload_progress"] is None


def test_joiner_storage_is_a_rounded_free_percent(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    root = tmp_path / "home" / "data" / "stacks" / party["stack_id"]
    _seed(root)
    created = client.post("/host/api/invites", json={"label": "Guest", "max_uses": 2})
    assert created.status_code == 201, created.text
    joined = client.post("/join", data={"invite": created.json()["token"]}, follow_redirects=False)
    assert joined.status_code == 302, joined.text
    host = client.get("/host/api/party/telemetry").json()["storage"]
    member = client.get(f"/api/parties/{party['id']}/telemetry").json()["storage"]
    assert "used_bytes" not in member
    assert "free_bytes" not in member
    total = host["used_bytes"] + host["free_bytes"]
    assert member["free_pct"] == round(100.0 * host["free_bytes"] / total, 1)
    assert member["free_gb"] == round(host["free_bytes"] / (1024 ** 3), 1)
    assert member["total_gb"] == round(total / (1024 ** 3), 1)


def test_rig_photo_camera_and_scope_join_the_rig_sheet(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    root = tmp_path / "home" / "data" / "stacks" / party["stack_id"]
    seeded = _seed(root)
    from app.db import session
    from app.models import Rig
    from app.rigs import validate

    spec = validate({
        "name": "Backyard",
        "camera": {"model": "ZWO ASI2600MC Pro", "color": "osc", "pixel_um": 3.76, "width_px": 6248, "height_px": 4176},
        "telescope": {"model": "Askar FRA400", "aperture_mm": 72, "focal_mm": 400},
        "reducer": {"factor": 1},
        "binning": 1,
    })
    digest = "ab" * 32
    db = session()
    try:
        db.add(Rig(
            user_id=int(seeded["host_id"]),
            name="Backyard",
            spec=json.dumps(spec),
            is_default=True,
            photo_hash=digest,
            photo_key=f"rig_photos/{seeded['host_id']}/1/{digest}",
        ))
        db.commit()
    finally:
        db.close()
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    manifest["members"]["sam"]["rig"] = {
        "camera": "ZWO ASI533MC Pro",
        "telescope": "RedCat 51",
        "photo_url": "/photos/sam.jpg",
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    rows = {row["name"]: row for row in client.get("/host/api/party/telemetry").json()["array"]}
    assert rows["Alex"]["camera"] == "ZWO ASI2600MC Pro"
    assert rows["Alex"]["scope"] == "Askar FRA400"
    assert rows["Alex"]["photo_url"].endswith(f"{digest}_192.jpg")
    assert rows["Sam"]["camera"] == "ZWO ASI533MC Pro"
    assert rows["Sam"]["scope"] == "RedCat 51"
    assert rows["Sam"]["photo_url"] == "/photos/sam.jpg"


def test_live_flag_follows_preview_and_online_rigs(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    quiet = client.get("/host/api/party/telemetry").json()
    assert quiet["live"] is False
    assert quiet["party"]["live"] is False
    root = tmp_path / "home" / "data" / "stacks" / party["stack_id"]
    _seed(root)
    body = client.get("/host/api/party/telemetry").json()
    assert body["live"] is True
    assert body["party"]["live"] is True
    assert body["party"]["status"] == "open"


def test_pause_preview_and_invite_endpoints(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    root = tmp_path / "home" / "data" / "stacks" / party["stack_id"]
    _seed(root)
    missing = client.post("/host/api/party/preview", json={"paused": True})
    assert missing.status_code == 200, missing.text
    assert missing.json()["paused"] is True
    body = client.get("/host/api/party/telemetry").json()
    assert body["preview"]["paused"] is True
    resumed = client.post("/host/api/party/preview", json={"paused": False})
    assert resumed.status_code == 200, resumed.text
    assert client.get("/host/api/party/telemetry").json()["preview"]["paused"] is False

    invited = client.post("/host/api/party/invite", json={"label": "Deck", "max_uses": 2})
    assert invited.status_code == 201, invited.text
    payload = invited.json()
    assert payload["token"]
    assert isinstance(payload["links"], dict)
    assert "lan" in payload["links"] and "tunnel" in payload["links"]


def test_paused_preview_keeps_the_last_image(tmp_path, monkeypatch):
    from app.engine.session import StackSession
    from app.preview_control import set_paused

    root = tmp_path / "stack"
    session = StackSession.create(root, name="Orion")
    set_paused(root, True)
    monkeypatch.setattr(session, "frames_cleared", lambda: False)
    monkeypatch.setattr(session, "primary_channel", lambda: "L")
    monkeypatch.setattr(session, "accepted_ids", lambda channel: ["a"])
    folded = {}

    def running(*_args, **_kwargs):
        folded["yes"] = True
        return None, [], "rebuild"

    monkeypatch.setattr(session, "_live_running", running)
    monkeypatch.setattr(session, "write_preview", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("preview was rewritten")))
    out = session.live_preview()
    assert folded["yes"] is True
    assert out["published"] is False
    assert out["paused"] is True
    assert session.m.get("live_preview") is None


def test_filter_aliases_and_other_bucket():
    from app.party_telemetry import build_session

    now = datetime.now(timezone.utc).replace(microsecond=0)
    names = {
        "Lum": "L",
        "Luminance": "L",
        "H-alpha": "Ha",
        "Ha": "Ha",
        "O3": "OIII",
        "OIII": "OIII",
        "S2": "SII",
        "SII": "SII",
        "R": "R",
        "G": "G",
        "B": "B",
        "UV/IR-cut": "UV/IR-cut",
        "L-eXtreme": "L-eXtreme",
        "dual-band": "L-eXtreme",
        "Waffle": "Other",
    }
    subs = {}
    for index, raw in enumerate(names):
        subs[f"s{index}"] = _frame(f"s{index}", "1", "accepted", 60, raw, "M42", _iso(now - timedelta(seconds=index + 1)))
    session = build_session(_manifest({"1": {"name": "Alex", "host": True}}, subs, _iso(now)), [], now)
    counts = {key: bucket["frames_accepted"] for key, bucket in session["totals"]["by_filter"].items()}
    assert counts["L"] == 2
    assert counts["Ha"] == 2
    assert counts["OIII"] == 2
    assert counts["SII"] == 2
    assert counts["R"] == 1 and counts["G"] == 1 and counts["B"] == 1
    assert counts["UV/IR-cut"] == 1
    assert counts["L-eXtreme"] == 2
    assert counts["Other"] == 1
    assert "Lum" not in counts and "H-alpha" not in counts and "Waffle" not in counts
    # Timestamps decrease with index, so Lum (index 0) is the newest frame on the rig.
    assert session["array"][0]["filter"] == "L"


def test_an_empty_queue_is_idle_after_the_exposure_grace():
    from app.party_telemetry import status_from_age

    assert status_from_age(600, exposure_s=240, queue_empty=True) == "idle"
    assert status_from_age(600, exposure_s=240, queue_empty=False) == "uploading"
    assert status_from_age(10, exposure_s=300, queue_empty=True) == "imaging"


def test_imaging_threshold_scales_with_exposure():
    from app.party_telemetry import build_session, status_from_age

    assert status_from_age(180, exposure_s=300) == "imaging"
    assert status_from_age(180, exposure_s=30) == "idle"
    assert status_from_age(180, exposure_s=30, queue_empty=False) == "uploading"
    assert status_from_age(None, exposure_s=300) == "offline"
    now = datetime.now(timezone.utc).replace(microsecond=0)
    long_at = _iso(now - timedelta(seconds=180))
    short_at = _iso(now - timedelta(seconds=180))
    subs = {
        "long": _frame("long", "long", "accepted", 300, "Ha", "M42", long_at),
        "short": _frame("short", "short", "accepted", 30, "L", "M42", short_at),
    }
    members = {
        "long": {"name": "Long", "host": True},
        "short": {"name": "Short", "host": False},
    }
    rows = {row["name"]: row for row in build_session(_manifest(members, subs), [], now)["array"]}
    assert rows["Long"]["status"] == "imaging"
    assert rows["Short"]["status"] == "idle"
