"""Lights + flats + flat darks, no darks and no bias (Justin's workflow; any camera).

Gap reproduced here (fails on main c22db1f): with flats and flat darks but no bias or dark, the light's sensor
offset is divided by the flat, which leaves an inverse-vignetting gradient (offset / F). The fix (see
docs/calibration_offset.md) removes the light offset first: a matching library master bias, else this rig's
master flat dark when it matches the light's camera/gain/offset, else a pedestal fitted from the flat's vignetting.
Also: darkflat is a library kind matched to the flats, and each member's flats/flat darks build their own master.

QA P3-F: symbols that are new on this branch are imported inside the tests that use them, so the base-compatible
tests here (and QA's Q1 in test_qa_darkflat_edges.py) fail on c22db1f on their assertions, not on an ImportError.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from astropy.io import fits

from app.engine import synth
from app.engine.calibration import CalibrationSet
from app.engine.master_library import KINDS, frame_meta, match
from app.engine import session as S
from app.engine.session import StackSession

SKY0 = dataclasses.replace(synth.make_sky(seed=3, n_stars=250), nebula=[])  # flat sky: any residual is the flat's


def _rig(**kw):
    base = dict(name="j", width=360, height=260, scale=2.0, seed=5, vignetting=0.35, bias=500.0)
    base.update(kw)
    return synth.Rig(**base)


def _write(path, data, rig, typ, exptime, gain=100, offset=50, temp=-10.0, date="2026-11-14T02:00:00.000"):
    p = synth.write_asiair_fits(path, data, rig, typ, exptime)
    with fits.open(p, mode="update") as h:
        h[0].header["GAIN"] = gain
        h[0].header["OFFSET"] = offset
        h[0].header["CCD-TEMP"] = temp
        h[0].header["DATE-OBS"] = date
    return p


def _flats_and_darkflats(folder, rig, n=5, flat_exp=1.5, **hdr):
    flats = [_write(folder / f"Flat_{i}.fits", synth.make_flat(rig, index=i), rig, "Flat", flat_exp, **hdr) for i in range(n)]
    dfs = [_write(folder / f"DarkFlat_{i}.fits", synth.make_dark(rig, flat_exp, index=50 + i), rig, "Dark Flat", flat_exp, **hdr)
           for i in range(n)]
    return flats, dfs


def _light(folder, rig, i=0, exptime=120.0, **hdr):
    data = synth.make_light(SKY0, rig, exptime, (0.0, 0.0), index=i)
    return _write(folder / f"Light_{i:04d}.fits", data, rig, "Light", exptime, **hdr)


def _gradient(cal_light: np.ndarray, bayer=True) -> float:
    """Residual flat-field error: background in the corners vs the centre, as a fraction of the centre."""
    h, w = cal_light.shape
    g = cal_light[0::2, 1::2] if bayer else cal_light  # one green cell (any cell would do)
    gh, gw = g.shape
    cy, cx = gh // 2, gw // 2
    centre = np.median(g[cy - gh // 8:cy + gh // 8, cx - gw // 8:cx + gw // 8])
    k = max(4, gh // 10)
    corners = np.median(np.concatenate([g[:k, :k].ravel(), g[:k, -k:].ravel(), g[-k:, :k].ravel(), g[-k:, -k:].ravel()]))
    return float(abs(corners - centre) / centre)


@pytest.fixture()
def stacks(tmp_path):
    cache = getattr(S, "_lib_bias_cache", {})  # absent on c22db1f: the test then fails on its assertion (P3-F)
    cache.clear()
    yield tmp_path / "stacks"
    cache.clear()


def _stack(root, name="s1", members=("justin",)):
    s = StackSession.create(root / name, name=name)
    for m in members:
        s.join(m, m.title())
    return s


# ---------------------------------------------------------------- the gap and its fix

def test_flat_darks_only_old_path_leaves_a_gradient(tmp_path):
    """Documents the gap: build + apply exactly as before (no offset handling) skews the flat correction."""
    rig = _rig()
    flats, dfs = _flats_and_darkflats(tmp_path, rig)
    cal = CalibrationSet.build(flats=flats, dark_flats=dfs)
    raw = fits.getdata(_light(tmp_path, rig)).astype(np.float32)
    old = cal.apply(raw)  # fit_pedestal off, no offset frame: the pre-fix behaviour
    assert _gradient(old) > 0.10


def test_session_flats_plus_flat_darks_flattens_the_light(stacks, tmp_path):
    """The reproducing test: through the session (what a party stack does), the calibrated light is flat."""
    rig = _rig()
    s = _stack(stacks)
    flats, dfs = _flats_and_darkflats(tmp_path / "cal", rig)
    info = s.set_calibration("justin", "asiair", flats=flats, dark_flats=dfs)
    assert info["flat"] and info["darkflat"] and not info["bias"] and not info["dark"]
    assert (s.root / "calib/justin/asiair/master_darkflat.fits").exists()
    lp = _light(tmp_path, rig)
    cal = s._load_calibration("justin", "asiair", S._light_meta(lp))
    out = cal.apply(fits.getdata(lp).astype(np.float32))
    assert cal.last_offset["source"].startswith("master flat dark")
    assert abs(cal.last_offset["adu"] - 500) < 5
    assert _gradient(out) < 0.01


def test_fitted_pedestal_when_flat_darks_do_not_match_the_light(stacks, tmp_path):
    """Flat darks at another gain (offset differs) cannot stand in for a bias: the pedestal is fitted instead."""
    rig_flat = _rig(bias=300.0)  # flats shot at gain 0 / offset 30 -> 300 ADU pedestal
    rig_light = _rig(bias=500.0)
    s = _stack(stacks)
    flats, dfs = _flats_and_darkflats(tmp_path / "cal", rig_flat, gain=0, offset=30)
    s.set_calibration("justin", "asiair", flats=flats, dark_flats=dfs)
    lp = _light(tmp_path, rig_light)
    cal = s._load_calibration("justin", "asiair", S._light_meta(lp))
    out = cal.apply(fits.getdata(lp).astype(np.float32))
    assert cal.last_offset["source"] == "fitted"
    assert cal.last_offset["adu"] == pytest.approx(500, abs=25)
    assert _gradient(out) < 0.02


def test_library_master_bias_is_preferred(stacks, tmp_path):
    """A master bias from an earlier stack that matches the light (camera, gain, offset) wins over the flat dark."""
    rig = _rig()
    old = _stack(stacks, "old")
    biases = [_write(tmp_path / "b" / f"Bias_{i}.fits", synth.make_bias(rig, i), rig, "Bias", 0.0001) for i in range(5)]
    old.set_calibration("justin", "asiair", bias=biases)
    s = _stack(stacks, "new")
    flats, dfs = _flats_and_darkflats(tmp_path / "cal", rig)
    s.set_calibration("justin", "asiair", flats=flats, dark_flats=dfs)
    lp = _light(tmp_path, rig)
    cal = s._load_calibration("justin", "asiair", S._light_meta(lp))
    out = cal.apply(fits.getdata(lp).astype(np.float32))
    assert cal.last_offset["source"] == "library master bias (old)"
    assert _gradient(out) < 0.01
    # a bias at another offset is not a match
    S._lib_bias_cache.clear()
    lp2 = _light(tmp_path / "o", rig, offset=70)
    cal2 = s._load_calibration("justin", "asiair", S._light_meta(lp2))
    cal2.apply(fits.getdata(lp2).astype(np.float32))
    assert cal2.last_offset["source"] != "library master bias (old)"


def test_add_sub_records_how_the_offset_was_removed(stacks, tmp_path):
    rig = _rig()
    s = _stack(stacks)
    flats, dfs = _flats_and_darkflats(tmp_path / "cal", rig)
    s.set_calibration("justin", "asiair", flats=flats, dark_flats=dfs)
    rec = s.add_sub("justin", _light(tmp_path, rig), rig="asiair")
    assert rec["calibrated"] == ["flat"]
    assert rec["offset"]["source"].startswith("master flat dark")


def test_recalibrate_applies_the_offset_to_early_lights(stacks, tmp_path):
    """Lights first, flats + flat darks later (the usual order): the recalibrated light gets the offset too."""
    rig = _rig()
    s = _stack(stacks)
    r1 = s.add_sub("justin", _light(tmp_path, rig, 0), rig="asiair")
    s.add_sub("justin", _light(tmp_path, rig, 1), rig="asiair")
    flats, dfs = _flats_and_darkflats(tmp_path / "cal", rig)
    s.set_calibration("justin", "asiair", flats=flats, dark_flats=dfs)
    out = s.recalibrate("justin", "asiair", integrate_now=False)
    assert r1["id"] in out["recalibrated"]
    assert StackSession(s.root).m["subs"][r1["id"]]["offset"]["source"].startswith("master flat dark")


# ---------------------------------------------------------------- pedestal estimator, any camera

@pytest.mark.parametrize("bias,bayer,vig", [(500.0, "RGGB", 0.35), (2048.0, None, 0.30), (64.0, "GRBG", 0.25),
                                            (3200.0, "RGGB", 0.20)])
def test_estimate_pedestal_any_camera(tmp_path, bias, bayer, vig):
    from app.engine.calibration import estimate_pedestal
    """16-bit OSC (2600-class), 12-bit mono scaled to 16 bits, a low-offset camera, a high-pedestal camera."""
    rig = _rig(bias=bias, bayer=bayer, vignetting=vig, instrument="Generic Cam")
    flat = CalibrationSet.build(flats=[synth.make_flat(rig, index=i) - bias for i in range(3)], bayer=bool(bayer)).flat
    raw = synth.make_light(SKY0, rig, 120.0, (0.0, 0.0), index=1)
    est = estimate_pedestal(raw, flat, bayer=bool(bayer))
    assert est["ok"]
    assert est["adu"] == pytest.approx(bias, abs=max(15.0, 0.03 * bias))


def test_estimate_pedestal_skips_an_even_flat():
    from app.engine.calibration import estimate_pedestal
    flat = np.ones((200, 300), np.float32)
    est = estimate_pedestal(np.full((200, 300), 800, np.float32), flat)
    assert not est["ok"] and est["adu"] == 0.0


def test_estimate_pedestal_never_negative_or_above_the_sky():
    from app.engine.calibration import estimate_pedestal
    rig = _rig(bias=0.0)
    flat = CalibrationSet.build(flats=[synth.make_flat(rig, index=i) for i in range(3)]).flat
    est = estimate_pedestal(synth.make_light(SKY0, rig, 120.0, (0.0, 0.0)), flat)
    assert 0.0 <= est["adu"] < 15


# ---------------------------------------------------------------- library kind: darkflat matched to the flats

def _meta(**kw):
    base = {"camera": "ZWO ASI2600MC PRO", "gain": 100.0, "offset": 50.0, "xbin": 1, "shape": [6248, 4176],
            "bayer": "RGGB", "exptime": 1.5, "temp": -10.0, "filter": None, "date_obs": "2026-11-14T02:00:00"}
    base.update(kw)
    return base


def test_darkflat_is_a_library_kind_matched_like_darks():
    assert "darkflat" in KINDS
    flat = _meta()
    assert match("darkflat", _meta(), flat) is None
    assert match("darkflat", _meta(exptime=1.507), flat) is None  # within 0.5 %
    assert match("darkflat", _meta(exptime=1.6), flat) == "different exposure"
    assert match("darkflat", _meta(exptime=0.0604), _meta(exptime=0.06)) is None  # auto flats: tens of ms
    assert match("darkflat", _meta(exptime=0.07), _meta(exptime=0.06)) == "different exposure"
    assert match("darkflat", _meta(gain=0.0), flat) == "different gain"
    assert match("darkflat", _meta(offset=30.0), flat) == "different offset"
    assert match("darkflat", _meta(temp=-4.0), flat).startswith("sensor")
    assert match("darkflat", _meta(temp=None), flat) == "sensor temperature unknown"
    assert match("darkflat", _meta(camera="ZWO ASI533MC PRO"), flat) == "different camera"


def test_flats_alone_reuse_a_matching_library_flat_dark(stacks, tmp_path):
    rig = _rig()
    old = _stack(stacks, "old")
    flats, dfs = _flats_and_darkflats(tmp_path / "old", rig, flat_exp=1.5)
    old.set_calibration("justin", "asiair", flats=flats, dark_flats=dfs)
    new = _stack(stacks, "new")
    flats2, _ = _flats_and_darkflats(tmp_path / "new", rig, flat_exp=1.5)
    info = new.set_calibration("justin", "asiair", flats=flats2)
    assert info["darkflat"] and info["reused"]["darkflat"]["stack"] == "old"
    assert any("flat dark" in n for n in info["notes"])
    # a flat at another exposure does not take it
    other = _stack(stacks, "other")
    flats3, _ = _flats_and_darkflats(tmp_path / "other", rig, flat_exp=3.0)
    info3 = other.set_calibration("justin", "asiair", flats=flats3)
    assert not info3.get("darkflat") and "reused" not in info3
    # someone else's library is never used
    amy = _stack(stacks, "amy", members=("amy",))
    info4 = amy.set_calibration("amy", "asiair", flats=[f for f in flats2])
    assert not info4.get("darkflat")


# ---------------------------------------------------------------- per member

def test_each_member_gets_their_own_master_flat_from_their_own_flat_darks(stacks, tmp_path):
    j_rig, a_rig = _rig(bias=500.0, vignetting=0.35), _rig(bias=256.0, vignetting=0.15, seed=9, instrument="ZWO ASI533MC Pro")
    s = _stack(stacks, members=("justin", "amy", "bo"))
    jf, jd = _flats_and_darkflats(tmp_path / "j", j_rig)
    af, ad = _flats_and_darkflats(tmp_path / "a", a_rig)
    s.set_calibration("justin", "asiair", flats=jf, dark_flats=jd)
    s.set_calibration("amy", "asiair", flats=af, dark_flats=ad)
    j_master = fits.getdata(s.root / "calib/justin/asiair/master_flat.fits")
    a_master = fits.getdata(s.root / "calib/amy/asiair/master_flat.fits")
    assert not np.allclose(j_master, a_master)
    # each master flat is the member's own vignetting (offset removed by their own flat darks)
    for master, rig in ((j_master, j_rig), (a_master, a_rig)):
        truth = rig.flat_map() / np.median(rig.flat_map())
        assert np.median(np.abs(master / np.median(master) - truth)) < 0.02
    for who, rig in (("justin", j_rig), ("amy", a_rig)):
        lp = _light(tmp_path / who, rig)
        cal = s._load_calibration(who, "asiair", S._light_meta(lp))
        assert _gradient(cal.apply(fits.getdata(lp).astype(np.float32))) < 0.01
    assert s._load_calibration("bo", "asiair").empty  # a member without calibration gets nobody else's


# ---------------------------------------------------------------- QA 581ad03 review fixes (P2-A, P2-B, P3-C, P3-E, P3-F)

def test_pedestal_fit_runs_on_low_vignetting_flats():
    """P2-A: the fit is skipped only below 0.5 % flat spread (was 4 %)."""
    from app.engine import calibration as C
    assert C.PEDESTAL_MIN_SPREAD == 0.005


def test_in_stack_flat_darks_at_another_gain_are_left_out_with_a_reason(tmp_path):
    """P2-B: 0.06 s flats with matching flat darks plus 2 at gain 0 and 2 at 2 s: only the matching ones are used,
    the rest are reported in notes, `skipped` and a calibration_skipped event."""
    rig = _rig()
    s = StackSession.create(tmp_path / "stacks" / "s1", name="s1")
    s.join("justin", "Justin")
    flats = [_write(tmp_path / f"c/Flat_{i}.fits", synth.make_flat(rig, index=i), rig, "Flat", 0.06) for i in range(3)]
    good = [_write(tmp_path / f"c/DF_{i}.fits", synth.make_dark(rig, 0.06, index=50 + i), rig, "Dark Flat", 0.06) for i in range(3)]
    gain0 = [_write(tmp_path / f"c/DFg_{i}.fits", synth.make_dark(rig, 0.06, index=60 + i), rig, "Dark Flat", 0.06, gain=0) for i in range(2)]
    long_ = [_write(tmp_path / f"c/DFl_{i}.fits", synth.make_dark(rig, 2.0, index=70 + i), rig, "Dark Flat", 2.0) for i in range(2)]
    info = s.set_calibration("justin", "asiair", flats=flats, dark_flats=good + gain0 + long_)
    assert info["darkflat"] is True
    assert info["skipped"]["darkflat"]["count"] == 4 and info["skipped"]["darkflat"]["used"] == 3
    assert "different gain" in info["skipped"]["darkflat"]["reason"] and "different exposure" in info["skipped"]["darkflat"]["reason"]
    assert any("4 flat darks not used" in n for n in info["notes"])
    assert any(e["kind"] == "calibration_skipped" and e["count"] == 4 for e in s.m["events"])
    assert "3 flat darks" in " ".join(info["notes"])
    assert s.calibration_state()["masters"]["justin"]["asiair"]["skipped"]["darkflat"]["count"] == 4


def test_short_flats_match_flat_darks_without_a_temperature(tmp_path):
    """P3-C: flats <= 1 s skip the temperature check (uncooled, or no CCD-TEMP); longer flats keep +-2 C."""
    m = _meta(exptime=0.5, temp=None)
    assert match("darkflat", m, _meta(exptime=0.5, temp=18.0)) is None
    assert match("darkflat", _meta(exptime=0.5, temp=5.0), _meta(exptime=0.5, temp=18.0)) is None
    assert match("darkflat", _meta(exptime=3.0, temp=5.0), _meta(exptime=3.0, temp=18.0)) == "sensor 5 C vs 18 C"
    assert match("darkflat", _meta(exptime=3.0, temp=None), _meta(exptime=3.0)) == "sensor temperature unknown"


def test_flat_darks_remove_amp_glow_from_the_master_flat(tmp_path):
    """P3-F: synthetic darks now carry amp glow. 3 s flats on an amp-glow camera: flat darks take the glow out of
    the master flat (< 1 % error); the bias alone leaves it in (> 2 % in the glowing corner)."""
    rig = _rig(bayer=None, amp_glow=150.0, bias=300.0)
    truth = rig.flat_map() / np.median(rig.flat_map())
    flats = [synth.make_flat(rig, level=8000.0, index=i, exptime=3.0) for i in range(5)]
    dfs = [synth.make_dark(rig, 3.0, index=80 + i) for i in range(5)]
    biases = [synth.make_bias(rig, index=90 + i) for i in range(5)]
    corner = (slice(0, 20), slice(-20, None))
    good = CalibrationSet.build(flats=flats, dark_flats=dfs, bayer=False).flat
    bad = CalibrationSet.build(flats=flats, bias=biases, bayer=False).flat
    err = lambda f: float(np.median(np.abs(f[corner] / np.median(f) - truth[corner])))
    assert err(good) < 0.01 and err(bad) > 0.02, (err(good), err(bad))


def test_master_dark_at_the_flats_exposure_calibrates_the_flats(tmp_path):
    """P3-E: 5 s flats + 5 s darks (no flat darks, no bias): the master dark is subtracted from the flats, and a
    dark at another exposure is not."""
    rig = _rig(bayer=None, bias=2048.0)
    flats = [_write(tmp_path / f"f/Flat_{i}.fits", synth.make_flat(rig, level=12000.0, index=i), rig, "Flat", 5.0) for i in range(3)]
    d5 = [_write(tmp_path / f"d/Dark_{i}.fits", synth.make_dark(rig, 5.0, index=20 + i), rig, "Dark", 5.0) for i in range(3)]
    d60 = [_write(tmp_path / f"e/Dark_{i}.fits", synth.make_dark(rig, 60.0, index=30 + i), rig, "Dark", 60.0) for i in range(3)]
    cal = CalibrationSet.build(flats=flats, darks=d5, bayer=False)
    assert any("master dark (5s)" in n for n in cal.notes), cal.notes
    truth = rig.flat_map() / np.median(rig.flat_map())
    assert np.median(np.abs(cal.flat / np.median(cal.flat) - truth)) < 0.01
    # each frame gets exactly one offset subtraction: lights still use the dark only (no pedestal on top)
    assert not cal.needs_offset
    other = CalibrationSet.build(flats=flats, darks=d60, bayer=False)
    assert not any("master dark" in n and "flat dark-subtracted" in n for n in other.notes), other.notes


def test_library_master_dark_at_the_flats_exposure_calibrates_the_flats(tmp_path):
    """QA b856fcc (info): P3-E also when the master dark was reused from the library (adopt_masters), not built in
    this stack. Before: a reused dark was never passed to build, so 5 s flats were only bias-/not offset-corrected."""
    rig = _rig(bayer=None, bias=2048.0)
    root = tmp_path / "stacks"
    a = StackSession.create(root / "a", name="a")
    a.join("justin", "Justin")
    d5 = [_write(tmp_path / f"d/Dark_{i}.fits", synth.make_dark(rig, 5.0, index=20 + i), rig, "Dark", 5.0) for i in range(3)]
    a.set_calibration("justin", "asiair", darks=d5, bayer=False)
    b = StackSession.create(root / "b", name="b")
    b.join("justin", "Justin")
    src = a.root / "calib" / "justin" / "asiair"
    meta = frame_meta(fits.getheader(d5[0]))
    taken = b.adopt_masters("justin", "asiair", {"dark": {"stack": "a", "folder": src, "meta": meta, "frames": 3}})
    assert "dark" in taken
    flats = [_write(tmp_path / f"f/Flat_{i}.fits", synth.make_flat(rig, level=12000.0, index=i), rig, "Flat", 5.0) for i in range(3)]
    info = b.set_calibration("justin", "asiair", flats=flats, bayer=False)
    assert any("saved master dark (5s)" in n for n in info["notes"]), info["notes"]
    flat = fits.getdata(b.root / "calib" / "justin" / "asiair" / "master_flat.fits").astype(np.float64)
    truth = rig.flat_map() / np.median(rig.flat_map())
    assert np.median(np.abs(flat / np.median(flat) - truth)) < 0.01
