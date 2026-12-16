"""Per-rig filter goals: the party goal is the sum, and percent is integrated / goal."""
from __future__ import annotations

import json

from app.party_telemetry import apply_filter_goals, goal_percent, sum_filter_goals
from host.tests.test_gui_flow import _client, _open


def test_two_rigs_sum_and_percent_ignores_filters_with_no_goal():
    summed = sum_filter_goals([
        {"member_id": "1", "goals": {"L": 4, "Ha": 0}},
        {"member_id": "2", "goals": {"L": 2.5}},
    ])
    assert summed == {"L": 6.5}
    assert goal_percent(1.5, summed["L"]) == 1.5 / 6.5
    assert goal_percent(1.5, None) is None
    payload = apply_filter_goals(
        {"totals": {"by_filter": {"L": {"integration_s": 5400, "integration_hours": 1.5, "frames_accepted": 16}, "Ha": {"integration_s": 1200, "integration_hours": 0.333333, "frames_accepted": 4}}}},
        [{"member_id": "1", "goals": {"L": 4}}, {"member_id": "2", "goals": {"L": 2}}],
    )
    assert payload["totals"]["by_filter"]["L"]["goal_hours"] == 6
    assert "goal_hours" not in payload["totals"]["by_filter"]["Ha"]


def test_filter_goals_are_stored_on_the_member_and_returned_in_telemetry(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    opened = _open(client)
    party_id = opened["id"]
    created = client.post("/host/api/invites", json={"label": "North", "max_uses": 2})
    assert created.status_code == 201, created.text
    joined = client.post("/join", data={"invite": created.json()["token"]}, follow_redirects=False)
    assert joined.status_code == 302, joined.text
    saved = client.put(f"/api/parties/{party_id}/filter-goals", json={"goals": {"L": -1}})
    assert saved.status_code == 400
    saved = client.put(f"/api/parties/{party_id}/filter-goals", json={"goals": {"L": 4, "Ha": 0}})
    assert saved.status_code == 200, saved.text
    assert saved.json()["goals"] == {"L": 4.0}
    body = client.get(f"/api/parties/{party_id}/telemetry")
    assert body.status_code == 200, body.text
    payload = body.json()
    stored = [row["goals"].get("L") for row in payload["filter_goals"]]
    assert 4.0 in stored
    assert payload["totals"]["by_filter"]["L"]["goal_hours"] == 4.0
