"""Phase 2: synthetic pedestal and a persistence hot/cold map, applied through CalibrationSet.

The pedestal is a low percentile of star-masked pixels. The FITS OFFSET header is a driver
setting, not ADU, and is not used. Hot and cold pixels are the ones that stay put in sensor
coordinates across dithered frames; stars move, so they are not in the map. Without a dither,
only the existing single-frame cosmetic correction runs.

These tests fail before the phase (pedestal_adu / persistence_mask / build_autocal missing)
and pass after. Synthetic frames are created in tmp_path and removed with it.
"""

from __future__ import annotations

import numpy as np
import pytest
from astropy.io import fits

from app.engine.autocal import (
    PEDESTAL_PERCENTILE,
    pedestal_adu,
    persistence_mask,
    strip_working_set,
)
from app.engine.calibration import cosmetic_correct
from app.engine.session import StackSession


def _sky(h, w, pedestal, seed, stars, hot, cold):
    rng = np.random.default_rng(seed)
    img = np.full((h, w), float(pedestal), np.float32)
    img += rng.normal(0, 3.0, img.shape).astype(np.float32)
    for (y, x) in stars:
        img[y:y + 3, x:x + 3] += 8000
    for (y, x) in hot:
        img[y, x] += 500
    for (y, x) in cold:
        img[y, x] = 15
    return img


def test_pedestal_follows_the_sky_floor_not_the_fits_offset_header():
    """OFFSET = 50 in the header; the pixels sit on an 800 ADU pedestal. The estimate is ~800."""
    assert PEDESTAL_PERCENTILE < 50  # a low percentile, not the median of a star-filled frame
    frames = []
    for i in range(6):
        frames.append(_sky(48, 64, 800, seed=10 + i, stars=[(8, 6 + i * 6)], hot=[(4, 4)], cold=[]))
    got = pedestal_adu(frames, cfa=False)
    assert 760 < got < 830, got
    assert abs(got - 50) > 100


def test_persistence_map_keeps_fixed_defects_and_drops_stars_that_move():
    hot = [(6, 7), (20, 40), (30, 10)]
    cold = [(36, 50)]
    frames = []
    for i in range(8):
        frames.append(_sky(48, 64, 500, seed=30 + i, stars=[(12, 4 + i * 6)], hot=hot, cold=cold))
    mask = persistence_mask(frames, cfa=False)
    for y, x in hot + cold:
        assert mask[y, x], (y, x)
    for i in range(8):
        y, x = 13, 5 + i * 6  # a pixel inside the moving star block
        assert not mask[y, x]


def test_persistence_reads_row_strips_and_stays_under_two_gigabytes():
    """An 89 x 26 MP cube is never assembled. The working set of one strip stays under 2 GB."""

    class StripOnly:
        def __init__(self, arr):
            self.arr = arr
            self.shape = arr.shape
            self.ndim = 2
            self.big = 0

        def __getitem__(self, sl):
            out = self.arr[sl]
            if getattr(out, "size", 0) > self.arr.size // 2:
                self.big += 1
            return out

    from app.engine.calibration import COMBINE_STRIP_PIXELS
    width = 240
    rows = max(1, COMBINE_STRIP_PIXELS // width)
    height = rows * 3  # three strips, so one strip is a third of the frame, never a full-frame read
    frames = []
    for i in range(6):
        img = np.full((height, width), 400.0, np.float32)
        img[9, 9] += 800
        frames.append(StripOnly(img))
    mask = persistence_mask(frames, cfa=False)
    assert mask[9, 9]
    assert all(f.big == 0 for f in frames)
    # ASI2600MC is 4176 x 6248. 89 lights, one combine-strip, must stay under the 2 GB GPU/CPU budget.
    assert strip_working_set(n_frames=89, shape=(4176, 6248)) < 2 * 1024**3


def _session(tmp_path) -> StackSession:
    s = StackSession.create(tmp_path / "sess", session_id="dd11ee22ff33", party_id=1)
    s.join("1", "Justin", host=True)
    return s


def _plant_offsets(s, offsets, rig="asiair"):
    subs = {}
    for i, (dx, dy) in enumerate(offsets):
        subs[f"s{i:02d}"] = {
            "id": f"s{i:02d}", "member": "1", "rig": rig, "status": "accepted",
            "received_at": f"2026-12-06T03:{i:02d}:00", "weight": 1.0, "calibrated": [],
            "transform": {"matrix": [[1, 0, dx], [0, 1, dy]], "inliers": 12, "rms_px": 0.2},
            "header": {"exptime": 30},
        }
    with s._locked():
        s.m["subs"].update(subs)


DITHERED = [(0, 0), (10, 1), (1, 11), (12, 9), (-8, 4), (5, -7)]
STILL = [(0, 0), (0.2, 0), (0, 0.2), (0.1, -0.1), (-0.2, 0.1), (0.1, 0.1)]


def test_dithered_build_writes_synth_files_and_apply_clears_the_hot_pixel(tmp_path):
    hot = [(6, 8)]
    cold = [(20, 30)]
    frames = [_sky(40, 48, 800, seed=100 + i, stars=[(10, 4 + i * 5)], hot=hot, cold=cold) for i in range(6)]
    s = _session(tmp_path)
    _plant_offsets(s, DITHERED)
    report = s.build_autocal("1", "asiair", frames=frames, cfa=False)
    assert report["synthetic"]["bias"] is True
    assert report["synthetic"]["hot_pixels"] >= 2
    folder = s.root / "calib" / "1" / "asiair"
    assert (folder / "master_synth_bias.fits").is_file()
    assert (folder / "master_synth_hot.fits").is_file()
    assert not (folder / "master_bias.fits").exists()
    assert "OFFSET" not in " ".join(report["notes"]).upper() or "not" in " ".join(report["notes"]).lower()
    assert any("not" in n.lower() and "offset" in n.lower() for n in report["notes"])
    cal = s._load_calibration("1", "asiair")
    assert abs(float(np.median(cal.bias)) - 800) < 40
    assert cal.hot_pixels[6, 8] and cal.hot_pixels[20, 30]
    out = cal.apply(frames[0], bayer=False, inplace=False)
    assert out[6, 8] < 100  # pedestal removed and the hot pixel replaced by sky
    # not recorded as a real master
    assert not ((s.m.get("calibration") or {}).get("1") or {}).get("asiair", {}).get("bias")


def test_a_real_bias_wins_over_the_synthetic_pedestal(tmp_path):
    frames = [_sky(32, 32, 800, seed=7, stars=[(8, 8)], hot=[(2, 2)], cold=[]) for _ in range(6)]
    s = _session(tmp_path)
    _plant_offsets(s, DITHERED)
    s.build_autocal("1", "asiair", frames=frames, cfa=False)
    folder = s.root / "calib" / "1" / "asiair"
    fits.writeto(folder / "master_bias.fits", np.full((32, 32), 11.0, np.float32), overwrite=True)
    with s._locked():
        s.m.setdefault("calibration", {}).setdefault("1", {})["asiair"] = {
            "bias": True, "dark": False, "flat": False, "generation": 2, "notes": ["real bias"]}
    cal = s._load_calibration("1", "asiair")
    assert float(np.median(cal.bias)) == pytest.approx(11.0, abs=0.1)
    assert s.autocal_rig("1", "asiair")["active"] is False


def test_without_dither_only_single_frame_cosmetic_correction_runs(tmp_path):
    hot = [(5, 5)]
    frames = [_sky(36, 36, 600, seed=3, stars=[(14, 14)], hot=hot, cold=[]) for _ in range(6)]
    s = _session(tmp_path)
    _plant_offsets(s, STILL)
    report = s.build_autocal("1", "asiair", frames=frames, cfa=False)
    folder = s.root / "calib" / "1" / "asiair"
    assert report["dither"]["status"] == "not_dithering"
    assert report["synthetic"]["warning"] == "not_dithering"
    assert report["synthetic"]["flat_mode"] == "vignetting_only"
    assert report["synthetic"]["hot_pixels"] == 0
    assert not (folder / "master_synth_hot.fits").exists()
    assert (folder / "master_synth_flat.fits").is_file()
    fixed, n = cosmetic_correct(frames[0], cfa=False)
    assert n >= 1
    assert fixed[5, 5] < frames[0][5, 5] - 100
    # the star core is not wiped the way a hot pixel is
    assert fixed[15, 15] > 1000


def test_recalibrate_records_synthetic_kinds_separately_from_real_masters(tmp_path):
    """A light accepted before the synth masters existed is redone, and 'calibrated' stays empty of fake bias."""
    from app.engine import synth

    rig = synth.Rig(width=160, height=120, seed=4, hot_fraction=0.0, vignetting=0.05, bias=700,
                    read_noise=2.0, dark_rate=0.0)
    sky = synth.make_sky(seed=4, n_stars=200, extent_arcsec=500)  # step 2: few-star subs are no longer let in by the phase fallback
    s = _session(tmp_path)
    accepted = []
    for i, (dx, dy) in enumerate(DITHERED):
        data = synth.make_light(sky, rig, exptime=8.0, dither=(float(dx), float(dy)), index=i, noise=True)
        data[8, 9] = 50000  # fixed in sensor coordinates: a hot pixel, not a star
        path = tmp_path / f"L_{i}.fits"
        synth.write_asiair_fits(path, data, rig, exptime=8.0, sky=sky, index=i)
        rec = s.add_sub("1", path, rig="asiair", integrate_now=False)
        assert rec["status"] == "accepted", rec.get("reason")
        accepted.append(rec["id"])
    with s._locked():
        for sid, rec in s.m["subs"].items():
            i = int(rec["filename"].split("_")[-1].split(".")[0])
            dx, dy = DITHERED[i]
            rec["transform"]["matrix"] = [[1, 0, float(dx)], [0, 1, float(dy)]]
    built = s.build_autocal("1", "asiair")
    assert built["dither"]["status"] == "dithering", built
    assert built["synthetic"]["bias"] is True
    assert built["synthetic"]["hot_pixels"] >= 1
    out = s.recalibrate("1", "asiair", integrate_now=False)
    assert out["recalibrated"]
    assert "bias" in out["synthetic_with"] and "hot" in out["synthetic_with"]
    assert "bias" not in out["calibrated_with"]
    sample = s.m["subs"][out["recalibrated"][0]]
    assert sample.get("calibrated") == []
    assert "bias" in sample.get("synthetic_cal", []) and "hot" in sample.get("synthetic_cal", [])
    cal = s._load_calibration("1", "asiair")
    raw = synth.make_light(sky, rig, exptime=8.0, dither=(0.0, 0.0), index=0, noise=False)
    raw[8, 9] = 50000
    fixed = cal.apply(raw, 8.0, bayer=True)
    assert fixed[8, 9] < 5000
