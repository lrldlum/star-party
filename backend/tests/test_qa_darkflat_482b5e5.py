"""QA third re-review, rig-features 482b5e5 / 75b2656 (Nov 25 2026): get_stack party-end cache staleness and
concurrency, the in-stack vs library flat-dark temperature split, and P3-E master dark vs flats at another gain."""
from __future__ import annotations

import random
import threading
from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np
import pytest
from astropy.io import fits

from app import db as DB
from app import engine_routes as ER
from app import party_logic as PL
from app.engine import synth
from app.engine.session import StackSession


# ---------------------------------------------------------------- get_stack party-end cache

class _FakeDB:
    def __init__(self, parties):
        self.parties = parties

    def get(self, _model, pid):
        return self.parties.get(int(pid))

    def add(self, _obj):
        pass

    def commit(self):
        pass

    def refresh(self, _obj):
        pass


@pytest.fixture()
def fake_db(monkeypatch):
    parties = {}
    fdb = _FakeDB(parties)

    @contextmanager
    def fake_session():
        yield fdb

    monkeypatch.setattr(DB, "session", fake_session)
    getattr(ER, "_party_end_cache", {}).clear()
    return fdb


def test_c1_ending_a_party_is_seen_by_the_next_get_stack(fake_db):
    """C1: a phone polls GET /stacks/{id} (party live, cached as not ended); the host ends the party; the very next
    poll must report the party ended (raw-retention date), not up to 60 s later."""
    p = SimpleNamespace(id=7001, status="live", closed_at=None, target_id=1)
    fake_db.parties[7001] = p
    assert ER._party_end(7001) == (False, None)
    PL.end_party(fake_db, p)
    ended, closed_at = ER._party_end(7001)
    assert ended and closed_at == p.closed_at


def test_c2_reopening_a_party_is_seen_by_the_next_get_stack(fake_db):
    """C2: admin reopens an ended party (set_party_state 'active', closed_at cleared): the next poll must not keep
    saying the raws will be deleted at closed_at + 1 day."""
    p = SimpleNamespace(id=7002, status="live", closed_at=None, target_id=1, vote_closes_at=None)
    fake_db.parties[7002] = p
    PL.end_party(fake_db, p)
    assert ER._party_end(7002)[0] is True
    PL.set_party_state(fake_db, p, "active")
    assert ER._party_end(7002) == (False, None)


def test_c3_concurrent_polls_are_safe_and_correct(fake_db):
    """C3: 8 threads x 1500 polls over 3000 party ids (forces the >2048 clear() while others read/write)."""
    for i in range(3000):
        fake_db.parties[i + 1] = SimpleNamespace(id=i + 1, status="closed" if i % 2 else "live", closed_at=None)
    errors = []

    def worker(seed):
        rng = random.Random(seed)
        try:
            for _ in range(1500):
                pid = rng.randint(1, 3000)
                ended, _ = ER._party_end(pid)
                if ended != (fake_db.parties[pid].status == "closed"):
                    errors.append((pid, ended))
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))

    ts = [threading.Thread(target=worker, args=(s,)) for s in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errors == []


# ---------------------------------------------------------------- flat darks: in-stack lenient, library strict

def _rig(**kw):
    base = dict(name="j", width=360, height=260, scale=2.0, seed=5, vignetting=0.35, bias=500.0, bayer=None)
    base.update(kw)
    return synth.Rig(**base)


def _write(path, data, rig, typ, exptime, temp=-10.0, gain=100, offset=50):
    path.parent.mkdir(parents=True, exist_ok=True)
    p = synth.write_asiair_fits(path, data, rig, typ, exptime)
    with fits.open(p, mode="update") as h:
        h[0].header["GAIN"] = gain
        h[0].header["OFFSET"] = offset
        h[0].header["DATE-OBS"] = "2026-11-14T02:00:00.000"
        if temp is None:
            h[0].header.pop("CCD-TEMP", None)
            h[0].header.pop("SET-TEMP", None)
        else:
            h[0].header["CCD-TEMP"] = temp
            h[0].header["SET-TEMP"] = temp
    return p


def _stack(root, name):
    s = StackSession.create(root / name, name=name)
    s.join("justin", "Justin")
    return s


@pytest.mark.parametrize("old_temp,new_temp", [(14.0, 18.0), (None, None), (None, 18.0)])
def test_l1_library_flat_darks_keep_the_strict_rule(tmp_path, old_temp, new_temp):
    """L1: a saved master flat dark from another night is reused only with both temps known and within 2 C (3 s
    flats). 4 C apart, or a temperature unknown, must not be reused even though in-stack frames are now lenient."""
    rig = _rig()
    root = tmp_path / "stacks"
    old = _stack(root, "old")
    f1 = [_write(tmp_path / f"o/Flat_{i}.fits", synth.make_flat(rig, index=i), rig, "Flat", 3.0, temp=old_temp) for i in range(3)]
    d1 = [_write(tmp_path / f"o/DF_{i}.fits", synth.make_dark(rig, 3.0, index=50 + i), rig, "Dark Flat", 3.0, temp=old_temp) for i in range(3)]
    info_old = old.set_calibration("justin", "asiair", flats=f1, dark_flats=d1, bayer=False)
    assert info_old["darkflat"] and not info_old.get("skipped")  # in-stack: accepted (lenient)
    new = _stack(root, "new")
    f2 = [_write(tmp_path / f"n/Flat_{i}.fits", synth.make_flat(rig, index=i), rig, "Flat", 3.0, temp=new_temp) for i in range(3)]
    info = new.set_calibration("justin", "asiair", flats=f2, bayer=False)
    assert "darkflat" not in (info.get("reused") or {}), info.get("notes")


def test_l2_in_stack_flat_darks_beyond_5c_are_still_refused(tmp_path):
    """L2: the lenient in-stack rule has an edge: 6 C apart at 3 s is refused with a reason."""
    rig = _rig()
    s = _stack(tmp_path / "stacks", "s")
    f = [_write(tmp_path / f"c/Flat_{i}.fits", synth.make_flat(rig, index=i), rig, "Flat", 3.0, temp=18.0) for i in range(3)]
    d = [_write(tmp_path / f"c/DF_{i}.fits", synth.make_dark(rig, 3.0, index=50 + i), rig, "Dark Flat", 3.0, temp=12.0) for i in range(3)]
    info = s.set_calibration("justin", "asiair", flats=f, dark_flats=d, bayer=False)
    assert info["skipped"]["darkflat"]["count"] == 3


# ---------------------------------------------------------------- P3-E: a master dark only fits flats at its gain

def test_e1_master_dark_at_another_gain_does_not_calibrate_the_flats(tmp_path):
    """E1: 5 s EAA lights + 5 s darks at gain 100 / offset 50 (500 ADU), 5 s flats shot at gain 0 / offset 30
    (300 ADU). The master dark matches the flats' exposure but not their gain/offset: subtracting it takes 200 ADU
    too much out of every flat pixel. It must not be used for the flats (bias / nothing instead)."""
    light_rig, flat_rig = _rig(bias=500.0), _rig(bias=300.0)
    s = _stack(tmp_path / "stacks", "s")
    darks = [_write(tmp_path / f"d/Dark_{i}.fits", synth.make_dark(light_rig, 5.0, index=20 + i), light_rig, "Dark", 5.0) for i in range(3)]
    flats = [_write(tmp_path / f"f/Flat_{i}.fits", synth.make_flat(flat_rig, level=4000.0, index=i), flat_rig, "Flat", 5.0, gain=0, offset=30)
             for i in range(3)]
    info = s.set_calibration("justin", "asiair", flats=flats, darks=darks, bayer=False)
    assert not any("master dark" in n and "flat dark-subtracted" in n for n in info["notes"]), info["notes"]
