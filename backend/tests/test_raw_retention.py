"""Plan step 12 (Justin, Nov 24 2026): raw light subs are kept until 1 day after the party ends, then deleted
automatically; masters are kept; the disk guard stops saving raw frames when the disk is nearly full.

Reproduces the gap on main c22db1f/0ad4ead: a light calibrated with bias+dark+flat on arrival kept no raw at all,
nothing ever deleted kept raws, and there was no disk guard."""

from __future__ import annotations

from collections import namedtuple
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.engine import raw_retention as RR
from app.engine.session import StackSession

from engine_helpers import justin_rig, write_calibration, write_lights

GB = 1024 ** 3
Usage = namedtuple("Usage", "total used free")
T_END = datetime(2026, 11, 25, 4, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def plenty_of_disk(monkeypatch):
    monkeypatch.delenv("RAW_DISK_MIN_FREE_GB", raising=False)
    monkeypatch.delenv("RAW_KEEP_AFTER_END_HOURS", raising=False)
    monkeypatch.delenv("RAW_KEEP_PARTIES", raising=False)
    monkeypatch.delenv("RAW_KEEP_STACKS", raising=False)
    monkeypatch.setattr(RR, "_disk_usage", lambda p: Usage(100 * GB, 10 * GB, 90 * GB))


def _stack(root, name="s1", party_id=7):
    s = StackSession.create(root / name, name=name)
    with s._locked():
        s.m["party_id"] = party_id
    s.join("justin", "Justin")
    return s


def _full_cal(s, tmp_path):
    cal = write_calibration(tmp_path / "cal", justin_rig(), n=3)
    s.set_calibration("justin", "asiair", bias=cal["bias"], darks=cal["darks"], flats=cal["flats"])


def _lights(s, tmp_path, n=3, start=0):
    return [s.add_sub("justin", p, rig="asiair") for p in write_lights(tmp_path / f"l{start}", justin_rig(), n, start=start)]


class FakeDB:
    def __init__(self, parties):
        self.parties = parties

    def get(self, _model, pid):
        return self.parties.get(pid)


def _party(status="closed", closed_at=T_END):
    return SimpleNamespace(status=status, closed_at=closed_at)


# ---------------------------------------------------------------- keeping

def test_fully_calibrated_light_keeps_its_raw(tmp_path):
    """Gap: with bias+dark+flat on arrival, main deleted the light's raw at once (only incomplete ones were kept)."""
    s = _stack(tmp_path / "stacks")
    _full_cal(s, tmp_path)
    recs = _lights(s, tmp_path, 2)
    acc = [r for r in recs if r["status"] == "accepted"]
    assert acc and all(set(r["calibrated"]) == {"bias", "dark", "flat"} for r in acc)
    for r in acc:
        assert r["raw"] == "kept"
        assert s._raw_path(r["id"]).exists()
    st = StackSession(s.root).status()["raw"]
    assert st["state"] == "kept" and st["kept"] == len(acc) and st["purge_at"] is None


# ---------------------------------------------------------------- disk guard

@pytest.mark.parametrize("free_gb,low", [(15.0, False), (14.999, True), (40.0, False), (2.0, True)])
def test_disk_guard_threshold(monkeypatch, tmp_path, free_gb, low):
    monkeypatch.setattr(RR, "_disk_usage", lambda p: Usage(100 * GB, 0, int(free_gb * GB)))
    st = RR.disk_state(tmp_path)
    assert st["low"] is low and st["min_free_bytes"] == 15 * GB


def test_disk_guard_threshold_is_configurable(monkeypatch, tmp_path):
    monkeypatch.setenv("RAW_DISK_MIN_FREE_GB", "50")
    monkeypatch.setattr(RR, "_disk_usage", lambda p: Usage(100 * GB, 0, 40 * GB))
    assert RR.disk_state(tmp_path)["low"] is True


def test_disk_low_stops_saving_raws_but_lights_still_count(monkeypatch, tmp_path):
    s = _stack(tmp_path / "stacks")
    first = _lights(s, tmp_path, 1)
    assert first[0]["raw"] == "kept"
    monkeypatch.setattr(RR, "_disk_usage", lambda p: Usage(100 * GB, 0, 3 * GB))
    recs = _lights(s, tmp_path, 2, start=1)
    acc = [r for r in recs if r["status"] == "accepted"]
    assert acc, "lights are never refused for disk space"
    for r in acc:
        assert r["raw"] == "skipped_disk_low"
        assert not s._raw_path(r["id"]).exists()
    s = StackSession(s.root)
    assert s.m["raw_guard"]["low"] is True
    assert any(e["kind"] == "disk_low" for e in s.m["events"])
    st = s.status()["raw"]
    assert st["state"] == "partial" and st["skipped_disk_low"] == len(acc) and st["disk_low"] is True
    # space comes back: raws are saved again and the room hears disk_ok
    monkeypatch.setattr(RR, "_disk_usage", lambda p: Usage(100 * GB, 0, 60 * GB))
    later = _lights(s, tmp_path, 1, start=5)
    assert later[0]["raw"] == "kept"
    s = StackSession(s.root)
    assert s.m["raw_guard"]["low"] is False and s.m["events"][-1]["kind"] in ("disk_ok", "sub") \
        or any(e["kind"] == "disk_ok" for e in s.m["events"])


# ---------------------------------------------------------------- the 1-day purge

def _party_stack_with_masters(tmp_path, name="s1", party_id=7):
    s = _stack(tmp_path / "stacks", name, party_id)
    cal = write_calibration(tmp_path / f"cal{name}", justin_rig(), n=3)
    s.set_calibration("justin", "asiair", darks=cal["darks"], flats=cal["flats"])
    recs = _lights(s, tmp_path / name, 3)
    s.integrate()
    return StackSession(s.root), recs


def _masters(s):
    # masters and their records; calibration raw frames and the hidden .npy caches next to the masters are not kept
    return sorted(p.relative_to(s.root) for p in list((s.root / "outputs").rglob("*")) + list((s.root / "calib").rglob("*"))
                  if p.is_file() and "raw" not in p.relative_to(s.root).parts and not p.name.startswith("."))


def test_nothing_deleted_before_one_day_after_party_end(tmp_path):
    s, recs = _party_stack_with_masters(tmp_path)
    raws = sorted((s.root / "raw").glob("*.fits"))
    assert raws
    db = FakeDB({7: _party()})
    for now in (T_END - timedelta(days=3), T_END, T_END + timedelta(hours=23, minutes=59, seconds=59)):
        assert RR.sweep(db, tmp_path / "stacks", now) == []
    assert sorted((s.root / "raw").glob("*.fits")) == raws
    # running or reopened parties are never swept, whatever the time
    for p in (_party("live", None), _party("voting", None), _party("live", T_END - timedelta(days=9))):
        assert RR.sweep(FakeDB({7: p}), tmp_path / "stacks", T_END + timedelta(days=30)) == []
    assert sorted((s.root / "raw").glob("*.fits")) == raws


def test_raws_deleted_one_day_after_end_masters_survive(tmp_path):
    s, recs = _party_stack_with_masters(tmp_path)
    keep = _masters(s)
    assert any(str(p).startswith("outputs") for p in keep) and any(p.name == "master_flat.fits" for p in keep)
    n_raw = len(list((s.root / "raw").glob("*.fits")))
    out = RR.sweep(FakeDB({7: _party()}), tmp_path / "stacks", T_END + timedelta(hours=24))
    assert [(o["stack"], o["party_id"], o["lights"]) for o in out] == [("s1", 7, n_raw)] and out[0]["bytes"] > 0
    assert list((s.root / "raw").glob("*.fits")) == []
    assert _masters(s) == keep  # group/per-filter masters and master calibration frames stay
    s = StackSession(s.root)
    assert all(sub.get("raw") == "purged" for sub in s.m["subs"].values() if sub["status"] == "accepted")
    st = s.raw_summary(T_END, True)
    assert st["state"] == "deleted" and st["purged_at"] and st["purge_at"] is None
    # the next sweep has nothing to do
    assert RR.sweep(FakeDB({7: _party()}), tmp_path / "stacks", T_END + timedelta(days=2)) == []


def test_sweep_only_touches_due_parties(tmp_path):
    a, _ = _party_stack_with_masters(tmp_path, "sa", 7)
    b, _ = _party_stack_with_masters(tmp_path, "sb", 8)
    solo = _stack(tmp_path / "stacks", "solo", None)
    _lights(solo, tmp_path / "solo", 1)
    with solo._locked():  # solo session still going (last upload just now): not due yet
        for sub in solo.m["subs"].values():
            sub["received_at"] = (T_END + timedelta(hours=20)).isoformat()
    db = FakeDB({7: _party(closed_at=T_END), 8: _party(closed_at=T_END + timedelta(hours=12))})
    out = RR.sweep(db, tmp_path / "stacks", T_END + timedelta(hours=25))
    assert [o["stack"] for o in out] == ["sa"]
    assert list((b.root / "raw").glob("*.fits")) and list((solo.root / "raw").glob("*.fits"))


def test_purge_window_is_configurable(monkeypatch, tmp_path):
    monkeypatch.setenv("RAW_KEEP_AFTER_END_HOURS", "48")
    assert not RR.due(T_END, T_END + timedelta(hours=47))
    assert RR.due(T_END, T_END + timedelta(hours=48))
    assert RR.purge_at(T_END.replace(tzinfo=None)) == T_END + timedelta(hours=48)  # naive DB timestamps are UTC


def test_summary_shows_when_raws_go(tmp_path):
    s, _ = _party_stack_with_masters(tmp_path)
    st = s.raw_summary(T_END, True)
    assert st["state"] == "kept" and st["purge_at"] == (T_END + timedelta(hours=24)).isoformat()
    assert s.raw_summary()["purge_at"] is None  # party still running


def test_kept_raws_do_not_rerun_fully_calibrated_lights(tmp_path):
    """Keeping every raw must not make each master rebuild redo lights that were fully calibrated on arrival."""
    s = _stack(tmp_path / "stacks")
    _full_cal(s, tmp_path)
    _lights(s, tmp_path, 2)
    cal = write_calibration(tmp_path / "cal2", justin_rig(), n=4)
    s.set_calibration("justin", "asiair", bias=cal["bias"], darks=cal["darks"], flats=cal["flats"])
    assert s.recalibrate("justin", "asiair", integrate_now=False)["recalibrated"] == []


# ---------------------------------------------------------------- gaps closed (Justin, Nov 24 22:44 UTC)
# Calibration raws and caches follow party end + 1 day too (masters kept); solo stacks get the same rule from the
# solo session end (last upload); once cleared, nothing offers or runs a re-calibration / re-stack.
# On 40dad11 these fail: calibration raws, cache/*.npy and solo raws all stayed on disk forever.

import json
import os
import shutil

from astropy.io import fits

from app.engine import master_library as ML
from app.engine.session import SessionError


def _with_calib_raws(s, tmp_path, name="s1"):
    """Calibration frames stored the way POST /calibration stores them (calib/<m>/<rig>/raw/<kind>/NNNN.fits)."""
    cal = write_calibration(tmp_path / f"calraw{name}", justin_rig(), n=3)
    raw = s.root / "calib" / "justin" / "asiair" / "raw"
    for kind, key in (("dark", "darks"), ("flat", "flats"), ("bias", "bias")):
        (raw / kind).mkdir(parents=True, exist_ok=True)
        for i, p in enumerate(cal[key]):
            shutil.copy(p, raw / kind / f"{i:04d}.fits")
    (raw / "frames.json").write_text("[]")
    return raw


def _files(root, pattern):
    return sorted(p for p in root.rglob(pattern) if p.is_file())


def test_calibration_raws_and_caches_go_with_the_lights_masters_stay(tmp_path):
    s, _ = _party_stack_with_masters(tmp_path)
    raw = _with_calib_raws(s, tmp_path)
    s = StackSession(s.root)
    keep = sorted(p.relative_to(s.root) for p in _files(s.root / "outputs", "*")) + \
        sorted(p.relative_to(s.root) for p in _files(s.root / "calib", "master_*.fits"))
    assert _files(raw, "*.fits") and _files(s.root / "cache", "*.npy")
    db = FakeDB({7: _party()})
    assert RR.sweep(db, tmp_path / "stacks", T_END + timedelta(hours=23)) == []
    assert _files(raw, "*.fits") and _files(s.root / "cache", "*.npy"), "nothing goes before end + 1 day"
    out = RR.sweep(db, tmp_path / "stacks", T_END + timedelta(hours=24))
    assert len(out) == 1 and out[0]["calib_frames"] >= 9 and out[0]["cache_files"] > 0 and out[0]["lights"] > 0
    assert _files(raw, "*.fits") == []
    assert _files(s.root / "cache", "*.npy") == [] and _files(s.root / "cache", "*.npz") == []
    assert list(s.root.glob("calib/*/*/.*.npy")) == []  # hidden master / hot-pixel caches
    after = sorted(p.relative_to(s.root) for p in _files(s.root / "outputs", "*")) + \
        sorted(p.relative_to(s.root) for p in _files(s.root / "calib", "master_*.fits"))
    assert after == keep, "group/per-filter masters and master calibration frames are kept"
    s = StackSession(s.root)
    assert any(e["kind"] == "frames_cleared" for e in s.m["events"])
    st = s.raw_summary(T_END, True)
    assert st["state"] == "deleted" and st["frames_cleared"] is True and st["can_recalibrate"] is False


def test_cleared_masters_are_still_found_by_the_library(tmp_path):
    """Calibration frames gone must not hide the masters from later stacks (provenance is written first)."""
    s, recs = _party_stack_with_masters(tmp_path)
    _with_calib_raws(s, tmp_path)
    folder = s.root / "calib" / "justin" / "asiair"
    (folder / "provenance.json").unlink()  # an older stack: provenance only derivable from the raw frames
    RR.sweep(FakeDB({7: _party()}), tmp_path / "stacks", T_END + timedelta(days=2))
    assert json.loads((folder / "provenance.json").read_text())["dark"]["frames"] == 3
    light = ML.frame_meta(fits.getheader(write_lights(tmp_path / "probe", justin_rig(), 1, start=40)[0]))
    found, why = ML.find_masters(tmp_path / "stacks", "justin", light, ["dark"])
    assert "dark" in found, why


def test_cleared_stack_refuses_restack_recalibration_and_new_frames(tmp_path):
    s, _ = _party_stack_with_masters(tmp_path)
    RR.sweep(FakeDB({7: _party()}), tmp_path / "stacks", T_END + timedelta(days=2))
    s = StackSession(s.root)
    for call in (lambda: s.integrate(),
                 lambda: s.add_sub("justin", write_lights(tmp_path / "late", justin_rig(), 1, start=50)[0], rig="asiair"),
                 lambda: s.set_calibration("justin", "asiair", darks=write_calibration(tmp_path / "c3", justin_rig(), n=2)["darks"])):
        with pytest.raises(SessionError) as e:
            call()
        assert e.value.code == 409 and "raw frames were deleted" in str(e.value)
    assert s.recalibrate("justin", "asiair")["frames_cleared"] is True
    assert s.live_preview() is None
    cs = s.calibration_state()
    assert cs["frames_cleared"] is True and cs["stale"] == 0
    assert cs["raw"]["justin"]["available"] == 0 and cs["raw"]["justin"]["deleted"] == cs["accepted"]


def test_calibration_state_counts_raws_left_to_recalibrate_from(monkeypatch, tmp_path):
    s = _stack(tmp_path / "stacks")
    _lights(s, tmp_path, 2)
    monkeypatch.setattr(RR, "_disk_usage", lambda p: Usage(100 * GB, 0, 3 * GB))
    _lights(s, tmp_path, 2, start=2)
    raw = StackSession(s.root).calibration_state()["raw"]["justin"]
    assert raw == {"available": 2, "deleted": 0, "disk_low": 2}


def _solo(tmp_path, name="solo"):
    s = _stack(tmp_path / "stacks", name, None)
    _lights(s, tmp_path / name, 2)
    return StackSession(s.root)


def _set_received(s, when):
    with s._locked():
        for sub in s.m["subs"].values():
            sub["received_at"] = when.isoformat()
        for rigs in s.m["calibration"].values():
            for info in rigs.values():
                info["updated_at"] = when.isoformat()


def test_solo_stack_cleared_one_day_after_its_last_upload(tmp_path):
    s = _solo(tmp_path)
    _set_received(s, T_END)
    assert RR.solo_end(StackSession(s.root).m) == T_END
    db = FakeDB({})
    assert RR.sweep(db, tmp_path / "stacks", T_END + timedelta(hours=23, minutes=59)) == []
    assert list((s.root / "raw").glob("*.fits")) and _files(s.root / "cache", "*.npy")
    st = StackSession(s.root).raw_summary()
    assert st["solo"] is True and st["purge_at"] == (T_END + timedelta(hours=24)).isoformat()
    out = RR.sweep(db, tmp_path / "stacks", T_END + timedelta(hours=24))
    assert [o["stack"] for o in out] == ["solo"] and out[0]["party_id"] is None
    assert list((s.root / "raw").glob("*.fits")) == [] and _files(s.root / "cache", "*.npy") == []
    assert StackSession(s.root).raw_summary()["state"] == "deleted"


def test_solo_session_end_moves_with_each_upload(tmp_path):
    s = _solo(tmp_path)
    _set_received(s, T_END)
    late = _lights(s, tmp_path / "solo2", 1, start=9)[0]
    with s._locked():
        s.m["subs"][late["id"]]["received_at"] = (T_END + timedelta(hours=20)).isoformat()
    assert RR.solo_end(StackSession(s.root).m) == T_END + timedelta(hours=20)
    assert RR.sweep(FakeDB({}), tmp_path / "stacks", T_END + timedelta(hours=25)) == []
    out = RR.sweep(FakeDB({}), tmp_path / "stacks", T_END + timedelta(hours=44))
    assert [o["stack"] for o in out] == ["solo"]


# ---------------------------------------------------------------- keep lists (Justin, Nov 26 2026: party 50 IC 342)

def test_keep_lists_parse_comma_separated_ids(monkeypatch):
    monkeypatch.setenv("RAW_KEEP_PARTIES", " 50, 7 ,nope,")
    monkeypatch.setenv("RAW_KEEP_STACKS", " 84ad7f790beb, ")
    assert RR.keep_parties() == {50, 7}
    assert RR.keep_stacks() == {"84ad7f790beb"}
    monkeypatch.delenv("RAW_KEEP_PARTIES")
    monkeypatch.delenv("RAW_KEEP_STACKS")
    assert RR.keep_parties() == set() and RR.keep_stacks() == set()


def test_listed_party_is_never_purged_other_due_stacks_still_are(monkeypatch, tmp_path):
    """Fails on 5f0ef89: RAW_KEEP_PARTIES / RAW_KEEP_STACKS are ignored and every due stack is swept.
    After the fix, party 50 and a named stack are kept; every other due stack still follows the 1-day rule."""
    keep, _ = _party_stack_with_masters(tmp_path, "keep50", 50)
    other, _ = _party_stack_with_masters(tmp_path, "other", 7)
    named, _ = _party_stack_with_masters(tmp_path, "named", 9)
    solo = _stack(tmp_path / "stacks", "solo84", None)
    _lights(solo, tmp_path / "solo84", 1)
    with solo._locked():
        for sub in solo.m["subs"].values():
            sub["received_at"] = (T_END - timedelta(hours=1)).isoformat()
    monkeypatch.setenv("RAW_KEEP_PARTIES", "50")
    monkeypatch.setenv("RAW_KEEP_STACKS", "named")
    db = FakeDB({50: _party(), 7: _party(), 9: _party()})
    out = RR.sweep(db, tmp_path / "stacks", T_END + timedelta(hours=24))
    assert [o["stack"] for o in out] == ["other", "solo84"]
    assert list((keep.root / "raw").glob("*.fits")) and not StackSession(keep.root).m.get("raw_purged_at")
    assert list((named.root / "raw").glob("*.fits")) and not StackSession(named.root).m.get("raw_purged_at")
    assert list((other.root / "raw").glob("*.fits")) == []
    assert list((solo.root / "raw").glob("*.fits")) == []
