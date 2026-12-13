"""Generated-data gates for issue #86.

Numbers here are synthetic. They are not a claim about the owner's ASIAIR frames.
Real lights, flats and dark flats were not in this checkout; that row stays
``needs_real_data``.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits

from app.engine.autocal import is_synthetic_master
from app.engine.calibration import CalibrationSet
from app.engine.synthetic_flat import enabled
from app.engine.synthetic_flat.additive import from_bias_and_rate, from_master_dark, zero_additive
from app.engine.synthetic_flat.cfa import PLANE_OFFSETS, split_planes
from app.engine.synthetic_flat.estimate import Frame, estimate, unconditional_plane_superflat
from app.engine.synthetic_flat.gpu import active_backend, cube_nbytes, nanmedian_frames, tile_nbytes
from app.engine.synthetic_flat.profile import (
    FITS_NAME, detect_drift, dust_features, load_profile, recover_throughput, save_profile, scrub, write_simulated_raw,
)
from app.engine.synthetic_flat.validate import (
    SyntheticFlatError, apply_throughput, color_ratios, darkflats_match_flats, dust_depth,
    median_abs_rel, refuse_darkflat_on_throughput, score_against_truth, validate_directory,
)

RESULTS: dict[str, dict] = {}
H, W = 96, 80
PATTERN = "RGGB"
COLORS = {"R": 0.72, "G1": 1.0, "G2": 0.97, "B": 0.62}


def _record(key: str, result: str, detail: str) -> None:
    RESULTS[key] = {"result": result, "detail": detail}


@pytest.fixture(scope="module", autouse=True)
def _dump_results():
    yield
    path = Path("/tmp/issue86_results.json")
    path.write_text(json.dumps(RESULTS, indent=2))


def _optical(h, w, center, k, dust=None) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w]
    radius = np.hypot((xx - center[0]) / (w / 2.0), (yy - center[1]) / (h / 2.0))
    field = (1.0 + (k * radius) ** 2) ** -2
    if dust is not None:
        cx, cy, ring, width, depth = dust
        dist = np.hypot(xx - cx, yy - cy)
        field = field * (1.0 - depth * np.exp(-0.5 * ((dist - ring) / width) ** 2))
    return field.astype(np.float64)


def _normalize(flat: np.ndarray) -> np.ndarray:
    out = np.empty_like(flat, dtype=np.float32)
    for name, y, x in PLANE_OFFSETS[PATTERN]:
        plane = flat[y::2, x::2]
        out[y::2, x::2] = plane / np.median(plane)
    return out


def _colorize(scene: np.ndarray) -> np.ndarray:
    out = np.array(scene, dtype=np.float64, copy=True)
    for name, y, x in PLANE_OFFSETS[PATTERN]:
        out[y::2, x::2] *= COLORS[name]
    return out


def _large_dithers(n=16):
    grid = [(float(dy), float(dx)) for dy in range(-16, 17, 8) for dx in range(-16, 17, 8)]
    return grid[:n]


def _wide_dithers():
    """Dithers that cross a large nebula, so each detector pixel also sees blank sky."""
    return [(float(dy), float(dx)) for dy in range(-24, 25, 12) for dx in range(-24, 25, 12)]


def _render(flat, shift, sky, stars, nebula, gradient, additive, exptime, rng, noise=1.0):
    dy, dx = shift
    yy, xx = np.mgrid[0:H, 0:W]
    sy, sx = yy - dy, xx - dx
    scene = np.full((H, W), sky, dtype=np.float64)
    for sx0, sy0, amp, sig in stars:
        scene += amp * np.exp(-0.5 * ((sx - sx0) ** 2 + (sy - sy0) ** 2) / sig ** 2)
    nebula_map = np.zeros((H, W), dtype=np.float64)
    if nebula is not None:
        nx, ny, amp, sig = nebula
        nebula_map = amp * np.exp(-0.5 * ((sx - nx) ** 2 + (sy - ny) ** 2) / sig ** 2)
        scene += nebula_map
    if gradient is not None:
        bx, by = gradient
        xn = (xx - (W - 1) / 2.0) / (W / 2.0)
        yn = (yy - (H - 1) / 2.0) / (H / 2.0)
        scene = scene + sky * (bx * xn + by * yn)
    colored = _colorize(scene)
    light = additive + flat * colored
    if noise:
        light = light + rng.normal(0.0, noise, light.shape)
    return light.astype(np.float32), _colorize(nebula_map)


def _frames(flat, shifts, sky, stars, nebula, additive_for, gradients=None, exptime=120.0, noise=1.0, **meta):
    rng = np.random.default_rng(86)
    frames = []
    nebula_maps = []
    for i, shift in enumerate(shifts):
        exp = exptime[i] if isinstance(exptime, (list, tuple)) else exptime
        additive = additive_for(exp) if callable(additive_for) else additive_for
        gradient = None if gradients is None else gradients[i]
        light, neb = _render(flat, shift, sky, stars, nebula, gradient, additive, exp, rng, noise=noise)
        nebula_maps.append(neb)
        frames.append(Frame(
            data=light, dither_yx=shift, exptime=float(exp), pattern=PATTERN,
            gain=meta.get("gain", 100.0), offset=meta.get("offset", 50.0),
            temperature=-10.0, instrument="ZWO ASI2600MC Pro", telescope="600mm Newtonian",
            filter_name="OSC", binning=1, focus=meta.get("focus", 10000.0),
        ))
    return frames, nebula_maps


def _master(flat, shifts, **kwargs):
    bias = kwargs.pop("bias", 500.0)
    rate = kwargs.pop("rate", 0.25)
    additive = kwargs.pop("additive", None)

    def additive_for(exp):
        if additive is not None:
            return additive
        return bias + rate * exp

    frames, nebs = _frames(flat, shifts, additive_for=additive_for, **kwargs)
    model = from_master_dark(np.asarray(additive if additive is not None else bias + rate * frames[0].exptime, dtype=np.float32))
    if additive is None and rate:
        # A spatially uniform rate still has to be the per-frame value, not one exposure's dark reused.
        model = from_bias_and_rate(bias, rate)
    return frames, nebs, model


def _stars():
    return [(18.0, 22.0, 4000.0, 2.2), (70.0, 30.0, 2500.0, 2.0), (24.0, 68.0, 1800.0, 1.8)]


def _dust():
    return (34.0, 48.0, 11.0, 2.2, 0.16)


def _flat(center=None, k=0.48, dust=_dust()):
    return _optical(H, W, center or (W * 0.62, H * 0.38), k, dust)


def _blank(flat_norm, calibrated):
    # Pixels well away from the injected stars in every dither are not required;
    # a central patch that the star list avoids is enough for color ratios.
    return np.ones(flat_norm.shape, dtype=bool)


def test_known_offset_and_dark_current():
    truth = _normalize(_flat())
    frames, _, model = _master(_flat(), _large_dithers(), sky=900.0, stars=_stars(), nebula=None)
    result = estimate(frames, additive=model)
    assert result.flat is not None, result.notes
    err = median_abs_rel(result.flat, truth)
    _record("known_offset_dark", "passed" if err < 0.01 else "failed", f"median |dF|/F={err:.4f}; additive={result.additive_kind}")
    assert result.additive_kind == "bias_dark"
    assert err < 0.01


def test_off_center_vignetting_and_dust_and_large_dither():
    raw = _flat()
    truth = _normalize(raw)
    frames, _, model = _master(raw, _large_dithers(), sky=900.0, stars=_stars(), nebula=None)
    result = estimate(frames, additive=model)
    assert result.flat is not None, result.notes
    scored = score_against_truth(result.flat, truth, dust=_dust(), pattern=PATTERN)
    plane = unconditional_plane_superflat(frames, additive=model)
    plane_err = median_abs_rel(plane, truth)
    ok = scored["median_abs_rel_within_1pct"] and scored["corner_within_2pp"] and scored["dust_within_2pp"]
    _record("off_center_vignetting", "passed" if scored["corner_within_2pp"] else "failed",
            f"corner residual={scored['vignetting_residual']:.4f}")
    _record("dust", "passed" if scored["dust_within_2pp"] else "failed",
            f"donut residual={scored['donut_residual']:.4f} estimate={scored['dust_depth_estimate']:.4f} truth={scored['dust_depth_truth']:.4f}")
    _record("large_dither", "passed" if scored["median_abs_rel_within_1pct"] else "failed",
            f"median |dF|/F={scored['median_abs_rel']:.4f}; plane-method={plane_err:.4f}; confidence={result.confidence}")
    assert result.confidence == "validated_reusable"
    assert scored["median_abs_rel"] < 0.01
    assert scored["vignetting_residual"] <= 0.02
    assert scored["donut_residual"] <= 0.02
    assert plane_err > scored["median_abs_rel"]


def test_injected_nebulosity_survives_and_colors_and_stars():
    raw = _flat()
    truth = _normalize(raw)
    nebula = (40.0, 28.0, 420.0, 10.0)
    frames, nebs, model = _master(raw, _wide_dithers(), sky=900.0, stars=_stars(), nebula=nebula)
    result = estimate(frames, additive=model)
    assert result.flat is not None, result.notes
    err = median_abs_rel(result.flat, truth)
    light = frames[0].data
    additive = model.image(light.shape, frames[0].exptime)
    recovered = apply_throughput(light, additive, result.flat)
    reference = apply_throughput(light, additive, truth)
    region = nebs[0] > 0.15 * np.max(nebs[0])
    blank = ~region
    rec_flux = float(np.sum((recovered - np.median(recovered[blank]))[region]))
    ref_flux = float(np.sum((reference - np.median(reference[blank]))[region]))
    diffuse = abs(rec_flux / ref_flux - 1.0)
    # Stellar aperture on a star that is not inside the nebula, in the frame
    # whose dither is zero so sky coordinates and detector coordinates match.
    held = next(i for i, frame in enumerate(frames) if frame.dither_yx == (0.0, 0.0))
    sx, sy = 24.0, 68.0
    yy, xx = np.mgrid[0:H, 0:W]
    core = (yy - sy) ** 2 + (xx - sx) ** 2 <= 4.0 ** 2
    held_add = model.image(frames[held].data.shape, frames[held].exptime)
    held_rec = apply_throughput(frames[held].data, held_add, result.flat)
    held_ref = apply_throughput(frames[held].data, held_add, truth)
    star_rec = float(np.sum((held_rec - np.median(held_rec[~core]))[core]))
    star_ref = float(np.sum((held_ref - np.median(held_ref[~core]))[core]))
    photo = abs(star_rec / star_ref - 1.0)
    colors_rec = color_ratios(recovered, PATTERN)
    colors_ref = color_ratios(reference, PATTERN)
    color_err = max(
        abs(colors_rec["R_over_G"] / colors_ref["R_over_G"] - 1.0),
        abs(colors_rec["B_over_G"] / colors_ref["B_over_G"] - 1.0),
    )
    star_pixels = np.zeros((H, W), dtype=bool)
    for dy, dx in _wide_dithers():
        y = int(round(sy + dy))
        x = int(round(sx + dx))
        if 0 <= y < H and 0 <= x < W:
            star_pixels[max(0, y - 1):y + 2, max(0, x - 1):x + 2] = True
    leak = float(np.median(np.abs(result.flat[star_pixels] / truth[star_pixels] - 1.0)))
    _record("nebulosity", "passed" if diffuse < 0.05 and err < 0.01 else "failed",
            f"diffuse={diffuse:.4f}; flat median |dF|/F={err:.4f}")
    _record("color_ratios", "passed" if color_err < 0.02 else "failed",
            f"max color-ratio error={color_err:.4f} R/G={colors_rec['R_over_G']:.3f}")
    _record("photometry_leakage", "passed" if photo < 0.02 and leak < 0.02 else "failed",
            f"flux bias={photo:.4f}; star leakage={leak:.4f}")
    assert err < 0.01
    assert diffuse < 0.05
    assert photo < 0.02
    assert color_err < 0.02
    assert leak < 0.02
    assert star_pixels.any()


def test_cfa_planes_are_independent():
    flat = np.empty((H, W), dtype=np.float64)
    ks = {"R": 0.30, "G1": 0.55, "G2": 0.50, "B": 0.70}
    for name, y, x in PLANE_OFFSETS[PATTERN]:
        ph, pw = flat[y::2, x::2].shape
        yy, xx = np.mgrid[0:ph, 0:pw]
        radius = np.hypot((xx - pw * 0.45) / (pw / 2.0), (yy - ph * 0.55) / (ph / 2.0))
        flat[y::2, x::2] = (1.0 + (ks[name] * radius) ** 2) ** -2
    truth = _normalize(flat)
    frames, _, model = _master(flat, _large_dithers(), sky=900.0, stars=_stars(), nebula=None, noise=0.5)
    result = estimate(frames, additive=model)
    assert result.flat is not None, result.notes
    errs = {}
    for name, _, _ in PLANE_OFFSETS[PATTERN]:
        est = split_planes(result.flat, PATTERN)[name]
        ref = split_planes(truth, PATTERN)[name]
        errs[name] = float(np.median(np.abs(est - ref) / ref))
    _record("cfa_planes", "passed" if max(errs.values()) < 0.01 else "failed",
            " ".join(f"{k}={v:.4f}" for k, v in errs.items()))
    assert max(errs.values()) < 0.01
    r_ratio = float(np.median(split_planes(result.flat, PATTERN)["R"][:4, :4]))
    b_ratio = float(np.median(split_planes(result.flat, PATTERN)["B"][:4, :4]))
    assert abs(r_ratio - b_ratio) > 0.02


def test_illumination_gradients_do_not_replace_the_flat():
    raw = _flat(dust=None)
    truth = _normalize(raw)
    rng = np.random.default_rng(3)
    gradients = [(float(bx), float(by)) for bx, by in rng.uniform(-0.05, 0.05, size=(16, 2))]
    frames, _, model = _master(raw, _large_dithers(), sky=900.0, stars=_stars(), nebula=None, gradients=gradients, noise=0.5)
    result = estimate(frames, additive=model)
    assert result.flat is not None, result.notes
    err = median_abs_rel(result.flat, truth)
    plane = unconditional_plane_superflat(frames, additive=model)
    plane_err = median_abs_rel(plane, truth)
    _record("illumination_gradients", "passed" if err < 0.01 and err < plane_err else "failed",
            f"division={err:.4f}; unconditional plane subtraction={plane_err:.4f}")
    assert err < 0.01
    assert plane_err > err


def test_no_dither_and_small_dither_and_full_field():
    raw = _flat()
    truth = _normalize(raw)
    still, _, model = _master(raw, [(0.0, 0.0)] * 8, sky=900.0, stars=_stars(), nebula=(40.0, 40.0, 500.0, 18.0))
    refused = estimate(still, additive=model)
    assert refused.flat is None
    assert refused.confidence == "insufficient"
    small_shifts = [(float(dy), float(dx)) for dy in (0, 2) for dx in (0, 2)] * 3
    small, _, model_s = _master(raw, small_shifts, sky=900.0, stars=_stars(), nebula=None)
    provisional = estimate(small, additive=model_s)
    assert provisional.flat is not None, provisional.notes
    assert provisional.confidence == "provisional_vignetting"
    assert provisional.dust_applied is False
    est_depth = dust_depth(provisional.flat, (_dust()[0], _dust()[1]), _dust()[2], _dust()[3])
    truth_depth = dust_depth(truth, (_dust()[0], _dust()[1]), _dust()[2], _dust()[3])
    # A sky-fixed ramp that covers the mosaic is not a flat.
    ramp_frames = []
    rng = np.random.default_rng(1)
    for shift in _large_dithers()[:12]:
        yy, xx = np.mgrid[0:H, 0:W]
        scene = 400.0 + 1400.0 * ((xx - shift[1]) / W)
        light = 500.0 + raw * _colorize(scene) + rng.normal(0, 1.0, (H, W))
        ramp_frames.append(Frame(data=light.astype(np.float32), dither_yx=shift, exptime=60.0, pattern=PATTERN,
                                 gain=100.0, offset=50.0, instrument="ZWO ASI2600MC Pro", telescope="600mm Newtonian"))
    full = estimate(ramp_frames, additive=from_master_dark(np.full((H, W), 500.0, np.float32)))
    _record("no_dither", "passed" if refused.flat is None else "failed", "no correction" if refused.flat is None else "flat was produced")
    _record("small_dither", "passed" if provisional.confidence == "provisional_vignetting" and est_depth < 0.05 else "failed",
            f"confidence={provisional.confidence}; dust depth estimate={est_depth:.3f} truth={truth_depth:.3f}")
    _record("full_field", "passed" if full.flat is None else "failed",
            "abstained" if full.flat is None else f"flat produced ({full.confidence})")
    assert est_depth < 0.05
    assert truth_depth > 0.08
    assert full.flat is None


def test_gain_offset_mismatch_and_short_stack_fail_closed():
    raw = _flat(dust=None)
    frames, _, model = _master(raw, _large_dithers()[:8], sky=900.0, stars=_stars(), nebula=None)
    frames[3].gain = 200.0
    mismatched = estimate(frames, additive=model)
    assert mismatched.flat is None
    assert any("gain" in note for note in mismatched.notes)
    frames[3].gain = 100.0
    frames[2].offset = 80.0
    offset_mismatch = estimate(frames, additive=model)
    assert offset_mismatch.flat is None
    short, _, model_s = _master(raw, _large_dithers()[:3], sky=900.0, stars=[], nebula=None)
    refused = estimate(short, additive=model_s)
    _record("gain_offset_mismatch", "passed", "gain and offset mismatches refused")
    _record("insufficient_coverage", "passed" if refused.flat is None else "failed",
            refused.notes[-1] if refused.notes else "")
    assert refused.flat is None
    assert refused.confidence == "insufficient"


def test_lights_only_needs_varied_exposure_and_real_dark_is_allowed():
    raw = _flat(dust=None)
    truth = _normalize(raw)
    equal, _ = _frames(raw, _large_dithers()[:8], sky=900.0, stars=_stars(), nebula=None,
                       additive_for=lambda exp: 500.0, exptime=120.0)
    blocked = estimate(equal, additive=None)
    assert blocked.flat is None
    assert blocked.additive_kind == "unconstrained"
    # Exposure variation identifies a uniform bias. Scene rate scales with exposure.
    shifts = _large_dithers()
    exposures = [40.0 if i % 2 == 0 else 160.0 for i in range(len(shifts))]
    varied, _ = _frames(
        raw, shifts, sky=0.0, stars=[], nebula=None,
        additive_for=lambda exp: 420.0,
        exptime=exposures, noise=0.4,
    )
    # Put a per-second sky into the frames directly so the intercept is the bias.
    rng = np.random.default_rng(5)
    for frame in varied:
        scene = _colorize(np.full((H, W), 12.0 * frame.exptime))
        frame.data = (420.0 + raw * scene + rng.normal(0, 0.4, (H, W))).astype(np.float32)
    varied_result = estimate(varied, additive=None)
    assert varied_result.flat is not None, varied_result.notes
    varied_err = median_abs_rel(varied_result.flat, truth)
    dark = np.full((H, W), 530.0, np.float32)
    assisted, _, _ = _master(raw, shifts, sky=900.0, stars=_stars(), nebula=None, additive=dark, bias=0, rate=0)
    assisted_result = estimate(assisted, additive=from_master_dark(dark))
    assert assisted_result.flat is not None
    assert assisted_result.additive_kind == "master_dark"
    _record("synthetic_plus_dark", "passed" if assisted_result.high_confidence else "failed",
            f"confidence={assisted_result.confidence}; lights-only varied-exposure |dF|/F={varied_err:.4f}")
    assert varied_err < 0.01
    assert any("not a light percentile" in note.lower() for note in varied_result.notes)


def test_double_subtraction_guard_and_fits_roundtrip(tmp_path):
    truth = _normalize(_flat(dust=None))
    with pytest.raises(SyntheticFlatError):
        refuse_darkflat_on_throughput({"SYNFLAT": True, "FLATSTAT": "normalized-dimensionless", "subtract_darkflat": True})
    raw_light = np.full((H, W), 80.0, np.float32)
    calibrated = apply_throughput(raw_light, np.full((H, W), 200.0, np.float32), np.ones((H, W), np.float32))
    assert calibrated[0, 0] < 0
    assert float(calibrated[0, 0]) == pytest.approx(-120.0)
    profile = save_profile(tmp_path, estimate(
        _master(_flat(dust=None), _large_dithers()[:8], sky=900.0, stars=[], nebula=None)[0],
        additive=from_bias_and_rate(500.0, 0.0),
    ), {"camera": "ZWO ASI2600MC Pro", "telescope": "600mm Newtonian", "RA": 12.0, "telescope_ip": "192.0.2.10"})
    loaded = load_profile(tmp_path)
    assert loaded["version"]
    assert "RA" not in loaded
    text = (tmp_path / "synthetic_flat_profile.json").read_text()
    assert "192.0.2.10" not in text
    with fits.open(tmp_path / FITS_NAME) as hdul:
        data = np.asarray(hdul[0].data)
        header = hdul[0].header
    assert data.dtype.kind == "f" and data.itemsize == 4
    assert header["BITPIX"] == -32
    assert header["SYNFLAT"] is True
    assert header["FLATSTAT"] == "normalized-dimensionless"
    assert header["BAYERPAT"] == "RGGB"
    assert "RA" not in header
    additive = np.full_like(truth, 250.0)
    raw_path, add_path = write_simulated_raw(tmp_path, truth, additive, scale=18000.0, profile=profile)
    recovered = recover_throughput(fits.getdata(raw_path), fits.getdata(add_path), PATTERN)
    assert median_abs_rel(recovered, truth) < 1e-5
    # Production dark-flat path: paired subtraction then CFA normalize.
    flats, darks = [], []
    for i in range(3):
        flats.append(tmp_path / f"flat_{i}.fits")
        darks.append(tmp_path / f"darkflat_{i}.fits")
        fits.writeto(flats[-1], fits.getdata(raw_path), overwrite=True)
        fits.writeto(darks[-1], fits.getdata(add_path), overwrite=True)
    cal = CalibrationSet.build(flats=[str(p) for p in flats], dark_flats=[str(p) for p in darks], bayer=True)
    built = median_abs_rel(cal.flat, truth)
    _record("double_subtraction", "passed", "dark-flat subtraction on dimensionless F refused; negatives kept")
    _record("fits_roundtrip", "passed" if built < 1e-4 else "failed",
            f"recover |dF|/F<1e-5; CalibrationSet.build |dF|/F={built:.6f}")
    assert built < 1e-4
    assert is_synthetic_master(FITS_NAME)
    assert profile["source"] == "synthetic"
    assert profile["darkflat_subtracted"] is False


def test_matched_darkflat_exposure(tmp_path):
    shape = (32, 32)
    flat = np.full(shape, 20000.0, np.float32)
    good = np.full(shape, 400.0, np.float32)
    bad_exp = 8.0

    def _write(path, data, exptime):
        header = fits.Header()
        header["EXPTIME"] = float(exptime)
        header["GAIN"] = 100
        header["OFFSET"] = 50
        header["CCD-TEMP"] = -10.0
        header["INSTRUME"] = "ZWO ASI2600MC Pro"
        header["BAYERPAT"] = "RGGB"
        header["XBINNING"] = 1
        fits.writeto(path, data, header, overwrite=True)

    flat_path = tmp_path / "flat.fits"
    good_path = tmp_path / "darkflat.fits"
    bad_path = tmp_path / "darkflat_long.fits"
    _write(flat_path, flat, 0.2)
    _write(good_path, good, 0.2)
    _write(bad_path, good, bad_exp)
    ok, reason = darkflats_match_flats([fits.getheader(flat_path)], [fits.getheader(good_path)])
    bad, why = darkflats_match_flats([fits.getheader(flat_path)], [fits.getheader(bad_path)])
    assert ok and not bad and "exposure" in why
    # BSCALE/BZERO are applied on read, not guessed from OFFSET.
    stored = np.arange(16, dtype=np.int16).reshape(4, 4)
    physical = stored.astype(np.float32) * 2.0 + 100.0
    scaled = tmp_path / "scaled.fits"
    hdu = fits.PrimaryHDU(stored)
    hdu.header["BSCALE"] = 2.0
    hdu.header["BZERO"] = 100.0
    hdu.writeto(scaled, overwrite=True)
    from app.engine.synthetic_flat.validate import _read
    data, _ = _read(scaled)
    assert np.allclose(data, physical)
    _record("matched_darkflat_exposure", "passed", f"matched dark flat accepted; {bad_exp:g}s dark flat refused ({why})")


def test_profile_drift_invalidates_moved_dust():
    flat = _normalize(_flat())
    moved = _normalize(_optical(H, W, (W * 0.62, H * 0.38), 0.48, (48.0, 48.0, 11.0, 2.2, 0.16)))
    previous = {"version": "issue86-1", "camera": "ZWO ASI2600MC Pro", "telescope": "600mm Newtonian",
                "bayerpat": PATTERN, "shape": [H, W], "dust_features": dust_features(flat, PATTERN)}
    current = dict(previous)
    current["dust_features"] = dust_features(moved, PATTERN)
    same = dict(previous)
    report = detect_drift(previous, current)
    stable = detect_drift(previous, same)
    assert report["invalidate"] is True
    assert stable["invalidate"] is False
    cleaned = scrub({"RA": 0.0, "DEC": 0.0, "camera": "ZWO ASI2600MC Pro", "note": "host 192.0.2.10"})
    assert "RA" not in cleaned and "DEC" not in cleaned and "note" not in cleaned
    _record("profile_drift", "passed", f"moved dust invalidate={report['invalidate']}; stable={stable['invalidate']}")


def test_gpu_fallback_and_tile_budget():
    stack = np.arange(24, dtype=np.float32).reshape(4, 3, 2)
    med, fell = nanmedian_frames(stack, np)
    assert not fell and np.allclose(med, np.nanmedian(stack, axis=0))

    class _Boom:
        def asarray(self, array):
            return np.asarray(array)

        def nanmedian(self, array, axis=0):
            raise RuntimeError("cuda oom")

        def asnumpy(self, array):
            return np.asarray(array)

    med2, fell2 = nanmedian_frames(stack, _Boom())
    assert fell2 and np.allclose(med2, np.nanmedian(stack, axis=0))
    tile = tile_nbytes(20, 6248, 32)
    cube = cube_nbytes(20, 4176, 6248)
    assert tile < 64 * 1024 * 1024
    assert cube > 1.5 * 1024 ** 3
    assert tile * 50 < cube
    xp, device = active_backend()
    _record("gpu_memory", "passed", f"backend={device}; tile={tile / 1024**2:.1f} MiB; 20-frame cube={cube / 1024**3:.2f} GiB; gpu fallbacks exercised")
    assert xp is not None


def test_disabled_by_default_and_not_wired(monkeypatch):
    monkeypatch.delenv("SYNTHETIC_FLAT_ENABLED", raising=False)
    assert enabled() is False
    image = np.ones((4, 4), np.float32)
    out, info = __import__("app.engine.synthetic_flat", fromlist=["apply_if_enabled"]).apply_if_enabled(
        image, 0.0, np.full((4, 4), 0.5, np.float32))
    assert info["applied"] is False
    assert np.allclose(out, image)
    root = Path(__file__).resolve().parents[1] / "app" / "engine"
    for name in ("session.py", "autocal.py", "__init__.py"):
        assert "synthetic_flat" not in (root / name).read_text()
    _record("flag_off", "passed", "SYNTHETIC_FLAT_ENABLED defaults off; session, autocal and engine init do not import it")


def test_validation_harness_labels_synthetic_and_blocks_missing(tmp_path):
    missing = validate_directory(tmp_path / "not-a-real-folder")
    assert missing["status"] == "needs_real_data"
    assert missing["real_data_passed"] is False
    raw = _flat(dust=None)
    truth = _normalize(raw)
    frames, _, model = _master(raw, _large_dithers()[:8], sky=900.0, stars=_stars(), nebula=None, noise=0.5)
    session = tmp_path / "session"
    for kind in ("lights", "flats", "darkflats", "darks"):
        (session / kind).mkdir(parents=True)
    dithers = []
    for i, frame in enumerate(frames):
        header = fits.Header()
        header["EXPTIME"] = frame.exptime
        header["GAIN"] = frame.gain
        header["OFFSET"] = frame.offset
        header["CCD-TEMP"] = -10.0
        header["INSTRUME"] = frame.instrument
        header["TELESCOP"] = frame.telescope
        header["BAYERPAT"] = PATTERN
        header["XBINNING"] = 1
        header["IMAGETYP"] = "Light"
        fits.writeto(session / "lights" / f"light_{i:02d}.fits", frame.data, header, overwrite=True)
        dithers.append({"dy": frame.dither_yx[0], "dx": frame.dither_yx[1]})
    (session / "dithers.json").write_text(json.dumps({"dithers": dithers}))
    (session / "SYNTHETIC_ORIGIN").write_text("generated\n")
    additive = model.image((H, W), frames[0].exptime)
    flat_level = 15000.0
    for i in range(4):
        header = fits.Header()
        header["EXPTIME"] = 0.2
        header["GAIN"] = 100
        header["OFFSET"] = 50
        header["CCD-TEMP"] = -10.0
        header["INSTRUME"] = "ZWO ASI2600MC Pro"
        header["BAYERPAT"] = PATTERN
        header["XBINNING"] = 1
        header["IMAGETYP"] = "Flat" if i >= 0 else "Flat"
        fits.writeto(session / "flats" / f"flat_{i}.fits", (flat_level * raw + 300.0).astype(np.float32), header, overwrite=True)
        header["IMAGETYP"] = "Dark Flat"
        fits.writeto(session / "darkflats" / f"darkflat_{i}.fits", np.full((H, W), 300.0, np.float32), header, overwrite=True)
    header = fits.getheader(session / "lights" / "light_00.fits")
    dark_header = header.copy()
    dark_header["IMAGETYP"] = "Dark"
    fits.writeto(session / "darks" / "dark.fits", np.asarray(additive, dtype=np.float32), dark_header, overwrite=True)
    report = validate_directory(session)
    assert report["data_origin"] == "synthetic"
    assert report["real_data_passed"] is False
    assert report["claim"].startswith("generated-data") or "not a claim" in report["claim"] or "synthetic" in report["claim"]
    assert "median_abs_rel" in report["metrics"]
    # Reference is the production flat, normalized, compared with the synthetic estimate.
    assert report["metrics"]["median_abs_rel"] < 0.02
    out = tmp_path / "report"
    from app.engine.synthetic_flat.cli import main
    assert main([str(session), "--out", str(out)]) == 0
    saved = json.loads((out / "synthetic_flat_report.json").read_text())
    assert saved["real_data_passed"] is False
    assert not (session / "synthetic_flat_report.json").exists()
    _ = truth


def test_zero_additive_is_explicit():
    assert zero_additive().kind == "zero"
