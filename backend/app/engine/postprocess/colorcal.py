"""Photometric colour calibration, in the spirit of SPCC.

Plate-solve with the same solve-field path the field pipeline already uses, or
with ASTAP when that program is already installed. Match stars to Gaia DR3
BP/RP, keep the G2V-like ones (BP-RP near the Sun), and fit a gain per channel
so those stars come out neutral. Then pull the background channels together.

If the solve or the catalog is missing, fall back to the average colour of the
unsaturated stars in the frame. The input array is not written.

Licenses. No new package is imported. solve-field is the astrometry.net program
this repo already shells out to (GPL-2.0-or-later for that program). We do not
copy its source. ASTAP, by Han Kleijn, is freeware for any use
(https://www.hnsky.org/astap.htm). We do not ship it. We only run the binary
when it is already on PATH. Gaia DR3 is ESA public data.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import numpy as np

from ..stars import detect_stars

G2V_BP_RP = 0.82
G2V_HALF = 0.12


def photometric_color(image: np.ndarray, step: dict | None = None, context: dict | None = None):
    step = step or {}
    context = context or {}
    strength = float(step.get("strength", 1.0))
    rgb = _as_rgb(image)
    mono = np.asarray(image).ndim == 2
    if strength <= 0:
        return (rgb[..., 0] if mono else rgb), {"skipped": True, "source": "none", "gains": [1, 1, 1]}
    wcs = context.get("wcs")
    catalog = context.get("catalog")
    if wcs is None and context.get("solve"):
        wcs = solve_frame(rgb.mean(axis=2), context)
    if wcs is not None and catalog is None:
        catalog = _catalog_for(wcs, rgb.shape[:2], context)
    gains = None
    source = None
    matched = 0
    if wcs is not None and catalog:
        gains, matched = _gains_from_gaia(rgb, wcs, catalog)
        if gains is not None:
            source = "gaia-g2v"
    if gains is None:
        gains, source = star_white_balance(rgb)
        matched = 0
    out = _apply(rgb, gains, strength)
    applied = 1.0 + float(strength) * (np.asarray(gains, dtype=np.float64) - 1.0)
    context["color_gains"] = [float(g) for g in applied]
    detail = {"source": source, "gains": [float(g) for g in gains], "matched": int(matched), "strength": strength}
    if mono:
        return out[..., 0], detail
    return out, detail


def star_white_balance(rgb: np.ndarray) -> tuple[list[float], str]:
    """Median star colour, background subtracted. The no-solve fallback."""
    lum = np.asarray(rgb.mean(axis=2), dtype=np.float32)
    try:
        stars = detect_stars(lum, max_stars=80)
    except Exception:
        return [1.0, 1.0, 1.0], "none"
    fluxes = []
    for x, y in zip(stars.x, stars.y):
        flux = _aperture(rgb, float(x), float(y))
        if flux is not None:
            fluxes.append(flux)
    if len(fluxes) < 5:
        return [1.0, 1.0, 1.0], "none"
    return _gains_from_fluxes(np.asarray(fluxes)), "star-average"


def solve_frame(luminance: np.ndarray, context: dict):
    """Return a WCS, or None. A failed real solve is remembered so Live View does not retry it."""
    root = Path(context["root"]) if context.get("root") else None
    cached = _load_cached_wcs(root)
    if cached is not None:
        return cached
    if root is not None and (root / "cache" / "postprocess_solve_failed").is_file():
        return None
    header = context.get("header")
    if header is not None:
        solved = _from_header(header, luminance.shape)
        if solved is not None:
            _store_wcs(root, solved)
            return solved
    attempted = False
    config = _astrometry_config(context.get("solve_config"))
    if config is not None and shutil.which("solve-field"):
        attempted = True
        solved = _solve_field(luminance, config, context)
        if solved is not None:
            _store_wcs(root, solved)
            return solved
    if shutil.which("astap"):
        attempted = True
        solved = _solve_astap(luminance, root)
        if solved is not None:
            _store_wcs(root, solved)
            return solved
    if attempted and root is not None:
        fail = root / "cache" / "postprocess_solve_failed"
        fail.parent.mkdir(parents=True, exist_ok=True)
        fail.write_text("failed\n", encoding="utf-8")
    return None


def _as_rgb(src: np.ndarray) -> np.ndarray:
    arr = np.asarray(src)
    if arr.ndim == 2:
        return np.repeat(np.asarray(arr, dtype=np.float32)[..., None], 3, axis=2)
    return np.array(arr[..., :3], dtype=np.float32, copy=True)


def _catalog_for(wcs, shape, context: dict):
    center = _field_center(wcs, shape)
    if center is None:
        return None
    ra, dec, radius = center
    cache = context.get("cache_dir")
    if not cache:
        return None
    from .gaia import cone
    return cone(ra, dec, radius, Path(cache), network=bool(context.get("network", False)))


def _field_center(wcs, shape):
    h, w = shape
    if not hasattr(wcs, "pixel_to_world_values"):
        return None
    try:
        ra, dec = wcs.pixel_to_world_values((w - 1) / 2.0, (h - 1) / 2.0)
        ra0, dec0 = wcs.pixel_to_world_values(0.0, 0.0)
        ra1, dec1 = wcs.pixel_to_world_values(w - 1.0, h - 1.0)
    except Exception:
        return None
    radius = max(abs(float(ra1) - float(ra0)), abs(float(dec1) - float(dec0))) * 0.6
    radius = float(np.clip(radius, 0.05, 1.2))
    return float(ra), float(dec), radius


def _world_to_pixel(wcs, ra, dec):
    ra = np.asarray(ra, dtype=np.float64)
    dec = np.asarray(dec, dtype=np.float64)
    if hasattr(wcs, "world_to_pixel_values"):
        x, y = wcs.world_to_pixel_values(ra, dec)
        return np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
    if callable(wcs):
        x, y = wcs(ra, dec)
        return np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
    return None


def _gains_from_gaia(rgb, wcs, catalog) -> tuple[list[float] | None, int]:
    colours = np.asarray(catalog.get("bp_rp") if isinstance(catalog, dict) else [row["bp_rp"] for row in catalog], dtype=np.float64)
    ra = np.asarray(catalog.get("ra") if isinstance(catalog, dict) else [row["ra"] for row in catalog], dtype=np.float64)
    dec = np.asarray(catalog.get("dec") if isinstance(catalog, dict) else [row["dec"] for row in catalog], dtype=np.float64)
    keep = np.isfinite(colours) & (np.abs(colours - G2V_BP_RP) <= G2V_HALF)
    if int(keep.sum()) < 5:
        return None, 0
    pixels = _world_to_pixel(wcs, ra[keep], dec[keep])
    if pixels is None:
        return None, 0
    xs, ys = pixels
    h, w = rgb.shape[:2]
    fluxes = []
    for x, y in zip(xs, ys):
        if not (2 < x < w - 3 and 2 < y < h - 3):
            continue
        flux = _aperture(rgb, float(x), float(y))
        if flux is not None:
            fluxes.append(flux)
    if len(fluxes) < 5:
        return None, len(fluxes)
    return _gains_from_fluxes(np.asarray(fluxes)), len(fluxes)


def _gains_from_fluxes(fluxes: np.ndarray) -> list[float]:
    ratios = np.median(fluxes / fluxes[:, 1:2], axis=0)
    gains = 1.0 / np.clip(ratios, 1e-3, None)
    gains = gains / gains[1]
    return [float(g) for g in np.clip(gains, 0.2, 5.0)]


def _aperture(rgb: np.ndarray, x: float, y: float, radius: float = 3.0):
    h, w = rgb.shape[:2]
    reach = radius * 3.0
    x0, x1 = int(max(0, x - reach - 1)), int(min(w, x + reach + 2))
    y0, y1 = int(max(0, y - reach - 1)), int(min(h, y + reach + 2))
    if x1 - x0 < 5 or y1 - y0 < 5:
        return None
    yy, xx = np.mgrid[y0:y1, x0:x1]
    rr = np.hypot(xx - x, yy - y)
    ap = rr <= radius
    ann = (rr >= radius * 1.8) & (rr <= reach)
    if int(ap.sum()) < 5 or int(ann.sum()) < 8:
        return None
    patch = rgb[y0:y1, x0:x1]
    # A star whose aperture or sky annulus touches a missing pixel has no colour.
    if not np.isfinite(patch[ap]).all() or not np.isfinite(patch[ann]).all():
        return None
    # A flat-topped core is saturated and has no colour. A sharp peak is fine.
    peak = float(np.nanmax(patch[ap]))
    image_max = float(np.nanmax(rgb))
    if image_max > 0 and peak >= 0.98 * image_max:
        core = patch[ap]
        if float(np.mean(np.nanmax(core, axis=-1) > 0.95 * peak)) > 0.35:
            return None
    vals = []
    for c in range(3):
        sky = float(np.nanmedian(patch[..., c][ann]))
        if not np.isfinite(sky):
            return None
        flux = float(np.nansum(patch[..., c][ap] - sky))
        vals.append(flux)
    if min(vals) <= 0:
        return None
    return vals


def _sky(plane: np.ndarray) -> float:
    v = plane[np.isfinite(plane)]
    if v.size == 0:
        return 0.0
    med = float(np.median(v))
    mad = float(np.median(np.abs(v - med))) * 1.4826 + 1e-6
    bg = v[v < med + 2.0 * mad]
    return float(np.median(bg if bg.size else v))


def _apply(rgb: np.ndarray, gains, strength: float) -> np.ndarray:
    scale = np.asarray(gains, dtype=np.float32)
    scale = 1.0 + np.float32(strength) * (scale - 1.0)
    sky = np.array([_sky(rgb[..., c]) for c in range(3)], dtype=np.float32)
    out = (rgb - sky) * scale + sky
    sky2 = np.array([_sky(out[..., c]) for c in range(3)], dtype=np.float32)
    target = float(np.mean(sky2))
    out = out - np.float32(strength) * (sky2 - target)
    return out.astype(np.float32)


def _from_header(header, shape):
    try:
        from app.pipeline.platesolve import header_solution
        solved = header_solution(header, shape)
    except Exception:
        return None
    return None if solved is None else solved.wcs


def _astrometry_config(explicit):
    if explicit and Path(explicit).is_file():
        return Path(explicit)
    env = os.environ.get("ASTROMETRY_CONFIG")
    candidates = [env, "/etc/astrometry.cfg", str(Path.home() / ".astrometry.cfg")]
    for item in candidates:
        if item and Path(item).is_file():
            return Path(item)
    return None


def _solve_field(luminance, config: Path, context: dict):
    try:
        from app.pipeline.platesolve import solve_luminance
        solved = solve_luminance(
            np.asarray(luminance, dtype=np.float32),
            config=config,
            ra_hint=context.get("ra_hint"),
            dec_hint=context.get("dec_hint"),
            scale_hint=context.get("scale_hint"),
        )
    except Exception:
        return None
    return None if solved is None else solved.wcs


def _solve_astap(luminance, root: Path | None):
    """Run an already-installed ASTAP. We do not ship the program."""
    if not shutil.which("astap"):
        return None
    import tempfile
    from astropy.io import fits
    from app.pipeline.platesolve import wcs_from_text
    parent = None
    if root is not None:
        parent = root / "cache"
        parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="astap-", dir=str(parent) if parent else None))
    try:
        fits_path = directory / "field.fits"
        peak = float(np.nanpercentile(luminance, 99.5))
        scaled = np.clip(np.asarray(luminance) / max(peak, 1.0) * 50000.0, 0, 65535).astype(np.uint16)
        fits.writeto(fits_path, scaled, overwrite=True)
        try:
            subprocess.run(
                ["astap", "-f", str(fits_path), "-o", str(directory / "field")],
                capture_output=True, text=True, timeout=40, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        for candidate in (directory / "field.wcs", fits_path.with_suffix(".wcs")):
            if candidate.is_file():
                try:
                    return wcs_from_text(candidate.read_text(encoding="latin1", errors="replace"))
                except Exception:
                    return None
        return None
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def _load_cached_wcs(root: Path | None):
    if root is None:
        return None
    path = root / "cache" / "postprocess_wcs.txt"
    if not path.is_file():
        return None
    try:
        from app.pipeline.platesolve import wcs_from_text
        return wcs_from_text(path.read_text(encoding="latin1", errors="replace"))
    except Exception:
        return None


def _store_wcs(root: Path | None, wcs) -> None:
    if root is None or wcs is None:
        return
    try:
        text = wcs.to_header().tostring(sep="\n")
    except Exception:
        return
    cache = root / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    tmp = cache / "postprocess_wcs.txt.tmp"
    tmp.write_text(text, encoding="latin1", errors="replace")
    os.replace(tmp, cache / "postprocess_wcs.txt")
    (cache / "postprocess_solve_failed").unlink(missing_ok=True)
