"""QA 44e5528 P3-6: bounded-memory recalibration.

Each banded / memory-mapped step is checked against the whole-frame code it replaced (copied here from 4e49d0f),
and the peak private memory of a recalibration is checked in a subprocess."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits
from scipy.ndimage import affine_transform, convolve, median_filter

from app.engine import heavy, preempt
from app.engine.align import Transform, warp
from app.engine.calibration import (CalibrationSet, _LazyFrame, _lazy, combine, cosmetic_correct, fix_pixels,
                                    hot_pixel_map, load_hot_pixels, load_master, save_master)
from app.engine.debayer import _K_G, _K_RB, cfa_masks, debayer
from app.engine.fitsio import load_fits
from app.engine.integrate import robust_stats, robust_stats_banded
from app.engine.session import StackSession
from engine_helpers import justin_rig, write_calibration, write_lights


# ------------------------------------------------------------ whole-frame references (4e49d0f)
def old_debayer(raw, pattern):
    image = np.asarray(raw, dtype=np.float32)
    masks = cfa_masks(image.shape, pattern)
    finite = np.isfinite(image)
    clean = np.where(finite, image, 0.0).astype(np.float32)
    planes = []
    for color in "RGB":
        mask = (masks[color] & finite).astype(np.float32)
        kernel = _K_G if color == "G" else _K_RB
        num = convolve(clean * mask, kernel, mode="mirror")
        den = convolve(mask, kernel, mode="mirror")
        plane = np.where(den > 0, num / np.maximum(den, 1e-12), np.nan)
        plane = np.where(mask > 0, clean, plane)
        planes.append(plane.astype(np.float32))
    return np.stack(planes, axis=-1)


def old_warp(image, transform, out_shape, order=3):
    m = np.vstack([transform.matrix, [0, 0, 1]])
    inv = np.linalg.inv(m)
    a, t = inv[:2, :2], inv[:2, 2]
    matrix_rc = np.array([[a[1, 1], a[1, 0]], [a[0, 1], a[0, 0]]])
    offset_rc = np.array([t[1], t[0]])
    planes = image[..., None] if image.ndim == 2 else image
    h, w = planes.shape[:2]
    valid = affine_transform(np.ones((h, w), np.float32), matrix_rc, offset=offset_rc, output_shape=out_shape,
                             order=1, cval=0.0) > 0.999
    out = []
    for c in range(planes.shape[2]):
        plane = np.nan_to_num(planes[..., c], nan=float(np.nanmedian(planes[..., c])))
        r = affine_transform(plane.astype(np.float32), matrix_rc, offset=offset_rc, output_shape=out_shape,
                             order=order, cval=0.0, prefilter=order > 1, mode="constant")
        out.append(np.where(valid, r, np.nan).astype(np.float32))
    res = np.stack(out, axis=-1)
    return res[..., 0] if image.ndim == 2 else res


def old_cosmetic(raw, cfa=True, sigma=6.0):
    from app.engine.calibration import _same_colour_median_at
    data = np.asarray(raw, dtype=np.float32)
    eq = data.copy()
    if cfa:
        for r in range(2):
            for c in range(2):
                m = float(np.median(eq[r::2, c::2]))
                if m > 0:
                    eq[r::2, c::2] /= m
    ring = np.ones((3, 3), bool)
    ring[1, 1] = False
    med8 = median_filter(eq, footprint=ring, mode="mirror")
    excess = eq - med8
    spread = max(1.4826 * float(np.median(np.abs(excess - np.median(excess)))), 1e-6)
    level = float(np.median(eq))
    lit = med8 - level
    bad = ((excess > sigma * spread) & (lit < 0.15 * excess)) | (excess < -sigma * 2 * spread)
    n = int(bad.sum())
    if n == 0:
        return data, 0
    out = data.copy()
    out[bad] = _same_colour_median_at(data, bad, 2 if cfa else 1)
    return out, n


def old_apply(cal, light, exptime, bayer=True):
    data = np.asarray(light, dtype=np.float32).copy()
    if cal.dark is not None:
        dark = np.asarray(cal.dark)
        if cal.bias is not None and cal.dark_exptime > 0 and exptime > 0 and abs(exptime - cal.dark_exptime) > 1e-3:
            dark = np.asarray(cal.bias) + (np.asarray(cal.dark) - np.asarray(cal.bias)) * (exptime / cal.dark_exptime)
        data -= dark
    elif cal.bias is not None:
        data -= cal.bias
    if cal.flat is not None:
        data /= np.maximum(cal.flat, 1e-3)
    if cal.hot_pixels is not None and cal.hot_pixels.any():
        data = fix_pixels(data, np.asarray(cal.hot_pixels), step=2 if bayer else 1)
    return data


def _cfa(h, w, seed=0, nan=True):
    rng = np.random.default_rng(seed)
    img = rng.normal(1000, 30, (h, w)).astype(np.float32)
    ys, xs = rng.integers(0, h, 300), rng.integers(0, w, 300)
    img[ys, xs] += 4000  # hot pixels
    img[h // 3, w // 3] = 60000  # one bright star-ish pixel cluster
    img[h // 3 + 1, w // 3] = 30000
    if nan:
        img[5, 7] = np.nan
        img[h - 3, w - 2] = np.nan
    return img


# ------------------------------------------------------------ steps equal the whole-frame versions
@pytest.mark.parametrize("h,w,rows", [(301, 250, 64), (64, 90, 8), (517, 333, 256), (40, 50, 1000)])
def test_banded_debayer_is_identical(h, w, rows):
    raw = _cfa(h, w)
    for pat in ("RGGB", "BGGR", "GRBG"):
        want = old_debayer(raw, pat)
        got = debayer(raw, pat, band_rows=rows)
        np.testing.assert_array_equal(got, want)


def test_debayer_into_a_memory_map(tmp_path):
    raw = _cfa(300, 200)
    mm = np.lib.format.open_memmap(tmp_path / "rgb.npy", mode="w+", dtype=np.float32, shape=(300, 200, 3))
    debayer(raw, "RGGB", out=mm, band_rows=32)
    mm.flush()
    np.testing.assert_array_equal(np.load(tmp_path / "rgb.npy"), old_debayer(raw, "RGGB"))


@pytest.mark.parametrize("deg,scale,flip,shift", [(0.0, 1.0, False, (7.3, -4.6)), (1.7, 1.0, False, (12.2, 3.1)),
                                                   (90.0, 1.0, False, (259.0, 3.0)), (37.0, 1.5, True, (40.0, -20.0))])
def test_banded_warp_matches_whole_frame(deg, scale, flip, shift):
    rng = np.random.default_rng(3)
    img = rng.normal(100, 10, (260, 300, 3)).astype(np.float32)
    img[50:53, 60:63] += 5000  # a star: sharp structure for the spline
    img[10, 10, 1] = np.nan
    th = np.radians(deg)
    m = scale * np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    if flip:
        m = m @ np.diag([1.0, -1.0])
    tr = Transform(np.column_stack([m, shift]), 50, 0.1)
    want = old_warp(img, tr, (250, 310))
    for rows in (16, 64, 1000):
        got = warp(img, tr, (250, 310), band_rows=rows)
        assert np.array_equal(np.isnan(got), np.isnan(want)), rows  # same coverage
        ok = np.isfinite(want)
        assert ok.sum() > 20000
        err = np.abs(got[ok] - want[ok])
        # float32 spline coefficients instead of float64: rounding only, far below the noise (10) and the star (5000)
        assert err.max() < 5e-3 * 5000 / 1000 and np.median(err) < 1e-4, (rows, err.max(), np.median(err))


def test_warp_mono_and_out_param(tmp_path):
    img = np.random.default_rng(1).normal(10, 1, (120, 140)).astype(np.float32)
    tr = Transform(np.array([[1.0, 0.01, 3.2], [-0.01, 1.0, -2.1]]), 20, 0.1)
    want = old_warp(img, tr, (120, 140))
    out = np.lib.format.open_memmap(tmp_path / "a.npy", mode="w+", dtype=np.float32, shape=(120, 140))
    got = warp(img, tr, (120, 140), out=out, band_rows=16)
    assert got is out
    np.testing.assert_allclose(np.nan_to_num(got, nan=-1), np.nan_to_num(want, nan=-1), atol=1e-4)


@pytest.mark.parametrize("cfa", [True, False])
def test_lean_cosmetic_is_identical(cfa):
    raw = _cfa(400, 360, seed=5, nan=False)
    want, n_want = old_cosmetic(raw, cfa=cfa)
    got, n = cosmetic_correct(raw.copy(), cfa=cfa)
    assert n == n_want and n > 0
    np.testing.assert_array_equal(got, want)
    buf = raw.copy()
    got2, _ = cosmetic_correct(buf, cfa=cfa, inplace=True)
    assert got2 is buf
    np.testing.assert_array_equal(got2, want)
    src = raw.copy()
    cosmetic_correct(src, cfa=cfa)  # not inplace: the input is left alone
    np.testing.assert_array_equal(src, raw)


@pytest.mark.parametrize("light_exp", [60.0, 120.0])
def test_banded_apply_on_memory_mapped_masters_is_identical(tmp_path, light_exp):
    rng = np.random.default_rng(9)
    h, w = 410, 300
    bias = rng.normal(500, 3, (h, w)).astype(np.float32)
    dark = bias + rng.normal(20, 2, (h, w)).astype(np.float32)
    dark[rng.integers(0, h, 40), rng.integers(0, w, 40)] += 3000
    flat = rng.uniform(0.6, 1.2, (h, w)).astype(np.float32)
    for name, arr in (("bias", bias), ("dark", dark), ("flat", flat)):
        save_master(tmp_path / f"master_{name}.fits", arr, name.title(), 60.0)
    cal = CalibrationSet(bias=load_master(tmp_path / "master_bias.fits"), dark=load_master(tmp_path / "master_dark.fits"),
                         dark_exptime=60.0, flat=load_master(tmp_path / "master_flat.fits"))
    assert isinstance(cal.dark, np.memmap) and cal.dark.dtype == np.float32
    cal.hot_pixels = load_hot_pixels(tmp_path / "master_dark.fits", tmp_path / "master_bias.fits", cal.dark, cal.bias)
    np.testing.assert_array_equal(cal.hot_pixels, hot_pixel_map(dark, bias))
    light = rng.normal(1500, 40, (h, w)).astype(np.float32)
    want = old_apply(cal, light, light_exp)
    import app.engine.calibration as calmod
    old_band = calmod.BAND_PIXELS
    try:
        calmod.BAND_PIXELS = 7 * w  # many bands
        got = cal.apply(light.copy(), light_exp, inplace=True)
    finally:
        calmod.BAND_PIXELS = old_band
    np.testing.assert_array_equal(got, want)
    assert cal.apply(light, light_exp) is not light  # default leaves the light alone


def test_master_sidecar_follows_a_rebuilt_master(tmp_path):
    p = tmp_path / "master_dark.fits"
    save_master(p, np.full((20, 30), 5, np.float32), "Dark")
    a = load_master(p)
    assert float(a[0, 0]) == 5 and isinstance(a, np.memmap)
    time.sleep(0.01)
    save_master(p, np.full((20, 30), 7, np.float32), "Dark")  # rebuilt: new mtime/inode -> new sidecar
    assert float(load_master(p)[0, 0]) == 7
    assert len(list(tmp_path.glob(".master_dark.*.npy"))) == 1  # the old sidecar was removed


def test_robust_stats_banded_is_identical():
    rng = np.random.default_rng(2)
    img = rng.normal(100, 5, (1500, 1500, 3)).astype(np.float32)  # 2.25 M per channel: the subsampling path
    img[:40] = np.nan
    img[700, :, 2] = np.nan
    for rows in (7, 256, 5000):
        a = robust_stats(img)
        b = robust_stats_banded(img, rows=rows)
        np.testing.assert_array_equal(a[0], b[0])
        np.testing.assert_array_equal(a[1], b[1])
    small = img[:200, :300]
    np.testing.assert_array_equal(robust_stats(small)[0], robust_stats_banded(small, rows=13)[0])


def test_lazy_calibration_frames_read_like_load_fits(tmp_path):
    rng = np.random.default_rng(4)
    u16 = rng.integers(0, 65535, (97, 61), dtype=np.uint16)
    p16 = tmp_path / "u16.fits"
    fits.writeto(p16, u16, fits.Header({"EXPTIME": 30.0}))
    f32 = rng.normal(0, 1, (50, 40)).astype(np.float32)
    p32 = tmp_path / "f32.fits"
    fits.writeto(p32, f32)
    for p in (p16, p32):
        frame, _ = _lazy(p)
        assert isinstance(frame, _LazyFrame)
        want = load_fits(p)[0]
        np.testing.assert_array_equal(frame[0:frame.shape[0]], want)
        np.testing.assert_array_equal(frame[10:23], want[10:23])
    assert _lazy(p16)[1] == 30.0
    frames = [_lazy(p16)[0]] * 3
    np.testing.assert_array_equal(combine(frames), combine([load_fits(p16)[0]] * 3))


# ------------------------------------------------------------ end to end: the recalibrated cache is the same
def _old_recal_cache(s: StackSession, sid: str, cal) -> np.ndarray:
    """What 4e49d0f's recalibrate() wrote to cache/<sid>.npy for a non-reference light."""
    from app.engine.integrate import compute_normalization, IntegrationParams
    from app.engine.stars import detect_stars, luminance
    rec = s.m["subs"][sid]
    data, _, info = load_fits(s._raw_path(sid))
    data = old_apply(cal, data, info.exptime)
    data, _ = old_cosmetic(data, cfa=True)
    rgb = old_debayer(data, info.bayerpat)
    stars = detect_stars(luminance(rgb))
    ref = s.m["reference"]
    aligned = old_warp(rgb, Transform.from_dict(rec["transform"]), tuple(ref["shape"]))
    star_ratio = s._star_ratio(aligned, ref)
    norm = compute_normalization(aligned, ref["loc"], ref["scale"], star_ratio=star_ratio, noise_px=stars.noise)
    params = IntegrationParams.from_dict(s.m["integration"])
    return (norm.apply(aligned) if params.normalize else aligned).astype(np.float32), norm


def test_recalibrated_cache_matches_whole_frame_pipeline(tmp_path):
    rig = justin_rig(vignetting=0.3, width=640, height=480)
    calf = write_calibration(tmp_path / "cal", rig, 60.0, n=3)
    lights = write_lights(tmp_path / "l", rig, 3)
    s = StackSession.create(tmp_path / "s", live={"write_outputs": False})
    s.join("justin", "Justin", host=True)
    for p in lights:
        s.add_sub("justin", p, integrate_now=False)
    s.set_calibration("justin", bias=calf["bias"], darks=calf["darks"], flats=calf["flats"])
    ref_sid = s.m["reference"]["sub"]
    others = [k for k in s.accepted_ids() if k != ref_sid]
    # reference light first, as recalibrate() does, so the expected values use the rebased reference
    res = s.recalibrate("justin", integrate_now=False)
    assert sorted(res["recalibrated"]) == sorted(s.accepted_ids())
    s = StackSession(s.root)
    cal = s._load_calibration("justin", "default")
    for sid in others:
        want, norm = _old_recal_cache(s, sid, cal)
        got = np.load(s.root / "cache" / f"{sid}.npy")
        assert got.dtype == np.float32 and got.shape == want.shape
        assert np.array_equal(np.isnan(got), np.isnan(want))
        ok = np.isfinite(want)
        scale = float(np.nanmedian(np.abs(want)))
        err = np.abs(got[ok] - want[ok]) / scale
        assert err.max() < 1e-4 and np.median(err) < 1e-6, (err.max(), np.median(err))
        np.testing.assert_allclose(s.m["subs"][sid]["normalization"]["k"], norm.k, rtol=1e-5)
    assert not list((s.root / "tmp").glob("*")), "temporary memory maps are removed"
    assert not list((s.root / "cache").glob(".*tmp*")), "no half-written cache files"


def test_preempted_recalibration_leaves_cache_and_tmp_clean(tmp_path):
    rig = justin_rig(width=320, height=240)
    calf = write_calibration(tmp_path / "cal", rig, 60.0, n=3)
    lights = write_lights(tmp_path / "l", rig, 2)
    s = StackSession.create(tmp_path / "s", live={"write_outputs": False})
    s.join("justin", "Justin", host=True)
    for p in lights:
        s.add_sub("justin", p, integrate_now=False)
    before = {p.name: p.read_bytes() for p in (s.root / "cache").glob("*.npy")}
    s.set_calibration("justin", bias=calf["bias"], darks=calf["darks"], flats=calf["flats"])
    calls = {"n": 0}

    def later():  # a light shows up a few steps into the first light
        calls["n"] += 1
        return calls["n"] > 6

    with pytest.raises(preempt.Preempted):
        with preempt.preemptible(later):
            s.recalibrate("justin", integrate_now=False)
    after = {p.name: p.read_bytes() for p in (s.root / "cache").glob("*.npy")}
    assert after == before  # nothing half-done reached the cache
    assert not list((s.root / "tmp").glob("*"))
    assert not list((s.root / "cache").glob(".*"))


# ------------------------------------------------------------ peak memory stays bounded
PROBE = textwrap.dedent('''
    import json, sys, threading, time
    sys.path.insert(0, sys.argv[2])
    import numpy as np
    from pathlib import Path
    def anon():
        for line in open("/proc/self/status"):
            if line.startswith("RssAnon:"):
                return int(line.split()[1]) * 1024
    from app.engine.session import StackSession
    s = StackSession(Path(sys.argv[1]))
    import gc; gc.collect()
    peak = [anon()]; stop = threading.Event()
    def run():
        while not stop.is_set():
            peak[0] = max(peak[0], anon()); stop.wait(0.003)
    base = anon(); t = threading.Thread(target=run, daemon=True); t.start()
    t0 = time.time(); res = s.recalibrate("justin", integrate_now=False); dt = time.time() - t0
    stop.set(); t.join()
    print(json.dumps({"base": base, "peak": peak[0], "n": len(res["recalibrated"]), "s": dt}))
''')


def test_recalibration_peak_memory_is_bounded(tmp_path):
    """A 4 MP CFA light: private memory over the process baseline stays within ~7 mosaic-sized frames (one full
    colour frame is 3). 4e49d0f needed ~27 mosaics (2.8 GB at 26 MP)."""
    if not Path("/proc/self/status").exists():
        pytest.skip("needs /proc")
    rig = justin_rig(width=2400, height=1700)
    calf = write_calibration(tmp_path / "cal", rig, 60.0, n=2)
    lights = write_lights(tmp_path / "l", rig, 2)
    s = StackSession.create(tmp_path / "s", live={"write_outputs": False})
    s.join("justin", "Justin", host=True)
    for p in lights:
        s.add_sub("justin", p, integrate_now=False)
    s.set_calibration("justin", bias=calf["bias"], darks=calf["darks"], flats=calf["flats"])
    s._load_calibration("justin", "default")  # sidecars written once, as the first light after a rebuild does
    backend = str(Path(__file__).resolve().parents[1])
    out = subprocess.run([sys.executable, "-c", PROBE, str(s.root), backend], capture_output=True, text=True,
                         # host-RAM bound of the CPU path; under the CuPy shim the "device" arrays are host RAM
                         # too, and STACK_BACKEND=cuda without the shim on the path would (correctly) refuse to start
                         timeout=600, env={**os.environ, "MALLOC_ARENA_MAX": "2", "STACK_BACKEND": "cpu"})
    assert out.returncode == 0, out.stderr[-2000:]
    r = json.loads(out.stdout.strip().splitlines()[-1])
    mosaic = 2400 * 1700 * 4
    over = (r["peak"] - r["base"]) / mosaic
    assert r["n"] == 2
    print(f"recalibration peak: {over:.2f} mosaics over baseline, {(r['peak'] - r['base']) / 2**20:.0f} MB, {r['s']:.1f} s")
    assert over < 7.0, f"peak {over:.1f} mosaics over baseline ({(r['peak'] - r['base']) / 2**20:.0f} MB)"


# ------------------------------------------------------------ one heavy job at a time, deferred when memory is short
def test_heavy_slot_runs_one_job_at_a_time():
    active, most = [0], [0]
    lock = threading.Lock()

    def job():
        with heavy.slot("test"):
            with lock:
                active[0] += 1
                most[0] = max(most[0], active[0])
            time.sleep(0.05)
            with lock:
                active[0] -= 1

    ts = [threading.Thread(target=job) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert most[0] == 1


def test_a_waiting_light_preempts_a_job_waiting_for_the_slot():
    held = threading.Event()
    release = threading.Event()

    def holder():
        with heavy.slot("holder"):
            held.set()
            release.wait(5)

    t = threading.Thread(target=holder)
    t.start()
    held.wait(5)
    t0 = time.monotonic()
    with pytest.raises(preempt.Preempted):
        with preempt.preemptible(lambda: time.monotonic() - t0 > 0.3):
            with heavy.slot("waiter"):
                pass
    release.set()
    t.join()
    assert heavy.busy() == {}


def test_heavy_steps_defer_while_memory_is_short(monkeypatch):
    avail = [500.0]
    monkeypatch.setattr(heavy, "available_mb", lambda: avail[0])
    monkeypatch.setattr(heavy, "MIN_AVAIL_MB", 1536.0)
    monkeypatch.setattr(heavy, "DEFER_MAX_S", 30.0)
    threading.Timer(1.2, lambda: avail.__setitem__(0, 4000.0)).start()
    waited = heavy.wait_memory("test")
    assert 1.0 <= waited < 5.0
    # bounded: runs anyway after DEFER_MAX_S
    avail[0] = 100.0
    monkeypatch.setattr(heavy, "DEFER_MAX_S", 0.5)
    assert heavy.wait_memory("test") < 3.0
    # a light preempts the deferral
    monkeypatch.setattr(heavy, "DEFER_MAX_S", 30.0)
    with pytest.raises(preempt.Preempted):
        with preempt.preemptible(lambda: True):
            heavy.wait_memory("test")


def test_available_mb_reads_meminfo():
    v = heavy.available_mb()
    assert v > 0


# ------------------------------------------------------------ QA mem-fixes P3-2/P3-3: fewer writes, no tmp files
def test_recalibration_writes_each_frame_once_and_leaves_no_tmp_files(tmp_path, monkeypatch):
    """Each light writes one named frame-sized file, its new cache file (mem-fixes wrote 3 per light: tmp rgb,
    tmp aligned, cache); the colour and registered scratch frames are unlinked files that are usually dropped before
    writeback. The reference light's cache still matches the whole-frame pipeline."""
    import app.engine.session as sess
    from app.engine.integrate import Normalization

    rig = justin_rig(vignetting=0.3, width=640, height=480)
    calf = write_calibration(tmp_path / "cal", rig, 60.0, n=3)
    lights = write_lights(tmp_path / "l", rig, 3)
    s = StackSession.create(tmp_path / "s", live={"write_outputs": False})
    s.join("justin", "Justin", host=True)
    for p in lights:
        s.add_sub("justin", p, integrate_now=False)
    s.set_calibration("justin", bias=calf["bias"], darks=calf["darks"], flats=calf["flats"])
    counts = {"named": 0, "anon": 0, "copy": 0, "tmp_seen": []}
    real_named, real_anon, real_copy = sess._tmp_memmap, sess._anon_memmap, sess._write_cache_banded

    def named(path, shape, tmp_files):
        counts["named"] += 1
        assert path.parent.name == "cache"  # only cache temp files are named
        return real_named(path, shape, tmp_files)

    def anon(dirpath, shape):
        counts["anon"] += 1
        a = real_anon(dirpath, shape)
        counts["tmp_seen"].append(sorted(p.name for p in dirpath.iterdir()))
        return a

    def copy(*a, **k):
        counts["copy"] += 1
        return real_copy(*a, **k)

    monkeypatch.setattr(sess, "_tmp_memmap", named)
    monkeypatch.setattr(sess, "_anon_memmap", anon)
    monkeypatch.setattr(sess, "_write_cache_banded", copy)
    res = s.recalibrate("justin", integrate_now=False)
    assert len(res["recalibrated"]) == 3
    assert counts["named"] == 3 and counts["copy"] == 3  # one frame-sized named file per light: its cache
    assert counts["anon"] == 5  # 3 colour + 2 registered scratch frames
    assert all(x == [] for x in counts["tmp_seen"])  # unlinked: nothing visible in tmp/ while in use
    assert not list((s.root / "tmp").glob("*")) and not list((s.root / "cache").glob(".*"))
    # the reference light (debayered straight into its cache file) matches the whole-frame pipeline
    s = StackSession(s.root)
    ref_sid = s.m["reference"]["sub"]
    cal = s._load_calibration("justin", "default")
    data, _, info = load_fits(s._raw_path(ref_sid))
    data = old_apply(cal, data, info.exptime)
    data, _ = old_cosmetic(data, cfa=True)
    want = Normalization.from_dict(s.m["subs"][ref_sid]["normalization"]).apply(old_debayer(data, info.bayerpat))
    got = np.load(s.root / "cache" / f"{ref_sid}.npy")
    ok = np.isfinite(want)
    err = np.abs(got[ok] - want[ok]) / float(np.nanmedian(np.abs(want)))
    assert err.max() < 1e-4, err.max()


def test_anon_memmap_is_unlinked_and_freed(tmp_path):
    from app.engine.session import _anon_memmap
    a = _anon_memmap(tmp_path / "t", (64, 32, 3))
    a[:] = 1.5
    assert float(a.sum()) == 64 * 32 * 3 * 1.5
    assert not list((tmp_path / "t").iterdir())
    fds = [os.readlink(f"/proc/self/fd/{f}") for f in os.listdir("/proc/self/fd") if os.path.exists(f"/proc/self/fd/{f}")]
    del a
    assert not any(str(tmp_path / "t") in d and "(deleted)" not in d for d in fds)


def test_recalibration_scratch_frames_never_appear_in_tmp(tmp_path, monkeypatch):
    """QA mem-fixes P3-2: the colour and registered scratch frames are unlinked files: tmp/ stays empty even while
    a light is being processed, and their pages go with them."""
    import app.engine.session as sess

    rig = justin_rig(width=320, height=240)
    calf = write_calibration(tmp_path / "cal", rig, 60.0, n=3)
    lights = write_lights(tmp_path / "l", rig, 3)
    s = StackSession.create(tmp_path / "s", live={"write_outputs": False})
    s.join("justin", "Justin", host=True)
    for p in lights:
        s.add_sub("justin", p, integrate_now=False)
    s.set_calibration("justin", bias=calf["bias"], darks=calf["darks"], flats=calf["flats"])
    seen, real = [], sess._anon_memmap

    def anon(dirpath, shape):
        a = real(dirpath, shape)
        seen.append(sorted(p.name for p in dirpath.iterdir()))
        return a

    monkeypatch.setattr(sess, "_anon_memmap", anon)
    assert len(s.recalibrate("justin", integrate_now=False)["recalibrated"]) == 3
    assert len(seen) == 5 and all(x == [] for x in seen)  # 3 colour + 2 registered scratch frames, none visible
    assert not list((s.root / "tmp").glob("*")) and not list((s.root / "cache").glob(".*"))
