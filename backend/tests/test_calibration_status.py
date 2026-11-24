"""CDS (Nov 24 2026): only a missing flat triggers 'No flats'. Flats + flat darks without darks or bias reads as
fully calibrated (Justin's workflow); missing darks/bias never warn when flats are present."""

import pytest

from app.calibration_status import banner_members, calibration_status, warns_no_flats


@pytest.mark.parametrize("cal,status,warn", [
    ({"flat": True, "darkflat": True}, "calibrated", False),           # Justin: lights + flats + flat darks
    ({"flat": True, "darkflat": True, "dark": False, "bias": False}, "calibrated", False),
    ({"flat": True, "dark": True, "bias": True}, "calibrated", False),
    ({"flat": True, "bias": True}, "calibrated", False),
    ({"flat": True}, "flats_only", False),                             # partial, but never a warning
    ({"dark": True, "bias": True}, "no_flats", True),
    ({"darkflat": True}, "no_flats", True),
    ({}, "uncalibrated", True),
    (None, "uncalibrated", True),
])
def test_only_a_missing_flat_warns(cal, status, warn):
    assert calibration_status(cal) == status
    assert warns_no_flats(cal) is warn


def test_banner_names_only_big_contributors_without_flats():
    contrib = [
        {"member": "justin", "minutes": 300, "calibration": {"flat": True, "darkflat": True}},
        {"member": "marco", "minutes": 120, "calibration": {"dark": True, "bias": True}},
        {"member": "eve", "minutes": 20, "calibration": {}},          # < 10 % of 440 min
        {"member": "amy", "minutes": 0, "calibration": {}},
    ]
    assert banner_members(contrib) == ["marco"]
    assert banner_members([{"member": "justin", "minutes": 60, "calibration": {"flat": True, "darkflat": True}}]) == []
    assert banner_members([]) == []


def test_members_payload_carries_the_status(monkeypatch):
    from types import SimpleNamespace
    from app import party_logic as PL
    from app import rigs_routes
    monkeypatch.setattr(PL, "engine_member_activity", lambda pid: {
        "4": {"last_sub_at": None, "calibration": {"flat": True, "darkflat": True}},
        "5": {"last_sub_at": None, "calibration": {"dark": True, "bias": True}}})
    monkeypatch.setattr(rigs_routes, "active_rigs", lambda db, ids: {})
    out = PL._decorate_members(None, SimpleNamespace(id=1), [{"id": 4, "name": "Justin", "is_host": True},
                                                              {"id": 5, "name": "Marco"}])
    assert {m["id"]: m["calibration_status"] for m in out} == {4: "calibrated", 5: "no_flats"}
