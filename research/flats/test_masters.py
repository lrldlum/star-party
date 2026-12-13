"""Dark-flat calibration of real flats.

Synthetic frames are generated in memory (or under pytest's tmp_path) and removed
before the test returns. No coordinates, credentials, or camera files are written
into the repository.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits

from research.flats import (
    DONUT_ABS_FLOOR,
    LEGACY_DONUT_ABS_FLOOR,
    LEGACY_DONUT_SIGMA,
    NO_MATCHING_DARK_FLAT,
    CalibrationError,
    UnitMismatch,
    apply_flat,
    build_master_dark_flat,
    build_master_flat,
    builder_bytes,
    compare_flats,
    match_dark_flat,
    naive_float64_stack_bytes,
    select_matching_dark_flats,
)
from research.flats.masters import COMBINE_STRIP_PIXELS

H, W = 72, 96
LAMP = 8000.0
FLAT_DARK = 4000.0
SKY = 2000.0
LIGHT_DARK = 700.0
DONUT_DEPTH = 0.30
DONUT_RADIUS = 8.0


def _meta(h, w, exptime=2.0, gain=100.0, offset=50.0, temp=-10.0):
    return {
        "camera": "ZWO ASI2600MC PRO",
        "gain": None if gain is None else float(gain),
        "offset": None if offset is None else float(offset),
        "xbin": 1,
        "shape": [int(w), int(h)],
        "bayer": "RGGB",
        "exptime": None if exptime is None else float(exptime),
        "temp": None if temp is None else float(temp),
        "filter": None,
        "date_obs": None,
    }


def _scene(depth=DONUT_DEPTH):
    yy, xx = np.mgrid[:H, :W].astype(np.float32)
    cy, cx = (H - 1) / 2.0, (W - 1) / 2.0
    r2 = ((yy - cy) ** 2 + (xx - cx) ** 2) / (cy ** 2 + cx ** 2)
    vig = 1.0 - 0.25 * r2
    dust_y, dust_x = H * 0.62, W * 0.31
    dist = np.hypot(xx - dust_x, yy - dust_y)
    donut = 1.0 - depth * np.exp(-0.5 * ((dist - DONUT_RADIUS) / 1.6) ** 2)
    response = (vig * donut).astype(np.float32)
    color = np.array([[0.80, 1.00], [1.00, 0.70]], np.float32)
    color = color[(np.arange(H) % 2)[:, None], (np.arange(W) % 2)[None, :]]
    glow = (500.0 * np.exp(-np.hypot(xx - (W - 1), yy) / (0.40 * W))).astype(np.float32)
    raw_flat = (LAMP * color * response + FLAT_DARK + glow).astype(np.float32)
    dark_flat = (FLAT_DARK + glow).astype(np.float32)
    light = (SKY * color * response + LIGHT_DARK).astype(np.float32)
    light_dark = np.full((H, W), LIGHT_DARK, np.float32)
    return response, (float(dust_y), float(dust_x)), raw_flat, dark_flat, light, light_dark


def _tagged(image, meta):
    return [(image.copy(), meta) for _ in range(5)]


def _ring_beside(image, center, radius, cell=(0, 1)):
    y, x = center
    yy, xx = np.ogrid[:image.shape[0], :image.shape[1]]
    dist = np.hypot(xx - x, yy - y)
    sel = np.zeros(image.shape, dtype=bool)
    sel[cell[0]::2, cell[1]::2] = True
    ring = sel & (np.abs(dist - radius) <= 1.25)
    beside = sel & (np.abs(dist - (radius + 6.0)) <= 1.25)
    assert int(ring.sum()) >= 4 and int(beside.sum()) >= 4
    return float(np.median(image[ring]) / np.median(image[beside]))


def _cell_corner_center(image, cell=(0, 1)):
    plane = image[cell[0]::2, cell[1]::2]
    h, w = plane.shape
    k = max(1, min(h, w) // 8)
    cy, cx = h // 2, w // 2
    center = float(np.median(plane[max(0, cy - 2):cy + 3, max(0, cx - 2):cx + 3]))
    corners = np.concatenate([
        plane[:k, :k].ravel(), plane[:k, -k:].ravel(),
        plane[-k:, :k].ravel(), plane[-k:, -k:].ravel(),
    ])
    return float(np.median(corners) / center)


def test_dark_flat_subtraction_removes_the_donut_and_skipping_it_leaves_it():
    response, center, raw_flat, dark_flat, light, light_dark = _scene()
    meta = _meta(H, W)
    dark = build_master_dark_flat(_tagged(dark_flat, meta), flat_meta=meta)
    assert dark.warning is None and dark.n_combined == 5 and dark.units == "adu"
    master = build_master_flat(_tagged(raw_flat, meta), dark, bayer=True)
    assert master.darkflat_subtracted and master.already_calibrated and master.units == "normalized"
    assert master.warning is None
    for r in range(2):
        for c in range(2):
            assert abs(float(np.median(master.image[r::2, c::2])) - 1.0) < 0.01

    corrected = apply_flat(light, master, light_dark)
    missed = build_master_flat(_tagged(raw_flat, meta), bayer=True)
    uncorrected = apply_flat(light, missed, light_dark)
    corrected_ratio = _ring_beside(corrected, center, DONUT_RADIUS)
    uncorrected_ratio = _ring_beside(uncorrected, center, DONUT_RADIUS)
    corrected_corner = _cell_corner_center(corrected)
    uncorrected_corner = _cell_corner_center(uncorrected)
    true_ratio = _ring_beside(response, center, DONUT_RADIUS)
    master_ratio = _ring_beside(master.image, center, DONUT_RADIUS)
    missed_ratio = _ring_beside(missed.image, center, DONUT_RADIUS)

    assert abs(corrected_ratio - 1.0) < 0.02, corrected_ratio
    assert abs(uncorrected_ratio - 1.0) > 0.05, uncorrected_ratio
    assert abs(corrected_ratio - 1.0) < abs(uncorrected_ratio - 1.0) / 5
    assert abs(corrected_corner - 1.0) < 0.03
    assert abs(master_ratio - true_ratio) < 0.03
    assert missed_ratio > master_ratio + 0.05
    assert missed.warning == NO_MATCHING_DARK_FLAT
    assert "no matching dark flat" in missed.warning
    assert not missed.darkflat_subtracted
    green = response[0::2, 1::2]
    expected = SKY * float(np.median(green))
    assert abs(float(np.median(corrected[0::2, 1::2])) - expected) / expected < 0.02
    red = corrected[0::2, 0::2]
    assert abs(float(np.median(red)) / float(np.median(corrected[0::2, 1::2])) - 0.80) < 0.03
    print("METRICS donut " + json.dumps({
        "corrected_ring_beside": round(corrected_ratio, 4),
        "uncorrected_ring_beside": round(uncorrected_ratio, 4),
        "corrected_corner_center": round(corrected_corner, 4),
        "uncorrected_corner_center": round(uncorrected_corner, 4),
        "true_ring_beside": round(true_ratio, 4),
        "master_ring_beside": round(master_ratio, 4),
        "without_darkflat_ring_beside": round(missed_ratio, 4),
        "green_level_adu": round(float(np.median(corrected[0::2, 1::2])), 2),
        "expected_green_level_adu": round(expected, 2),
    }))


def test_no_matching_dark_flat_warns_for_exposure_gain_offset_and_temperature():
    _response, _center, raw_flat, dark_flat, _light, _light_dark = _scene()
    flat_meta = _meta(H, W, exptime=2.0, gain=100, offset=50, temp=-10)
    cases = {
        "exposure": _meta(H, W, exptime=10.0),
        "gain": _meta(H, W, gain=0),
        "offset": _meta(H, W, offset=30),
        "temperature": _meta(H, W, temp=-14.0),
    }
    for name, dark_meta in cases.items():
        assert match_dark_flat(flat_meta, dark_meta) is not None, name
        master = build_master_flat(
            [(raw_flat, flat_meta)],
            build_master_dark_flat([(dark_flat, dark_meta)], flat_meta=flat_meta),
            bayer=True,
        )
        assert master.warning == NO_MATCHING_DARK_FLAT, name
        assert "no matching dark flat" in master.warning
        assert not master.darkflat_subtracted

    short_flat = _meta(H, W, exptime=0.2, temp=-10.0)
    short_dark = _meta(H, W, exptime=0.2, temp=-14.0)
    assert match_dark_flat(short_flat, short_dark) is not None
    short = build_master_flat(
        [(raw_flat, short_flat)],
        build_master_dark_flat([(dark_flat, short_dark)], flat_meta=short_flat),
        bayer=True,
    )
    assert short.warning == NO_MATCHING_DARK_FLAT

    missing_temp = _meta(H, W, temp=None)
    assert match_dark_flat(missing_temp, missing_temp) is None
    built = build_master_dark_flat(
        [(dark_flat, missing_temp), (dark_flat, _meta(H, W, gain=0))],
        flat_meta=missing_temp,
    )
    assert built.warning is None and built.n_combined == 1 and built.n_rejected == 1
    assert built.temperature_checked is False
    master = build_master_flat([(raw_flat, missing_temp)], built, bayer=True)
    assert master.warning is None and master.darkflat_subtracted
    assert any("temperature was not" in note for note in master.notes)
    assert match_dark_flat(flat_meta, _meta(H, W, offset=None)) == "offset not in the header"


def test_unit_mismatch_refuses_to_mix_adu_and_normalized():
    _response, _center, raw_flat, dark_flat, light, light_dark = _scene()
    meta = _meta(H, W)
    master = build_master_flat([(raw_flat, meta)], build_master_dark_flat([(dark_flat, meta)], flat_meta=meta))
    with pytest.raises(UnitMismatch, match="normalized"):
        build_master_flat([(master.image, meta)], dark_flat)
    with pytest.raises(UnitMismatch, match="ADU"):
        build_master_flat([(master.image, meta)], dark_flat)
    with pytest.raises(UnitMismatch, match="normalized"):
        apply_flat(light, raw_flat, light_dark)
    with pytest.raises(UnitMismatch, match="normalized"):
        compare_flats(raw_flat, master)
    report = compare_flats(master.image, master, bayer=True, pattern="RGGB")
    assert report.color_channel_ratios["R"] == pytest.approx(1.0, abs=1e-6)


def test_apply_flat_keeps_negative_pixels():
    light = np.full((8, 8), 100, np.float32)
    light[0, 0] = 10
    dark = np.full((8, 8), 50, np.float32)
    master = np.ones((8, 8), np.float32)
    out = apply_flat(light, master, dark)
    assert out.dtype == np.float32
    assert float(out[0, 0]) < 0
    assert float(out[1, 1]) == pytest.approx(50)


def test_sigma_clip_rejects_a_star_in_one_flat():
    _response, _center, raw_flat, dark_flat, _light, _light_dark = _scene()
    meta = _meta(H, W)
    flats = [(raw_flat.copy(), meta) for _ in range(5)]
    spiked = raw_flat.copy()
    spiked[4, 4] = 60000
    flats[0] = (spiked, meta)
    dark = build_master_dark_flat([(dark_flat, meta)], flat_meta=meta)
    master = build_master_flat(flats, dark, bayer=True)
    clean = build_master_flat(_tagged(raw_flat, meta), dark, bayer=True)
    assert abs(float(master.image[4, 4]) - float(clean.image[4, 4])) < 0.02


def test_compare_scores_donut_vignetting_color_and_star_leakage():
    response, _center, raw_flat, dark_flat, _light, _light_dark = _scene()
    meta = _meta(H, W)
    reference = build_master_flat(
        [(raw_flat, meta)], build_master_dark_flat([(dark_flat, meta)], flat_meta=meta), bayer=True,
    )
    synthetic = build_master_flat(
        [(raw_flat, meta)], build_master_dark_flat([(dark_flat, meta)], flat_meta=meta), bayer=True,
    )
    matched = compare_flats(synthetic, reference, bayer=True, pattern="RGGB")
    assert matched.reproduces_donuts
    assert matched.donut_residual < 0.02
    assert matched.donut_depth_error < 0.02
    assert matched.vignetting_rms < 0.02
    for value in matched.color_channel_ratios.values():
        assert value == pytest.approx(1.0, abs=0.01)
    assert abs(matched.corner_to_center_synthetic - matched.corner_to_center_reference) < 0.01

    smooth_raw, smooth_dark = _scene(depth=0.0)[2:4]
    smooth = build_master_flat(
        [(smooth_raw, meta)], build_master_dark_flat([(smooth_dark, meta)], flat_meta=meta), bayer=True,
    )
    missed = compare_flats(smooth, reference, bayer=True, pattern="RGGB")
    assert not missed.reproduces_donuts
    assert missed.donut_residual > matched.donut_residual + 0.05
    assert "does not reproduce" in " ".join(missed.notes)

    tinted = synthetic.image.copy()
    tinted[0::2, 0::2] *= np.float32(1.20)
    color = compare_flats(tinted, reference, bayer=True, pattern="RGGB")
    assert color.color_channel_ratios["R"] == pytest.approx(1.20, abs=0.02)
    assert color.color_channel_ratios["G1"] == pytest.approx(1.0, abs=0.02)

    leaked = synthetic.image.copy()
    mask = np.zeros(leaked.shape, dtype=bool)
    mask[8:12, 20:24] = True
    leaked[mask] = np.float32(3.0)
    stars = compare_flats(leaked, reference, bayer=True, pattern="RGGB", star_mask=mask)
    assert stars.star_leakage > 0.5
    print("METRICS compare " + json.dumps({
        "matched_donut_residual": matched.donut_residual,
        "matched_donut_depth_error": matched.donut_depth_error,
        "matched_vignetting_rms": matched.vignetting_rms,
        "matched_reproduces_donuts": matched.reproduces_donuts,
        "smooth_donut_residual": missed.donut_residual,
        "smooth_reproduces_donuts": missed.reproduces_donuts,
        "red_ratio_when_tinted": color.color_channel_ratios["R"],
        "star_leakage": stars.star_leakage,
        "reference_corner_to_center": matched.corner_to_center_reference,
    }))
    assert response.shape == reference.image.shape


# Six rings on an 800x1100 RGGB flat. Corner darkening is about 27%, the same
# scale as an ASI2600MC master. Real November frames are not in the repo.
_RING_FRACS = (
    (0.35, 0.30), (0.55, 0.68), (0.72, 0.42),
    (0.40, 0.58), (0.28, 0.62), (0.62, 0.32),
)


def _dust_rings(depth, *, h=800, w=1100, n=6, radius=16.0, width=2.0, vig=0.27,
                noise=0.0, seed=0):
    yy, xx = np.mgrid[:h, :w].astype(np.float64)
    cy, cx = (h - 1) / 2.0, (w - 1) / 2.0
    r2 = ((yy - cy) ** 2 + (xx - cx) ** 2) / (cy ** 2 + cx ** 2)
    image = 1.0 - vig * r2
    for index in range(n):
        fy, fx = _RING_FRACS[index]
        dist = np.hypot(xx - w * fx, yy - h * fy)
        image *= 1.0 - depth * np.exp(-0.5 * ((dist - radius) / width) ** 2)
    if noise:
        image = image + np.random.default_rng(seed).normal(0.0, noise, image.shape)
    color = np.array([[0.80, 1.00], [1.00, 0.70]])
    image *= color[(np.arange(h) % 2)[:, None], (np.arange(w) % 2)[None, :]]
    for row in range(2):
        for col in range(2):
            plane = image[row::2, col::2]
            med = float(np.median(plane))
            if med > 0:
                image[row::2, col::2] = plane / med
    return image.astype(np.float32)


def _note_numbers(notes):
    text = " ".join(notes)
    found = {}
    for name in ("noise", "deepest residual", "threshold"):
        match = re.search(rf"{name}=([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)", text)
        assert match, text
        found[name] = float(match.group(1))
    return text, found


def test_point_three_percent_rings_are_detected():
    shallow = _dust_rings(0.003)
    matched = compare_flats(shallow, shallow, bayer=True, pattern="RGGB")
    assert matched.reproduces_donuts
    assert matched.donut_depth_reference == pytest.approx(0.0020, abs=0.0008)
    assert matched.donut_depth_reference > DONUT_ABS_FLOOR
    assert matched.donut_depth_error < 1e-6
    assert matched.donut_residual < 1e-6

    blank = _dust_rings(0.0, n=0)
    missed = compare_flats(blank, shallow, bayer=True, pattern="RGGB")
    assert not missed.reproduces_donuts
    assert missed.donut_depth_synthetic < 0.5 * missed.donut_depth_reference
    assert "does not reproduce" in " ".join(missed.notes)
    assert missed.donut_residual > matched.donut_residual

    # The old 2% floor still misses these rings, and the note says how far short they were.
    legacy = compare_flats(
        shallow, shallow, bayer=True, pattern="RGGB",
        donut_sigma=LEGACY_DONUT_SIGMA, donut_floor=LEGACY_DONUT_ABS_FLOOR,
    )
    assert legacy.donut_depth_reference is None and not legacy.reproduces_donuts
    legacy_text, legacy_numbers = _note_numbers(legacy.notes)
    assert "stays above the threshold" in legacy_text
    assert legacy_numbers["deepest residual"] > legacy_numbers["threshold"]
    assert legacy_numbers["deepest residual"] < -0.001

    # Pixels that clear the gate but do not form a large enough patch are not "no signal".
    fragmented = compare_flats(shallow, shallow, bayer=True, pattern="RGGB", donut_min_pixels=100_000)
    assert fragmented.donut_depth_reference is None and not fragmented.reproduces_donuts
    frag_text, frag_numbers = _note_numbers(fragmented.notes)
    assert "below the threshold" in frag_text and "plane pixels" in frag_text
    assert frag_numbers["deepest residual"] < frag_numbers["threshold"]
    print("METRICS shallow_donut " + json.dumps({
        "depth_reference": matched.donut_depth_reference,
        "depth_error": matched.donut_depth_error,
        "reproduces_donuts": matched.reproduces_donuts,
        "blank_synthetic_depth": missed.donut_depth_synthetic,
        "blank_reproduces_donuts": missed.reproduces_donuts,
        "legacy_noise": legacy_numbers["noise"],
        "legacy_deepest": legacy_numbers["deepest residual"],
        "legacy_threshold": legacy_numbers["threshold"],
        "fragment_largest_note": frag_text,
    }))


def test_pure_noise_flat_reports_no_donut():
    rng = np.random.default_rng(0)
    image = 1.0 + rng.normal(0.0, 1e-4, (800, 1100))
    for row in range(2):
        for col in range(2):
            plane = image[row::2, col::2]
            image[row::2, col::2] = plane / np.median(plane)
    report = compare_flats(image.astype(np.float32), image.astype(np.float32), bayer=True, pattern="RGGB")
    assert report.donut_depth_reference is None
    assert report.donut_depth_synthetic is None
    assert report.donut_depth_error is None
    assert not report.reproduces_donuts
    text, numbers = _note_numbers(report.notes)
    assert "stays above the threshold" in text
    assert numbers["deepest residual"] > numbers["threshold"]
    assert numbers["noise"] > 0
    assert numbers["deepest residual"] > -DONUT_ABS_FLOOR
    print("METRICS noise_donut " + json.dumps({
        "noise": numbers["noise"],
        "deepest_residual": numbers["deepest residual"],
        "threshold": numbers["threshold"],
        "reproduces_donuts": report.reproduces_donuts,
    }))


def test_four_percent_donut_still_reproduces():
    deep = _dust_rings(0.04, n=2)
    report = compare_flats(deep, deep, bayer=True, pattern="RGGB")
    assert report.reproduces_donuts
    assert report.donut_depth_reference > 0.015
    assert report.donut_depth_error < 1e-6
    shallow = _dust_rings(0.003)
    shallow_report = compare_flats(shallow, shallow, bayer=True, pattern="RGGB")
    assert report.donut_depth_reference > shallow_report.donut_depth_reference * 5

    legacy = compare_flats(
        deep, deep, bayer=True, pattern="RGGB",
        donut_sigma=LEGACY_DONUT_SIGMA, donut_floor=LEGACY_DONUT_ABS_FLOOR,
    )
    assert legacy.reproduces_donuts
    assert legacy.donut_depth_reference >= LEGACY_DONUT_ABS_FLOOR
    print("METRICS four_percent_donut " + json.dumps({
        "depth_reference": report.donut_depth_reference,
        "reproduces_donuts": report.reproduces_donuts,
        "legacy_depth_reference": legacy.donut_depth_reference,
        "legacy_reproduces_donuts": legacy.reproduces_donuts,
    }))


def test_mixed_flat_settings_are_refused():
    _response, _center, raw_flat, _dark_flat, _light, _light_dark = _scene()
    with pytest.raises(CalibrationError, match="do not share"):
        build_master_flat([(raw_flat, _meta(H, W, exptime=2.0)), (raw_flat, _meta(H, W, exptime=10.0))])


def test_fits_inputs_match_and_are_removed(tmp_path):
    _response, _center, raw_flat, dark_flat, _light, _light_dark = _scene()
    flat_path = tmp_path / "flat.fits"
    dark_path = tmp_path / "darkflat.fits"
    try:
        for path, image, kind in ((flat_path, raw_flat, "Flat"), (dark_path, dark_flat, "Dark")):
            header = fits.Header()
            header["EXPTIME"] = 2.0
            header["GAIN"] = 100
            header["OFFSET"] = 50
            header["CCD-TEMP"] = -10.0
            header["INSTRUME"] = "ZWO ASI2600MC Pro"
            header["XBINNING"] = 1
            header["BAYERPAT"] = "RGGB"
            header["IMAGETYP"] = kind
            fits.writeto(path, np.clip(np.round(image), 0, 65535).astype(np.uint16), header)
        from research.flats import frame_meta
        with fits.open(flat_path, memmap=False) as hdul:
            meta = frame_meta(hdul[0].header)
        dark = build_master_dark_flat([dark_path], flat_meta=meta)
        master = build_master_flat([flat_path], dark, bayer=True)
        assert dark.warning is None and master.darkflat_subtracted
        assert master.image.shape == raw_flat.shape
        assert abs(float(np.median(master.image)) - 1.0) < 0.05
    finally:
        flat_path.unlink(missing_ok=True)
        dark_path.unlink(missing_ok=True)
        assert not flat_path.exists() and not dark_path.exists()


def test_compare_cli_writes_only_the_requested_report(tmp_path):
    image = np.ones((16, 16), np.float32)
    ref = tmp_path / "reference.npy"
    synth = tmp_path / "synthetic.npy"
    out = tmp_path / "report.json"
    np.save(ref, image)
    np.save(synth, image)
    env = os.environ.copy()
    root = Path(__file__).resolve().parents[2]
    env["PYTHONPATH"] = os.pathsep.join([str(root), str(root / "backend"), env.get("PYTHONPATH", "")])
    completed = subprocess.run(
        [sys.executable, "-m", "research.flats", str(ref), str(synth), "--output", str(out)],
        cwd=root, env=env, capture_output=True, text=True, check=False,
    )
    try:
        assert completed.returncode == 0, completed.stderr
        report = json.loads(out.read_text())
        assert "donut_residual" in report and "color_channel_ratios" in report
        assert "vignetting_rms" in report and "star_leakage" in report
    finally:
        for path in (ref, synth, out):
            path.unlink(missing_ok=True)


def test_float64_stack_is_4gib_and_the_tiled_budget_is_not():
    height, width = 4176, 6248
    naive = naive_float64_stack_bytes(21, height, width)
    assert naive == 21 * height * width * 8
    assert naive / 1024 ** 3 == pytest.approx(4.08235645, abs=1e-6)
    assert builder_bytes(22, height, width) < 1024 ** 3
    assert builder_bytes(22, 2822, 4144) < 1024 ** 3


def test_full_frame_tiles_stay_under_4gib():
    env = os.environ.copy()
    root = Path(__file__).resolve().parents[2]
    env["PYTHONPATH"] = os.pathsep.join([str(root), str(root / "backend"), env.get("PYTHONPATH", "")])
    env["OPENBLAS_NUM_THREADS"] = "1"
    completed = subprocess.run(
        [sys.executable, "-c", "from research.flats.test_masters import memory_probe; memory_probe()"],
        cwd=root, env=env, capture_output=True, text=True, check=False,
    )
    assert completed.returncode == 0, completed.stderr
    print(completed.stdout)
    rows = [json.loads(line) for line in completed.stdout.splitlines() if line.startswith("{")]
    assert len(rows) == 2
    for row in rows:
        assert row["hwm_bytes"] < 4 * 1024 ** 3
        # Short-lived tile copies raise RSS above the retained cube. Still less than
        # holding every frame as float32, and less than the 4.08 GiB float64 stack.
        assert row["delta_bytes"] < row["n_frames"] * row["height"] * row["width"] * 4
        assert row["delta_bytes"] < int(1.5 * 1024 ** 3)
        assert row["max_rows"] < row["height"]
        assert row["max_rows"] <= row["row_limit"]
        assert abs(row["master_median"] - 1.0) < 1e-3


class _StripFrame:
    """Generates row slices and never stores the full frame."""

    def __init__(self, shape, value):
        self.shape = shape
        self.ndim = 2
        self.value = np.float32(value)
        self.max_rows = 0

    def __getitem__(self, sl):
        if isinstance(sl, tuple):
            sl = sl[0]
        if not isinstance(sl, slice):
            raise TypeError("expected a row slice")
        y0, y1, step = sl.indices(self.shape[0])
        if step not in (None, 1):
            raise TypeError("expected a contiguous row slice")
        self.max_rows = max(self.max_rows, y1 - y0)
        return np.full((y1 - y0, self.shape[1]), self.value, np.float32)


def _hwm_bytes() -> int:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1]) * 1024
    raise RuntimeError("VmHWM missing")


def memory_probe():
    """Build 22 full-size masters from strip frames. Prints one JSON object per sensor."""
    sensors = (("ASI2600MC", 4176, 6248), ("ASI294MC", 2822, 4144))
    for name, height, width in sensors:
        before = _hwm_bytes()
        meta = _meta(height, width)
        darks = [(_StripFrame((height, width), 4000.0), meta) for _ in range(22)]
        flats = [(_StripFrame((height, width), 12000.0), meta) for _ in range(22)]
        dark = build_master_dark_flat(darks, flat_meta=meta)
        master = build_master_flat(flats, dark, bayer=True)
        after = _hwm_bytes()
        plane_w = (width + 1) // 2
        plane_step = max(1, COMBINE_STRIP_PIXELS // plane_w)
        row_limit = 2 * plane_step
        max_rows = max(frame.max_rows for frame, _meta_item in darks + flats)
        payload = {
            "sensor": name,
            "height": height,
            "width": width,
            "n_frames": 22,
            "baseline_bytes": before,
            "hwm_bytes": after,
            "delta_bytes": after - before,
            "max_rows": max_rows,
            "row_limit": row_limit,
            "builder_bytes": builder_bytes(22, height, width),
            "naive_21_float64_bytes": naive_float64_stack_bytes(21, height, width),
            "master_median": float(np.median(master.image)),
            "darkflat_subtracted": master.darkflat_subtracted,
        }
        assert master.darkflat_subtracted and master.warning is None
        assert max_rows <= row_limit
        assert after < 4 * 1024 ** 3
        print(json.dumps(payload), flush=True)
        del dark, master, darks, flats


def test_repo_did_not_gain_a_frame_file():
    root = Path(__file__).resolve().parents[2]
    leaked = [path for path in (root / "research" / "flats").glob("*")
              if path.suffix.lower() in {".fits", ".fit", ".fts", ".npy", ".png", ".jpg"}]
    assert leaked == []

