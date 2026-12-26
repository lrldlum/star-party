"""Live stack payload includes the newest accepted sub for arrival toasts."""

from __future__ import annotations

from app.latest_accepted import display_name_for, latest_accepted_from_manifest, public_latest_accepted
from test_stack_api import client  # noqa: F401  — stack API fixture


def test_latest_accepted_from_manifest_picks_newest_accepted_sub():
    manifest = {
        "version": 4,
        "last_render": {"version": 4},
        "members": {
            "7": {"name": "Isaac", "rig": {"name": "Isaac's Rig"}},
            "8": {"name": "Amy"},
        },
        "subs": {
            "aaa": {
                "id": "aaa", "member": "8", "status": "accepted", "received_at": "2026-12-26T01:00:00Z",
                "header": {"exptime": 60}, "rig": "amy",
            },
            "bbb": {
                "id": "bbb", "member": "7", "status": "rejected", "received_at": "2026-12-26T01:02:00Z",
                "header": {"exptime": 180},
            },
            "ccc": {
                "id": "ccc", "member": "7", "status": "accepted", "received_at": "2026-12-26T01:03:00Z",
                "header": {"exptime": 180}, "rig": "isaac", "rig_profile": {"name": "Isaac's Rig"},
            },
        },
    }
    latest = latest_accepted_from_manifest(manifest)
    assert latest["sub_number"] == 2
    assert latest["frame_count"] == 2
    assert latest["display_name"] == "Isaac's Rig"
    assert latest["exposure_s"] == 180
    assert latest["revision"] == 4
    assert latest["received_at"] == "2026-12-26T01:03:00Z"
    public = public_latest_accepted(latest)
    assert "member" not in public and "sub_id" not in public
    assert public["display_name"] == "Isaac's Rig"


def test_display_name_falls_back_to_member_rig():
    assert display_name_for({}, {"name": "Isaac"}) == "Isaac's Rig"
    assert display_name_for({"rig_profile": {"name": "Isaac's Rig"}}, {"name": "Isaac"}) == "Isaac's Rig"


def test_engine_stack_payload_includes_latest_accepted(client, tmp_path):
    from app import party_logic
    from engine_helpers import justin_rig, write_lights
    from test_stack_api import H, _upload

    created = client.post("/api/stacks", json={"name": "M42 live", "party_id": 91}, headers=H("isaac")).json()
    sid = created["id"]
    lights = write_lights(tmp_path / "arrive", justin_rig(), 2, exptime=180.0)
    for path in lights:
        rec = _upload(client, sid, "isaac", path).json()
        assert rec["sub"]["status"] == "accepted"
    summary = party_logic._engine_stack_payload(91)
    latest = summary["latest_accepted"]
    assert latest["sub_number"] == 2
    assert latest["frame_count"] == 2
    assert latest["exposure_s"] == 180
    assert latest["revision"] == summary["preview_version"]
    assert latest["received_at"]
    assert latest["display_name"]
