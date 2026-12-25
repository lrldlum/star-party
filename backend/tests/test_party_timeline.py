"""Contributor timeline reads stored frames and stays empty before the first sub."""
from __future__ import annotations

import json

from test_party_multi import env  # noqa: F401


def test_timeline_is_empty_before_frames_and_groups_real_subs(env):
    client, _old, auth, _Session, stacks = env
    created = client.post("/api/parties", headers=auth["Justin"], json={"name": "Timeline night", "target": {"name": "M42"}})
    assert created.status_code == 200, created.text
    party_id = created.json()["id"]
    empty = client.get(f"/api/parties/{party_id}/timeline", headers=auth["Justin"])
    assert empty.status_code == 200, empty.text
    assert empty.json()["empty"] is True
    assert empty.json()["rigs"] == []

    stacks.mkdir(parents=True, exist_ok=True)
    stack = stacks / "feedface1234"
    stack.mkdir()
    (stack / "manifest.json").write_text(json.dumps({
        "id": "feedface1234",
        "party_id": party_id,
        "members": {"1": {"name": "Justin", "host": True}},
        "subs": {
            "s1": {
                "member": "1",
                "status": "accepted",
                "received_at": "2026-12-19T02:00:00+00:00",
                "rig_profile": {"name": "North pier", "rig_id": "11"},
                "header": {"date_obs": "2026-12-19T02:00:00+00:00", "exptime": 180, "filter_name": "L"},
            },
            "s2": {
                "member": "1",
                "status": "accepted",
                "received_at": "2026-12-19T02:20:00+00:00",
                "rig_profile": {"name": "North pier", "rig_id": "11"},
                "header": {"date_obs": "2026-12-19T02:20:00+00:00", "exptime": 180, "filter_name": "L"},
            },
            "s3": {
                "member": "2",
                "status": "rejected",
                "received_at": "2026-12-19T02:08:00+00:00",
                "rig_profile": {"name": "East pier", "rig_id": "21"},
                "header": {"date_obs": "2026-12-19T02:08:00+00:00", "exptime": 300, "filter_name": "Ha"},
            },
        },
    }))
    body = client.get(f"/api/parties/{party_id}/timeline", headers=auth["Justin"]).json()
    assert body["empty"] is False
    assert body["frame_count"] == 3
    names = {row["name"] for row in body["rigs"]}
    assert names == {"North pier", "East pier"}
    north = next(row for row in body["rigs"] if row["name"] == "North pier")
    assert north["gaps"]
    east = next(row for row in body["rigs"] if row["name"] == "East pier")
    assert any(pause["kind"] == "rejected" for pause in east["pauses"])
    assert "latitude" not in json.dumps(body)
    assert client.get(f"/api/parties/{party_id}/timeline").status_code == 401
