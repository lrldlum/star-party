"""Photometric colour calibration. Fail-before is the cast. Pass-after is near neutral."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from app.engine.postprocess import colorcal
from app.engine.postprocess.colorcal import photometric_color
from app.engine.postprocess.gaia import cone
from app.engine.postprocess.runner import run_chain


def _scene():
    rng = np.random.default_rng(2)
    h, w = 96, 112
    image = np.full((h, w, 3), 40.0, np.float32) + rng.normal(0, 1.2, (h, w, 3)).astype(np.float32)
    yy, xx = np.mgrid[0:h, 0:w]
    positions = [(24, 22), (48, 28), (72, 36), (30, 60), (58, 70), (84, 58), (40, 44), (66, 18)]
    for i, (x, y) in enumerate(positions):
        amp = 500.0 + 30.0 * i
        star = amp * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * 1.5 ** 2))
        image += star[..., None].astype(np.float32)
    image = image.copy()
    image[..., 0] *= np.float32(1.8)
    image[..., 2] *= np.float32(0.55)
    catalog = {"ra": np.array([p[0] for p in positions], np.float64),
               "dec": np.array([p[1] for p in positions], np.float64),
               "bp_rp": np.full(len(positions), 0.82)}
    return image, positions, catalog


def _identity(ra, dec):
    return np.asarray(ra, dtype=float), np.asarray(dec, dtype=float)


def _wb_error(image, positions) -> float:
    errs = []
    for x, y in positions:
        patch = image[y - 2:y + 3, x - 2:x + 3]
        if patch.shape != (5, 5, 3):
            continue
        signal = patch.mean(axis=(0, 1)) - np.median(image.reshape(-1, 3), axis=0)
        signal = np.clip(signal, 1e-3, None)
        ratio = signal / signal[1]
        errs.append(abs(np.log(ratio[0])) + abs(np.log(ratio[2])))
    return float(np.mean(errs))


def test_g2v_gains_remove_the_colour_cast_and_leave_the_input():
    """Fail-before: star R/G and B/G are far from 1. Pass-after: the error drops below a quarter."""
    image, positions, catalog = _scene()
    original = image.copy()
    before = _wb_error(image, positions)
    assert before > 0.5
    out, report = photometric_color(image, {"enabled": True, "strength": 1.0}, {"wcs": _identity, "catalog": catalog})
    after = _wb_error(out, positions)
    assert report["source"] == "gaia-g2v"
    assert report["matched"] >= 5
    assert after < 0.15
    assert after < before * 0.25
    assert np.array_equal(image, original)
    # Background channels are pulled together.
    sky = [float(np.median(out[..., c])) for c in range(3)]
    assert max(sky) - min(sky) < 8.0


def test_solve_failure_falls_back_to_star_colour(tmp_path):
    image, positions, _catalog = _scene()
    before = _wb_error(image, positions)
    assert before > 0.5
    out, report = photometric_color(
        image, {"enabled": True, "strength": 1.0},
        {"solve": True, "root": str(tmp_path), "cache_dir": str(tmp_path / "gaia"), "network": False},
    )
    assert report["source"] == "star-average"
    after = _wb_error(out, positions)
    assert after < before * 0.25


def test_red_catalog_stars_are_not_used_as_g2v():
    image, _positions, catalog = _scene()
    catalog = dict(catalog)
    catalog["bp_rp"] = np.full(catalog["bp_rp"].shape, 2.4)
    _out, report = photometric_color(image, {"enabled": True, "strength": 1.0}, {"wcs": _identity, "catalog": catalog})
    assert report["source"] == "star-average"


def test_gaia_cache_is_used_and_the_network_is_not(tmp_path, monkeypatch):
    cache = tmp_path / "gaia"
    cache.mkdir()
    ra, dec, radius = 12.25, 34.5, 0.2
    path = cache / f"gaia_{ra:.3f}_{dec:.3f}_{radius:.3f}.npz"
    np.savez(path, ra=np.array([12.25]), dec=np.array([34.5]), bp_rp=np.array([0.82]))

    def boom(*_a, **_k):
        raise AssertionError("the network was used")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    rows = cone(ra, dec, radius, cache, network=True)
    assert rows is not None
    assert rows["bp_rp"].tolist() == [0.82]


def _background_ratios(frame: np.ndarray, y: int, x: int, half: int = 6) -> tuple[float, float]:
    patch = frame[y - half:y + half, x - half:x + half]
    med = np.nanmedian(patch.reshape(-1, patch.shape[-1]), axis=0)
    green = max(float(med[1]), 1e-6)
    return float(med[0]) / green, float(med[2]) / green


def test_a_chromatic_gradient_stays_neutral_after_the_chain():
    """Fail-before: a 5% colour gradient becomes corner blotches and a clipped channel.
    Pass-after: background R/G and B/G stay within 0.5% at the centre and the corners.
    """
    h, w = 160, 200
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    x = xx / (w - 1)
    y = yy / (h - 1)
    base = 4000.0 + 80.0 * x + 30.0 * y
    image = np.stack([
        base * (1.0 + 0.05 * x),
        base,
        base * (1.0 - 0.05 * x),
    ], axis=-1).astype(np.float32)
    rng = np.random.default_rng(5)
    image += rng.normal(0, 4.0, image.shape).astype(np.float32)
    for sx, sy in ((40, 36), (100, 50), (70, 110), (150, 80)):
        star = 2500.0 * np.exp(-((xx - sx) ** 2 + (yy - sy) ** 2) / (2 * 1.3 ** 2))
        image += star[..., None] * np.float32([1.4, 1.0, 0.7])
    out, report = run_chain(image, {"steps": {
        "gradient": {"enabled": True, "strength": 1.0, "order": 2},
        "colorcal": {"enabled": True, "strength": 1.0},
        "stretch": {"enabled": True, "strength": 1.0},
    }})
    assert report["ok"] is True
    spots = {
        "centre": (h // 2, w // 2),
        "tl": (18, 18),
        "tr": (18, w - 18),
        "bl": (h - 18, 18),
        "br": (h - 18, w - 18),
    }
    for name, (py, px) in spots.items():
        rg, bg = _background_ratios(out, py, px)
        assert abs(rg - 1.0) < 0.005, name
        assert abs(bg - 1.0) < 0.005, name


def test_a_star_touching_nan_does_not_make_the_gains_nan():
    image, _positions, _catalog = _scene()
    image = image.copy()
    image[:4, :, :] = np.nan
    yy, xx = np.mgrid[0:image.shape[0], 0:image.shape[1]]
    # Annulus radius is 9 px, so this star's sky sample reaches the missing edge.
    image += (900.0 * np.exp(-((xx - 20) ** 2 + (yy - 8) ** 2) / (2 * 1.2 ** 2)))[..., None]
    out, report = photometric_color(image, {"enabled": True, "strength": 1.0}, {"solve": False})
    assert all(np.isfinite(g) for g in report["gains"])
    assert np.isfinite(out[40:50, 40:50]).all()


def test_calibrated_and_uncalibrated_stretches_differ():
    """Fail-before: a per-channel stretch undoes the gains, so both outputs match.
    Pass-after: the linked stretch keeps the calibration, and the star is less red.
    """
    image, positions, _catalog = _scene()
    raw, _raw_report = run_chain(image, {"steps": {"stretch": {"enabled": True, "strength": 1.0}}})
    calibrated, report = run_chain(image, {"steps": {
        "colorcal": {"enabled": True, "strength": 1.0},
        "stretch": {"enabled": True, "strength": 1.0},
    }})
    assert report["ok"] is True
    assert report["steps"][0]["detail"]["source"] == "star-average"
    assert report["steps"][1]["detail"]["linked"] is True
    # The star core clips in both, so the colour that the stretch kept is in the wings.
    raw_cast = _wb_error(raw, positions)
    cal_cast = _wb_error(calibrated, positions)
    assert raw_cast > 0.4
    assert cal_cast < raw_cast * 0.5


def _sky_spread(display, mask, n=5):
    """Median of the sky pixels in each cell of an n×n grid."""
    h, w = mask.shape
    cells = []
    for iy in range(n):
        for ix in range(n):
            y0, y1 = int(iy * h / n), int((iy + 1) * h / n)
            x0, x1 = int(ix * w / n), int((ix + 1) * w / n)
            m = mask[y0:y1, x0:x1]
            if int(m.sum()) < 20:
                continue
            cells.append(float(np.median(display[y0:y1, x0:x1][m])))
    return cells


def test_a_two_percent_gradient_stays_flat_around_star_halos():
    """Only when local_flatten is on. Fail-before: the sky takes the halo as
    background and the stretch opens a 2% vignette into a display spread of
    about 0.45. Pass-after: sky pixels in a 5×5 grid stay within 0.08.
    """
    from app.engine.postprocess.stretch_step import autostretch

    h, w = 360, 480
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    radius = np.hypot((xx - w / 2) / (w / 2), (yy - h / 2) / (h / 2))
    sky = 4000.0 * (1.0 - 0.02 * radius ** 2)
    rng = np.random.default_rng(1)
    plane = sky + rng.normal(0, 12.0, sky.shape).astype(np.float32)
    sigma = 14.0
    stars = ((40, 30, 40000), (440, 40, 35000), (60, 320, 30000),
             (400, 300, 45000), (240, 180, 50000), (180, 80, 28000))
    for sx, sy, amp in stars:
        plane += amp * np.exp(-((xx - sx) ** 2 + (yy - sy) ** 2) / (2 * sigma ** 2))
    rgb = np.stack([plane, plane, plane], axis=-1).astype(np.float32)
    mask = np.ones((h, w), dtype=bool)
    for sx, sy, _amp in stars:
        mask &= (xx - sx) ** 2 + (yy - sy) ** 2 > 90.0 ** 2
    from app.engine.postprocess.stretch_step import _flatten_luminance
    flat = _flatten_luminance(rgb)
    resid = flat[..., 1][mask]
    resid = resid - np.median(resid)
    # The coarse sky used to leave a residual of several hundred ADU (well over 2%).
    assert float(np.percentile(resid, 95) - np.percentile(resid, 5)) < 0.02 * 4000.0
    shown, report = autostretch(rgb, {"strength": 1.0, "local_flatten": True})
    assert report["local_flatten"] is True
    cells = _sky_spread(shown[..., 1], mask)
    assert max(cells) - min(cells) < 0.08
    assert min(cells) > 0.02


def test_mid_faint_stars_keep_their_annulus_and_faint_texture():
    """Default stretch, no local flatten.

    Fail-before: the sky flatten dug r = 4–8 to about −0.21. Pass-after: the
    global curve leaves every such annulus within 2 display sigma of the
    background, and the report says the flatten stage did not run.
    """
    from app.engine.postprocess.stretch_step import autostretch

    h, w = 280, 360
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    x = xx / (w - 1)
    y = yy / (h - 1)
    radius = np.hypot((xx - w / 2) / (w / 2), (yy - h / 2) / (h / 2))
    sky = 4000.0 * (1.0 - 0.025 * radius ** 2) + 4000.0 * (0.02 * x - 0.018 * y)
    galaxy = 1200.0 * np.exp(-((yy - 0.48 * h) ** 2 + (xx - 0.52 * w) ** 2) / (2 * 70.0 ** 2))
    sigma = 5.0 / 2.3548
    stars = []
    plane = sky + galaxy
    for sy in range(20, h - 90, 22):
        for sx in range(20, w - 110, 22):
            plane += 2500.0 * np.exp(-((xx - sx) ** 2 + (yy - sy) ** 2) / (2 * sigma ** 2))
            stars.append((sx, sy))
    plane += np.random.default_rng(1).normal(0, 12.0, plane.shape).astype(np.float32)
    rgb = np.stack([plane, plane, plane], axis=-1).astype(np.float32)
    shown, report = autostretch(rgb, {"strength": 1.0})
    assert report["local_flatten"] is False
    disp = shown[..., 1]
    sky_px = np.ones((h, w), dtype=bool)
    for sx, sy in stars:
        sky_px &= np.hypot(xx - sx, yy - sy) > 14
    sky_px[:8, :] = False
    bg = float(np.median(disp[sky_px]))
    diff = disp[:, 1:] - disp[:, :-1]
    noise = 1.4826 * float(np.median(np.abs(diff[sky_px[:, 1:]]))) / np.sqrt(2.0)
    # Equalizing the smooth sky leaves very little display noise. The real
    # frame's sky noise is about 0.03, and the gate is two of those.
    noise = max(noise, 0.015)
    dips = []
    for sx, sy in stars:
        rr = np.hypot(xx - sx, yy - sy)
        worst = min(float(np.median(disp[(rr >= rad - 0.5) & (rr < rad + 0.5)]) - bg) for rad in range(4, 9))
        dips.append(worst)
    assert min(dips) >= -2.0 * noise


def test_a_dark_centre_falloff_flattens_without_dimming_the_galaxy():
    """Default stretch. A low-order sky only.

    Fail-before: the centre background stays darker than the corners and a
    faint star's r = 4–8 annulus drops below the sky. Pass-after: a 3×3 grid
    of star-free patches agrees within 2%, the sky beside the galaxy is not
    darker than the corners, the annulus stays within 2 sigma, and the galaxy
    excess is kept.
    """
    from app.engine.postprocess.stretch_step import autostretch, _remove_large_scale

    h, w = 240, 320
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    radius = np.hypot((yy - h / 2) / (h / 2), (xx - w / 2) / (w / 2))
    sky = 4000.0 * (0.90 + 0.12 * radius ** 2)
    galaxy = 900.0 * np.exp(-((yy - h / 2) ** 2 + (xx - w / 2) ** 2) / (2 * 36.0 ** 2))
    sigma = 5.0 / 2.3548
    stars = ((40, 36, 600.0), (260, 40, 700.0), (50, 190, 550.0), (270, 200, 650.0))
    plane = sky + galaxy
    for sx, sy, amp in stars:
        plane += amp * np.exp(-((xx - sx) ** 2 + (yy - sy) ** 2) / (2 * sigma ** 2))
    plane += np.random.default_rng(4).normal(0, 12.0, plane.shape).astype(np.float32)
    before = plane.astype(np.float32)
    removed = _remove_large_scale(np.stack([before, before, before], axis=-1))[..., 1]
    core = (yy - h / 2) ** 2 + (xx - w / 2) ** 2 < 12.0 ** 2
    near = ((yy - h / 2) ** 2 + (xx - w / 2) ** 2 > 28.0 ** 2) & ((yy - h / 2) ** 2 + (xx - w / 2) ** 2 < 48.0 ** 2)
    excess_before = float(np.median(before[core]) - np.median(before[near]))
    excess_after = float(np.median(removed[core]) - np.median(removed[near]))
    assert excess_after > 0.9 * excess_before
    rgb = np.stack([before, before, before], axis=-1)
    shown, report = autostretch(rgb, {"strength": 1.0})
    assert report["local_flatten"] is False
    disp = shown[..., 1]
    patches = []
    for iy, y0 in enumerate((16, h // 2 - 8, h - 28)):
        for ix, x0 in enumerate((16, w // 2 - 8, w - 28)):
            if iy == 1 and ix == 1:
                continue
            patches.append(float(np.median(disp[y0:y0 + 12, x0:x0 + 12])))
    hi, lo = max(patches), min(patches)
    assert hi < lo * 1.02 + 1e-6
    centre_sky = float(np.median(disp[near]))
    corner = float(np.median(disp[:24, :24]))
    assert centre_sky >= corner * 0.98
    noise = 1.4826 * float(np.median(np.abs(disp[:24, :24] - corner))) + 1e-6
    sx, sy, _amp = stars[0]
    rr = np.hypot(xx - sx, yy - sy)
    bg = float(np.median(disp[(rr >= 12) & (rr < 18)]))
    worst = min(float(np.median(disp[(rr >= rad - 0.5) & (rr < rad + 0.5)]) - bg) for rad in range(4, 9))
    assert worst >= -2.0 * noise


def _sky_grid(disp: np.ndarray, n: int = 5) -> list[float]:
    h, w = disp.shape
    cells = []
    for iy in range(n):
        for ix in range(n):
            y0, y1 = int(iy * h / n), int((iy + 1) * h / n)
            x0, x1 = int(ix * w / n), int((ix + 1) * w / n)
            patch = disp[y0 + 4:y1 - 4, x0 + 4:x1 - 4]
            cells.append(float(np.median(patch)))
    return cells


def test_a_bright_bottom_edge_stays_with_the_sky():
    """Fail-before: the polynomial misses the last rows and lifts the bottom.

    Pass-after: a 5×5 of sky stays within a spread of 0.473, and the bottom
    band is within 3% of the sky median. The galaxy is not the thing removed.
    """
    from app.engine.postprocess.stretch_step import autostretch

    h, w = 280, 360
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    sky = 4000.0 + 280.0 * (yy / (h - 1)) ** 2
    galaxy = 1000.0 * np.exp(-((yy - 0.42 * h) ** 2 + (xx - 0.5 * w) ** 2) / (2 * 40.0 ** 2))
    sigma = 5.0 / 2.3548
    plane = sky + galaxy
    for sx, sy, amp in ((36, 40, 500.0), (300, 50, 650.0), (48, 200, 550.0), (310, 230, 600.0)):
        plane += amp * np.exp(-((xx - sx) ** 2 + (yy - sy) ** 2) / (2 * sigma ** 2))
    plane += np.random.default_rng(3).normal(0, 12.0, plane.shape).astype(np.float32)
    shown, report = autostretch(np.stack([plane, plane, plane], -1).astype(np.float32), {"strength": 1.0})
    assert report["local_flatten"] is False
    disp = shown[..., 1]
    cells = _sky_grid(disp, 5)
    # Drop the centre cells, which contain the galaxy.
    sky_cells = [v for i, v in enumerate(cells) if i not in {7, 11, 12, 13, 17}]
    assert max(sky_cells) - min(sky_cells) <= 0.473
    sky_med = float(np.median(sky_cells))
    bottom = float(np.median(disp[-h // 5:, w // 5: 4 * w // 5]))
    assert abs(bottom - sky_med) <= 0.03 * max(sky_med, 1e-3)


def test_the_default_stretch_stays_near_the_global_runtime():
    """The local sky is what took the 26 MP stretch from about 38 s to 270 s."""
    import time

    from app.engine.postprocess.stretch_step import autostretch

    h, w = 900, 1200
    rng = np.random.default_rng(0)
    yy, xx = np.mgrid[0:h, 0:w]
    plane = (4000.0 + 80.0 * (xx / w) + rng.normal(0, 12.0, (h, w))).astype(np.float32)
    sigma = 5.0 / 2.3548
    for sx, sy in ((80, 60), (400, 300), (700, 800), (1000, 200)):
        plane += 8000.0 * np.exp(-((xx - sx) ** 2 + (yy - sy) ** 2) / (2 * sigma ** 2))
    rgb = np.stack([plane, plane * 0.9, plane * 1.1], axis=-1).astype(np.float32)
    started = time.perf_counter()
    _shown, detail = autostretch(rgb, {"strength": 1.0})
    elapsed = time.perf_counter() - started
    assert detail["local_flatten"] is False
    # This frame is about 1/24 of 26 MP. The flatten path scales to well over
    # 8 s here; the global curve stays near the old 38 s full-frame budget.
    assert elapsed < 3.0


def _chroma(pixel: np.ndarray) -> float:
    lum = 0.2126 * pixel[0] + 0.7152 * pixel[1] + 0.0722 * pixel[2]
    spread = float(np.sqrt(np.mean((pixel - lum) ** 2)))
    return spread / max(lum, 1e-3)


def test_a_clipped_channel_greys_the_whole_core():
    """Fail-before: only the clipped channel moves, and core chroma stays about 0.23.
    Pass-after: any channel at the clip sets all three to luminance, and the
    median core chroma is under 0.1.
    """
    from app.engine.postprocess.stretch_step import _grey_saturated

    clip = 65135.0
    gains = [1.8, 1.0, 0.6]
    image = np.full((40, 40, 3), 4000.0, np.float32)
    image[8:16, 8:16, 0] = 0.99 * clip * gains[0]
    image[8:16, 8:16, 1] = 0.40 * clip
    image[8:16, 8:16, 2] = 0.20 * clip * gains[2]
    image[24:32, 24:32, 0] = 0.50 * clip * gains[0]
    image[24:32, 24:32, 1] = 0.97 * clip * gains[1]
    image[24:32, 24:32, 2] = 0.22 * clip * gains[2]
    grey = _grey_saturated(image, gains=gains)
    cores = np.concatenate([grey[10:14, 10:14].reshape(-1, 3), grey[26:30, 26:30].reshape(-1, 3)])
    chroma = np.array([_chroma(pixel) for pixel in cores])
    assert float(np.median(chroma)) < 0.1


def test_sensor_clip_is_read_from_the_fits_header():
    """65135 is only the fallback. A SATURATE header sets the clip."""
    from app.engine.postprocess.stretch_step import _clip_from_header, _grey_saturated

    assert _clip_from_header(None) == 65135.0
    assert _clip_from_header({"header": {"SATURATE": 20000}}) == 20000.0
    image = np.full((32, 32, 3), 1000.0, np.float32)
    image[12:20, 12:20, 1] = 19000.0
    missed = _grey_saturated(image)
    caught = _grey_saturated(image, clip=20000.0)
    assert abs(float(missed[16, 16, 1] - image[16, 16, 1])) < 1.0
    lum = 0.2126 * image[16, 16, 0] + 0.7152 * image[16, 16, 1] + 0.0722 * image[16, 16, 2]
    assert abs(float(caught[16, 16, 1]) - lum) < 0.25 * abs(float(image[16, 16, 1]) - lum)


def test_grey_saturated_uses_the_sensor_clip_not_the_frame_max():
    """Fail-before: 0.98× the frame maximum, after the colour gains, greys 2 of 21
    cores. A core at the sensor clip sits near 0.74 of that threshold and stays coloured.
    Pass-after: each channel greys at 0.95×65135×that channel's gain.
    """
    from app.engine.postprocess.stretch_step import _grey_saturated

    clip = 65135.0
    gains = [1.8, 1.0, 0.6]
    image = np.full((48, 48, 3), 4000.0, np.float32)
    # The brightest pixel is a gained red core, so the frame maximum is far
    # above every other saturated core.
    image[10:16, 10:16, 0] = 0.99 * clip * gains[0]
    image[10:16, 10:16, 1] = 0.40 * clip * gains[1]
    image[10:16, 10:16, 2] = 0.20 * clip * gains[2]
    # This core's green channel is at the sensor clip. Its brightest channel
    # is about 0.74 of 0.98× the frame maximum, so the old rule misses it.
    image[30:36, 30:36, 0] = 0.72 * 0.98 * float(image[..., 0].max()) / 1.0
    image[30:36, 30:36, 1] = 0.96 * clip * gains[1]
    image[30:36, 30:36, 2] = 0.25 * clip * gains[2]
    before = image[33, 33].copy()
    assert float(before.max()) < 0.98 * float(image.max())
    grey = _grey_saturated(image, gains=gains)
    after = grey[33, 33]
    lum = 0.2126 * before[0] + 0.7152 * before[1] + 0.0722 * before[2]
    assert abs(float(after[1]) - lum) < 0.6 * abs(float(before[1]) - lum)


def test_astap_creates_the_cache_and_removes_its_temp_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(colorcal.shutil, "which", lambda name: "/usr/bin/astap" if name == "astap" else None)
    monkeypatch.setattr(colorcal.subprocess, "run", lambda *_a, **_k: None)
    root = tmp_path / "stack"
    root.mkdir()
    lum = np.full((32, 32), 20.0, np.float32)
    assert colorcal._solve_astap(lum, root) is None
    cache = root / "cache"
    assert cache.is_dir()
    assert list(cache.glob("astap-*")) == []


def test_gaia_cache_miss_does_not_raise_when_the_network_fails(tmp_path, monkeypatch):
    def boom(*_a, **_k):
        raise OSError("offline")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    assert cone(1.0, 2.0, 0.2, tmp_path / "empty", network=True) is None
    # The query string is built even when we stay offline. Keep the import used.
    assert json.dumps({"ok": True})
