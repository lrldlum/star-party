"""Shared synthetic rigs for the engine tests."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from app.engine import synth

SKY = synth.make_sky(seed=7)


def justin_rig(**kw) -> synth.Rig:
    """ZWO ASI2600MC Pro Duo (3.76 um, RGGB) on a 600 mm Newtonian: 1.29"/px."""
    base = dict(name="justin", width=400, height=300, scale=1.29, seed=11)
    base.update(kw)
    return synth.Rig(**base)


def friend_rig(**kw) -> synth.Rig:
    """Different scope and camera: 80 mm f/5 refractor + ASI533MC, rotated 37 deg, mirror-flipped."""
    base = dict(name="friend", width=320, height=260, scale=1.94, rotation_deg=37.0, flip=True, focallen=400.0,
                instrument="ZWO ASI533MC Pro", telescope="80mm refractor", seed=22, response=(0.8, 1.0, 0.7),
                aperture_factor=0.45, fwhm_arcsec=3.6)
    base.update(kw)
    return synth.Rig(**base)


def write_lights(folder: Path, rig: synth.Rig, n: int, exptime: float = 60.0, start: int = 0,
                 satellite_at: int | None = None, trailed_at: int | None = None, prefix: str | None = None) -> list[Path]:
    paths = []
    rng = np.random.default_rng(rig.seed)
    for i in range(start, start + n):
        dither = tuple(rng.uniform(-12, 12, 2))
        data = synth.make_light(SKY, rig, exptime, dither, index=i, satellite=(i == satellite_at),
                                trail_px=12.0 if i == trailed_at else 0.0)
        paths.append(synth.write_asiair_fits(folder / f"{prefix or rig.name}_Light_{i:04d}.fits", data, rig,
                                             exptime=exptime, sky=SKY, index=i))
    return paths


def write_calibration(folder: Path, rig: synth.Rig, exptime: float = 60.0, n: int = 5) -> dict:
    out = {"bias": [], "darks": [], "flats": []}
    for i in range(n):
        out["bias"].append(synth.write_asiair_fits(folder / f"bias_{i}.fits", synth.make_bias(rig, i), rig, "Bias", 0.0))
        out["darks"].append(synth.write_asiair_fits(folder / f"dark_{i}.fits", synth.make_dark(rig, exptime, i), rig, "Dark", exptime))
        out["flats"].append(synth.write_asiair_fits(folder / f"flat_{i}.fits", synth.make_flat(rig, index=i), rig, "Flat", 1.0))
    return out


def background_noise(image: np.ndarray, box=None) -> float:
    """Pixel noise of the sky: high-pass (minus a 9x9 median) so gradients and
    vignetting do not count, measured on the fainter 60% of pixels (no stars)."""
    from scipy.ndimage import median_filter

    lum = image.mean(axis=2) if image.ndim == 3 else image
    if box:
        y0, y1, x0, x1 = box
        lum = lum[y0:y1, x0:x1]
    lum = np.asarray(lum, np.float64)
    ok = np.isfinite(lum)
    filled = np.where(ok, lum, np.nanmedian(lum))
    hp = filled - median_filter(filled, size=9)
    sky = ok & (filled <= np.percentile(filled[ok], 60))
    v = hp[sky]
    return float(1.4826 * np.median(np.abs(v - np.median(v))))
