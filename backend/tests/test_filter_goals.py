"""Per-rig filter goals: summed on the party, stored by rig, merged on save."""
from __future__ import annotations

import json

from app.db import session
from app.models import Rig
from app.party_telemetry import (
    apply_filter_goals,
    filter_bucket,
    goal_percent,
    merge_filter_goals,
    sum_filter_goals,
)
from app.rigs import validate
from host.tests.test_gui_flow import _client, _open

RIG = {
    "name": "North pier",
    "camera": {"model": "ZWO ASI2600MC Pro", "color": "osc", "pixel_um": 3.76, "width_px": 6248, "height_px": 4176},
    "telescope": {"model": "Newtonian", "aperture_mm": 150, "focal_mm": 600},
    "reducer": {"factor": 1.0},
    "binning": 1,
}


def test_two_rigs_sum_and_percent_ignores_filters_with_no_goal():
    summed = sum_filter_goals([
        {"rig_id": "1", "goals": {"L": 4, "Ha": 0}},
        {"rig_id": "2", "goals": {"L": 2.5}},
    ])
    assert summed == {"L": 6.5}
    assert goal_percent(1.5, summed["L"]) == 1.5 / 6.5
    assert goal_percent(1.5, None) is None
    payload = apply_filter_goals(
        {"totals": {"by_filter": {
            "L": {"integration_s": 5400, "integration_hours": 1.5, "frames_accepted": 16},
            "Ha": {"integration_s": 1200, "integration_hours": 0.333333, "frames_accepted": 4},
        }}},
        [{"rig_id": "1", "goals": {"L": 4}}, {"rig_id": "2", "goals": {"L": 2}}],
    )
    assert payload["totals"]["by_filter"]["L"]["goal_hours"] == 6
    assert "goal_hours" not in payload["totals"]["by_filter"]["Ha"]


def test_untagged_color_frames_are_osc_not_other():
    assert filter_bucket({"bayerpat": "RGGB", "exptime": 240}) == "OSC / no filter"
    assert filter_bucket({"filter_name": "Ha", "bayerpat": "RGGB"}) == "Ha"
    assert filter_bucket({"exptime": 60}) == "Other"


def test_saving_one_goal_keeps_the_others():
    saved = merge_filter_goals({"L": 4.0, "Ha": 2.0}, {"OSC / no filter": 1.5})
    assert saved == {"L": 4.0, "Ha": 2.0, "OSC / no filter": 1.5}
    cleared = merge_filter_goals(saved, {"Ha": None})
    assert cleared == {"L": 4.0, "OSC / no filter": 1.5}
    try:
        merge_filter_goals({}, {"L": 49})
    except ValueError:
        pass
    else:
        raise AssertionError("49 hours should be rejected")


def test_one_member_with_two_rigs_is_two_contributor_rows():
    from datetime import datetime, timezone

    from app.party_telemetry import build_session

    now = datetime.now(timezone.utc).replace(microsecond=0)
    stamp = now.isoformat()
    manifest = {
        "members": {"1": {"name": "Host", "host": True}},
        "subs": {
            "a": {"id": "a", "member": "1", "status": "accepted", "received_at": stamp, "header": {"exptime": 180, "filter_name": "L"}, "rig_profile": {"rig_id": 11, "name": "North pier"}},
            "b": {"id": "b", "member": "1", "status": "accepted", "received_at": stamp, "header": {"exptime": 240, "bayerpat": "RGGB"}, "rig_profile": {"rig_id": 12, "name": "Deck OSC"}},
        },
    }
    rows = {row["name"]: row for row in build_session(manifest, [], now)["array"]}
    assert set(rows) == {"North pier", "Deck OSC"}
    assert rows["North pier"]["rig_id"] == "11"
    assert rows["North pier"]["filter"] == "L"
    assert rows["Deck OSC"]["rig_id"] == "12"
    assert rows["Deck OSC"]["filter"] == "OSC / no filter"
    assert rows["North pier"]["name"] != "Host"


def test_two_rigs_keep_different_goals(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    opened = _open(client)
    party_id = opened["id"]
    created = client.post("/host/api/invites", json={"label": "North", "max_uses": 2})
    assert created.status_code == 201, created.text
    joined = client.post("/join", data={"invite": created.json()["token"]}, follow_redirects=False)
    assert joined.status_code == 302, joined.text
    viewer = client.get(f"/api/parties/{party_id}").json()["viewer_id"]
    db = session()
    try:
        north_row = Rig(user_id=viewer, name="North pier", spec=json.dumps(validate({**RIG, "name": "North pier"})), is_default=True)
        east_row = Rig(user_id=viewer, name="East pier", spec=json.dumps(validate({**RIG, "name": "East pier"})), is_default=False)
        db.add(north_row)
        db.add(east_row)
        db.commit()
        north, east = north_row.id, east_row.id
    finally:
        db.close()
    saved = client.put(f"/api/parties/{party_id}/filter-goals", json={"rig_id": north, "goals": {"L": -1}})
    assert saved.status_code == 400
    saved = client.put(f"/api/parties/{party_id}/filter-goals", json={"rig_id": north, "goals": {"L": 4, "Ha": 2}})
    assert saved.status_code == 200, saved.text
    assert saved.json()["goals"] == {"L": 4.0, "Ha": 2.0}
    saved = client.put(f"/api/parties/{party_id}/filter-goals", json={"rig_id": east, "goals": {"L": 2.5}})
    assert saved.status_code == 200, saved.text
    saved = client.put(
        f"/api/parties/{party_id}/filter-goals",
        json={"rig_id": north, "goals": {"OSC / no filter": 1.5}},
    )
    assert saved.json()["goals"] == {"L": 4.0, "Ha": 2.0, "OSC / no filter": 1.5}
    saved = client.put(f"/api/parties/{party_id}/filter-goals", json={"rig_id": north, "goals": {"Ha": None}})
    assert "Ha" not in saved.json()["goals"]
    assert saved.json()["goals"]["L"] == 4.0
    other = client.put(f"/api/parties/{party_id}/filter-goals", json={"rig_id": 999999, "goals": {"L": 1}})
    assert other.status_code == 404
    body = client.get(f"/api/parties/{party_id}/telemetry")
    assert body.status_code == 200, body.text
    payload = body.json()
    by_rig = {row["rig_id"]: row["goals"] for row in payload["filter_goals"]}
    assert by_rig[str(north)]["L"] == 4.0
    assert "Ha" not in by_rig[str(north)]
    assert by_rig[str(east)] == {"L": 2.5}
    assert payload["totals"]["by_filter"]["L"]["goal_hours"] == 6.5
    assert payload["party"]["created_at"]
