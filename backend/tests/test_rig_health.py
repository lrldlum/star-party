"""Live rig health: classification, HFR median, and telemetry / party payload fields."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.party_telemetry import (
    HFR_ROLLING_WINDOW,
    build_session,
    health_from_age,
    imaging_limit_s,
)


NOW = datetime(2026, 12, 6, 20, 0, 0, tzinfo=timezone.utc)


def _iso(when: datetime) -> str:
    return when.isoformat(timespec="seconds")


def _sub(sid: str, member: str, status: str, received_at: str, *, hfr_px: float | None = None, pixscale: float | None = None, exptime: float = 120) -> dict:
    rec = {
        "id": sid,
        "member": member,
        "rig": "default",
        "filename": f"{sid}.fits",
        "received_at": received_at,
        "status": status,
        "header": {"imagetyp": "light", "exptime": exptime, "filter_name": "L", "object_name": "M42"},
        "quality": {"status": status},
    }
    if pixscale is not None:
        rec["header"]["pixscale"] = pixscale
    if hfr_px is not None:
        rec["psf"] = {"hfr_px": hfr_px, "fwhm_px": hfr_px * 2}
    return rec


def test_health_from_age_classifies_active_slow_stale_and_idle():
    assert health_from_age(None) == "idle"
    assert health_from_age(5) == "active"
    assert health_from_age(119) == "active"
    assert health_from_age(120) == "slow"
    assert health_from_age(599) == "slow"
    assert health_from_age(600) == "stale"
    assert health_from_age(1799) == "stale"
    assert health_from_age(1800) == "idle"
    # A 300 s sub stays active through two exposures plus upload slack.
    assert imaging_limit_s(300) == 690
    assert health_from_age(400, 300) == "active"
    assert health_from_age(700, 300) == "slow"


def test_build_session_puts_real_frame_hfr_and_health_on_the_payload():
    frames = [
        _sub("a1", "alex", "accepted", _iso(NOW - timedelta(seconds=40)), hfr_px=2.0, pixscale=1.5),
        _sub("a2", "alex", "rejected", _iso(NOW - timedelta(seconds=20)), hfr_px=2.4, pixscale=1.5),
        _sub("a3", "alex", "accepted", _iso(NOW - timedelta(seconds=8)), hfr_px=1.8, pixscale=1.5),
        _sub("s1", "sam", "accepted", _iso(NOW - timedelta(minutes=20)), hfr_px=3.1),
        _sub("p1", "pat", "accepted", _iso(NOW - timedelta(minutes=45)), hfr_px=2.2, pixscale=2.0),
    ]
    manifest = {
        "members": {
            "alex": {"name": "Alex", "host": True},
            "sam": {"name": "Sam"},
            "pat": {"name": "Pat"},
            "idle": {"name": "Idle"},
        },
        "subs": {row["id"]: row for row in frames},
        "live_preview": {"at": _iso(NOW - timedelta(seconds=8)), "version": 3},
    }
    session = build_session(manifest, [], NOW, target="M42")
    by_name = {row["name"]: row for row in session["array"]}
    alex = by_name["Alex"]
    assert alex["frames_accepted"] == 2
    assert alex["frames_received"] == 3
    assert alex["health"] == "active"
    assert alex["hfr_latest_px"] == 1.8
    assert alex["hfr_median_px"] == 2.0
    assert alex["hfr_latest_as"] == 2.7
    assert alex["hfr_median_as"] == 3.0
    assert alex["last_frame_received_at"] == _iso(NOW - timedelta(seconds=8))

    sam = by_name["Sam"]
    assert sam["health"] == "stale"
    assert sam["hfr_latest_px"] == 3.1
    assert sam["hfr_latest_as"] is None
    assert sam["frames_accepted"] == 1
    assert sam["frames_received"] == 1

    pat = by_name["Pat"]
    assert pat["health"] == "idle"
    assert pat["hfr_latest_as"] == 4.4

    idle = by_name["Idle"]
    assert idle["health"] == "idle"
    assert idle["frames_received"] == 0
    assert idle["hfr_latest_px"] is None

    members = {row["name"]: row for row in session["members"]}
    assert members["Alex"]["frames_accepted"] == 2
    assert members["Alex"]["frames_received"] == 3
    assert members["Alex"]["hfr_median_px"] == 2.0
    assert members["Alex"]["health"] == "active"

    health = {row["name"]: row for row in session["rig_health"]}
    assert health["Alex"]["health"] == "active"
    assert health["Sam"]["health"] == "stale"
    assert health["Idle"]["health"] == "idle"
    assert health["Alex"]["frames_accepted"] == 2
    assert health["Alex"]["hfr_latest_px"] == 1.8


def test_rolling_median_uses_the_newest_measured_window():
    frames = []
    for index in range(HFR_ROLLING_WINDOW + 3):
        frames.append(_sub(
            f"f{index}",
            "alex",
            "accepted",
            _iso(NOW - timedelta(seconds=HFR_ROLLING_WINDOW + 3 - index)),
            hfr_px=float(index + 1),
        ))
    manifest = {
        "members": {"alex": {"name": "Alex", "host": True}},
        "subs": {row["id"]: row for row in frames},
    }
    session = build_session(manifest, [], NOW, target="M42")
    alex = session["array"][0]
    newest = list(range(4, HFR_ROLLING_WINDOW + 4))  # 4..15 inclusive = 12 values
    assert alex["hfr_latest_px"] == float(HFR_ROLLING_WINDOW + 3)
    assert alex["hfr_median_px"] == (newest[5] + newest[6]) / 2
