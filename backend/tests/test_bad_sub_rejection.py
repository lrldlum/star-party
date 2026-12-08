"""Step 2 of the multi-camera workflow: bad-sub rejection against each member+rig's own accepted subs."""
from __future__ import annotations

import pytest

from app.engine import synth
from app.engine.session import StackSession
from app.engine.stars import background_limit, relative_reject, rig_baseline
from engine_helpers import SKY, friend_rig, justin_rig


def _session(tmp_path):
    s = StackSession.create(tmp_path / "stack", name="bad-sub test")
    for m in ("justin", "amy"):
        s.join(m)
    return s


def _add(s, tmp_path, who, rig, i, **kw):
    data = synth.make_light(SKY, rig, 60.0, dither=(i * 1.3, -i * 0.7), index=i, trail_px=kw.pop("trail_px", 0.0))
    p = synth.write_asiair_fits(tmp_path / f"{who}_{i:02d}.fits", data, rig)
    return s.add_sub(who, p, rig=rig.name)


# ------------------------------------------------------------------ pure rule
def _q(fwhm, stars, bg):
    return {"fwhm_px": fwhm, "star_count": stars, "background": bg}


def test_baseline_needs_three_subs():
    assert rig_baseline([_q(3, 40, 1000), _q(3, 40, 1000)]) is None
    base = rig_baseline([_q(3, 40, 1000)] * 3)
    assert base is not None and base.n == 3


def test_relative_rules_and_reasons():
    base = rig_baseline([_q(3.0, 40, 1000), _q(3.1, 42, 1000), _q(2.9, 38, 1000)])
    assert relative_reject(_q(3.2, 41, 1000), base) == (None, [])
    reason, flags = relative_reject(_q(4.8, 40, 1000), base)
    assert flags == ["rel_fwhm"] and "FWHM 4.80 px" in reason and "median 3.00 px" in reason
    reason, flags = relative_reject(_q(3.0, 15, 1000), base)
    assert flags == ["rel_stars"] and "15 stars" in reason
    reason, flags = relative_reject(_q(3.0, 40, 1500), base)
    assert flags == ["rel_background"] and "bright background" in reason
    assert relative_reject(_q(9, 1, 9e4), None) == (None, [])


def test_background_limit_has_a_floor_when_mad_is_zero():
    base = rig_baseline([_q(3, 40, 1000)] * 4)
    assert base.background_mad == 0
    assert background_limit(base) == pytest.approx(1100)
    assert relative_reject(_q(3, 40, 1050), base) == (None, [])


# ------------------------------------------------------------------ session
def test_soft_sub_rejected_against_rig_median(tmp_path):
    s = _session(tmp_path)
    J = justin_rig()
    for i in range(3):
        assert _add(s, tmp_path, "justin", J, i)["status"] == "accepted"
    r = _add(s, tmp_path, "justin", justin_rig(fwhm_arcsec=3.2 * 2.2), 3)
    assert r["status"] == "rejected" and "rel_fwhm" in r["flags"]
    assert "this rig's median" in r["reason"]


def test_trailed_sub_still_rejected(tmp_path):
    s = _session(tmp_path)
    J = justin_rig()
    for i in range(3):
        _add(s, tmp_path, "justin", J, i)
    r = _add(s, tmp_path, "justin", J, 3, trail_px=14.0)
    assert r["status"] == "rejected" and "trail" in r["reason"]


def test_cloudy_sub_rejected_for_bright_background(tmp_path):
    s = _session(tmp_path)
    J = justin_rig()
    for i in range(3):
        _add(s, tmp_path, "justin", J, i)
    r = _add(s, tmp_path, "justin", justin_rig(sky_rate=60.0), 3)
    assert r["status"] == "rejected" and "rel_background" in r["flags"]
    assert "bright background" in r["reason"]


def test_baseline_is_per_member_and_rig(tmp_path):
    s = _session(tmp_path)
    J, F = justin_rig(), friend_rig()
    for i in range(3):
        _add(s, tmp_path, "justin", J, i)
    # amy's first subs are judged on their own, not against justin's rig
    for i in range(3, 6):
        assert _add(s, tmp_path, "amy", F, i)["status"] == "accepted"
    assert s._rig_baseline("amy", F.name, "color").n == 3
    assert s._rig_baseline("justin", J.name, "color").n == 3


def test_few_star_sub_not_accepted_by_phase_fallback(tmp_path):
    s = _session(tmp_path)
    J = justin_rig()
    for i in range(3):
        _add(s, tmp_path, "justin", J, i)
    assert s.m["live"].get("phase_fallback", True)
    r = _add(s, tmp_path, "justin", justin_rig(sky_rate=400.0), 3)
    assert r["quality"]["star_count"] < 8
    assert r["status"] == "rejected" and "too few stars" in r["reason"]
    assert "phase_aligned" not in (r.get("flags") or [])
