"""QA re-review of rig-features b856fcc (Nov 24 2026): regressions in the new in-stack flat-dark filter."""
from __future__ import annotations

import numpy as np
from astropy.io import fits

from app.engine import synth
from app.engine.session import StackSession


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
    return p


def _set(tmp_path, flat_temp, df_temp, exp=3.0):
    rig = _rig()
    s = StackSession.create(tmp_path / "stacks" / "s1", name="s1")
    s.join("justin", "Justin")
    flats = [_write(tmp_path / f"c/Flat_{i}.fits", synth.make_flat(rig, index=i), rig, "Flat", exp, temp=flat_temp) for i in range(3)]
    dfs = [_write(tmp_path / f"c/DF_{i}.fits", synth.make_dark(rig, exp, index=50 + i), rig, "Dark Flat", exp, temp=df_temp) for i in range(3)]
    return s.set_calibration("justin", "asiair", flats=flats, dark_flats=dfs, bayer=False)


def test_r1_flat_darks_without_ccd_temp_are_still_used_for_3s_flats(tmp_path):
    """R1: a camera/app that writes no CCD-TEMP (DSLR on ASIAIR, other capture apps). Flats and flat darks both at
    3 s, both without a temperature: nothing says they differ, so they must be used. 581ad03 used them; b856fcc's
    in-stack filter drops them as 'sensor temperature unknown' and the master flat keeps its offset."""
    info = _set(tmp_path, None, None)
    assert not info.get("skipped"), info.get("notes")


def test_r2_phone_and_engine_agree_on_uncooled_3s_flat_darks(tmp_path):
    """R2: the phone (flatDarkMismatch) sends a 3 s flat dark 4 C colder than the flats (|dT| <= 5 C); the engine
    must not then throw it away (+-2 C). Either both accept or both refuse; here the phone accepts."""
    info = _set(tmp_path, 18.0, 14.0)
    assert not info.get("skipped"), info.get("notes")
