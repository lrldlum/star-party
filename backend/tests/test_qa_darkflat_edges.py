"""QA edge cases for flat darks / light offset (review of rig-features 581ad03). Written by QA, Nov 24 2026.

Q1 is a behaviour-level reproduction that uses only APIs that exist on main c22db1f too, so its failure there is a
real calibration failure, not an ImportError. Q2-Q4 probe gaps the branch tests do not cover.
"""
from __future__ import annotations

import dataclasses
import inspect

import numpy as np
import pytest
from astropy.io import fits

from app.engine import synth
from app.engine import calibration as C
from app.engine.calibration import CalibrationSet
from app.engine.session import StackSession

SKY0 = dataclasses.replace(synth.make_sky(seed=3, n_stars=250), nebula=[])


def _rig(**kw):
    base = dict(name="j", width=360, height=260, scale=2.0, seed=5, vignetting=0.35, bias=500.0)
    base.update(kw)
    return synth.Rig(**base)


def _write(path, data, rig, typ, exptime, gain=100, offset=50, temp=-10.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    p = synth.write_asiair_fits(path, data, rig, typ, exptime)
    with fits.open(p, mode="update") as h:
        h[0].header["GAIN"] = gain
        h[0].header["OFFSET"] = offset
        h[0].header["CCD-TEMP"] = temp
        h[0].header["DATE-OBS"] = "2026-11-14T02:00:00.000"
    return p


def _gradient(a, bayer=True):
    g = a[0::2, 1::2] if bayer else a
    gh, gw = g.shape
    cy, cx = gh // 2, gw // 2
    centre = np.median(g[cy - gh // 8:cy + gh // 8, cx - gw // 8:cx + gw // 8])
    k = max(4, gh // 10)
    corners = np.median(np.concatenate([g[:k, :k].ravel(), g[:k, -k:].ravel(), g[-k:, :k].ravel(), g[-k:, -k:].ravel()]))
    return float(abs(corners - centre) / centre)


def _stack(root, name="s1"):
    s = StackSession.create(root / name, name=name)
    s.join("justin", "Justin")
    return s


def _load(s, light_path):
    """_load_calibration with the light's metadata where the code supports it (branch), else without (main)."""
    if "light_meta" in inspect.signature(s._load_calibration).parameters:
        from app.engine.session import _light_meta
        return s._load_calibration("justin", "asiair", _light_meta(light_path))
    return s._load_calibration("justin", "asiair")


def test_q1_repro_flats_plus_flat_darks_light_is_flat(tmp_path):
    """Q1 (fix-proof, behaviour level): lights + flats + flat darks, no bias/dark. Calibrated light must be flat."""
    rig = _rig()
    s = _stack(tmp_path / "stacks")
    flats = [_write(tmp_path / f"c/Flat_{i}.fits", synth.make_flat(rig, index=i), rig, "Flat", 1.5) for i in range(5)]
    dfs = [_write(tmp_path / f"c/DarkFlat_{i}.fits", synth.make_dark(rig, 1.5, index=50 + i), rig, "Dark Flat", 1.5)
           for i in range(5)]
    s.set_calibration("justin", "asiair", flats=flats, dark_flats=dfs)
    lp = _write(tmp_path / "Light_0.fits", synth.make_light(SKY0, rig, 120.0, (0.0, 0.0)), rig, "Light", 120.0)
    out = _load(s, lp).apply(fits.getdata(lp).astype(np.float32), 120.0)
    assert _gradient(out) < 0.01


def _mono_frame(vig, P, S, seed=0, h=1040, w=1560):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = (w - 1) / 2, (h - 1) / 2
    F = (1 - vig * ((xx - cx) ** 2 + (yy - cy) ** 2) / (cx ** 2 + cy ** 2)).astype(np.float32)
    F /= np.median(F)
    L = P + rng.poisson(S * F) + rng.normal(0, 3, F.shape)
    return L.astype(np.float32), F


@pytest.mark.parametrize("vig,P,S", [(0.045, 500, 60), (0.045, 2048, 150), (0.02, 500, 60)])
def test_q2_small_vignetting_still_removes_offset(vig, P, S):
    """Q2 (threshold 1): small sensor / long focal length, 2-4.5 % corner vignetting, narrowband-level sky.
    Flat spread is under 4 %, so the branch skips the fit and leaves P*(1/F-1): 14-53 % of the sky background
    corner-to-centre. The fit itself is accurate here (QA sweep), so the light must come out flat (< 2 % of sky)."""
    L, F = _mono_frame(vig, P, S)
    cal = CalibrationSet(flat=F, fit_pedestal=True)
    out = cal.apply(L.copy(), 120.0, bayer=False)
    h, w = out.shape
    k = h // 10
    c = np.median(out[h // 2 - h // 8:h // 2 + h // 8, w // 2 - w // 8:w // 2 + w // 8])
    cor = np.median(np.concatenate([out[:k, :k].ravel(), out[:k, -k:].ravel(), out[-k:, :k].ravel(), out[-k:, -k:].ravel()]))
    assert abs(cor - c) / S < 0.02, (cal.last_offset, (cor - c) / S)


def test_q3_flat_darks_at_another_exposure_are_not_silently_used(tmp_path):
    """Q3 (threshold 2, 'no match' fallback): the phone's pickCalibration falls back to ANY flat darks when none
    match the flats' exposure, and set_calibration subtracts in-stack flat darks with no exposure/gain/offset check
    (the library path enforces 0.5 %/0.5 ms; this one does not). 2.0 s flat darks must not calibrate 0.06 s flats."""
    rig = _rig()
    s = _stack(tmp_path / "stacks")
    flats = [_write(tmp_path / f"c/Flat_{i}.fits", synth.make_flat(rig, index=i), rig, "Flat", 0.06) for i in range(3)]
    dfs = [_write(tmp_path / f"c/DarkFlat_{i}.fits", synth.make_dark(rig, 2.0, index=50 + i), rig, "Dark Flat", 2.0)
           for i in range(3)]
    info = s.set_calibration("justin", "asiair", flats=flats, dark_flats=dfs)
    used = info.get("darkflat") and not any("exposure" in n for n in info.get("notes", []))
    assert not used, info.get("notes")


def test_q4_dark_at_the_flats_exposure_calibrates_the_flats(tmp_path):
    """Q4 (threshold 3 interaction): 5 s lights, 5 s flats, 5 s darks, no bias. The phone keeps the 5 s Dark_ frames
    as darks (they match the lights), so no flat darks are sent. The engine then builds the master flat with its
    offset still in it, although the master dark is exactly a flat dark for these flats. Expect it to be used."""
    rig = _rig(bias=2048.0, bayer=None)  # mono 12-bit-scaled camera, high pedestal makes the error visible
    s = _stack(tmp_path / "stacks")
    flats = [_write(tmp_path / f"c/Flat_{i}.fits", synth.make_flat(rig, level=12000.0, index=i), rig, "Flat", 5.0) for i in range(3)]
    darks = [_write(tmp_path / f"c/Dark_{i}.fits", synth.make_dark(rig, 5.0, index=20 + i), rig, "Dark", 5.0) for i in range(5)]
    s.set_calibration("justin", "asiair", flats=flats, darks=darks, bayer=False)
    master = fits.getdata(s.root / "calib/justin/asiair/master_flat.fits")
    truth = rig.flat_map() / np.median(rig.flat_map())
    assert np.median(np.abs(master / np.median(master) - truth)) < 0.01
