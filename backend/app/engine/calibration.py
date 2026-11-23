"""Master bias / dark / flat building and light calibration (CFA-aware)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .preempt import check as preempt_check
from .integrate import nanmedian0
from astropy.io import fits

from .fitsio import load_fits


class CalibrationError(ValueError):
    pass


def _combine_cube(cube: np.ndarray, kappa: float, iterations: int) -> np.ndarray:
    if cube.shape[0] < 3:
        return np.median(cube, axis=0).astype(np.float32)
    data = cube.copy()
    for _ in range(iterations):
        center = nanmedian0(data)
        sigma = 1.4826 * nanmedian0(np.abs(data - center))
        sigma = np.maximum(sigma, 1e-6)
        out = np.abs(data - center) > kappa * sigma
        if not out.any():
            break
        data = np.where(out, np.nan, data)
    result = np.nanmean(data, axis=0)
    fallback = np.median(cube, axis=0)
    return np.where(np.isfinite(result), result, fallback).astype(np.float32)


COMBINE_STRIP_PIXELS = 2_000_000  # pixels per strip: bounds the temporaries (a 26 MP x 15-frame cube was ~4 GB)


def combine(frames: list[np.ndarray], kappa: float = 3.0, iterations: int = 3) -> np.ndarray:
    """Sigma-clipped mean of a frame list (median for <3 frames).

    Per-pixel along the frame axis, so it is computed in row strips: same result as one big cube, a fraction of
    the memory (the api was OOM-killed rebuilding 26 MP masters)."""
    if not frames:
        raise CalibrationError("no frames to combine")
    shape = frames[0].shape
    for f in frames:
        if f.shape != shape:
            raise CalibrationError(f"calibration frames differ in size: {f.shape} vs {shape}")
    if len(shape) == 0:
        return _combine_cube(np.stack([np.asarray(f, dtype=np.float32) for f in frames], axis=0), kappa, iterations)
    per_row = int(np.prod(shape[1:])) if len(shape) > 1 else 1
    step = max(1, COMBINE_STRIP_PIXELS // max(1, per_row))
    result = np.empty(shape, dtype=np.float32)
    for y0 in range(0, shape[0], step):
        preempt_check()  # a master rebuild gives way to a waiting light between strips
        cube = np.stack([np.asarray(f[y0:y0 + step], dtype=np.float32) for f in frames], axis=0)
        result[y0:y0 + step] = _combine_cube(cube, kappa, iterations)
    return result


def _load_all(paths) -> tuple[list[np.ndarray], list[float]]:
    images, exps = [], []
    for p in paths:
        preempt_check()  # a master rebuild reads 5-50 x 52 MB frames: give way between them too
        if isinstance(p, np.ndarray):
            images.append(p.astype(np.float32))
            exps.append(0.0)
            continue
        data, _, info = load_fits(p)
        if data.ndim != 2:
            raise CalibrationError("calibration frames must be raw (un-debayered) 2-D frames")
        images.append(data)
        exps.append(info.exptime)
    return images, exps


@dataclass
class CalibrationSet:
    """One rig's calibration masters. All optional."""

    bias: np.ndarray | None = None
    dark: np.ndarray | None = None
    dark_exptime: float = 0.0
    dark_includes_bias: bool = True
    flat: np.ndarray | None = None  # normalized to median 1 (per CFA cell if cfa_equalize)
    hot_pixels: np.ndarray | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return self.bias is None and self.dark is None and self.flat is None

    def describe(self) -> dict:
        return {
            "bias": self.bias is not None,
            "dark": self.dark is not None,
            "dark_exptime": self.dark_exptime,
            "flat": self.flat is not None,
            "hot_pixels": int(self.hot_pixels.sum()) if self.hot_pixels is not None else 0,
            "notes": list(self.notes),
        }

    # ---- building ---------------------------------------------------------
    @classmethod
    def build(
        cls,
        bias=None,
        darks=None,
        flats=None,
        dark_flats=None,
        bayer: bool = True,
        hot_sigma: float = 8.0,
        bias_master: np.ndarray | None = None,
    ) -> "CalibrationSet":
        cal = cls()
        if bias:
            images, _ = _load_all(bias)
            cal.bias = combine(images)
            cal.notes.append(f"master bias from {len(images)} frames")
        elif bias_master is not None:  # a saved master bias (QA 263bb4b P2-2a): darks' hot pixels and flats use it
            cal.bias = np.asarray(bias_master, dtype=np.float32)
        if darks:
            images, exps = _load_all(darks)
            cal.dark = combine(images)
            cal.dark_exptime = float(np.median(exps)) if exps else 0.0
            cal.notes.append(f"master dark from {len(images)} frames ({cal.dark_exptime:g}s)")
            cal.hot_pixels = hot_pixel_map(cal.dark, cal.bias, hot_sigma)
        if flats:
            images, _ = _load_all(flats)
            flat = combine(images)
            if dark_flats:
                df, _ = _load_all(dark_flats)
                flat = flat - combine(df)
                cal.notes.append("flat dark-subtracted with flat-darks")
            elif cal.bias is not None:
                flat = flat - cal.bias
                cal.notes.append("flat bias-subtracted")
            cal.flat = normalize_flat(flat, bayer=bayer)
            cal.notes.append(f"master flat from {len(images)} frames")
        return cal

    # ---- applying ---------------------------------------------------------
    def apply(self, light: np.ndarray, exptime: float = 0.0, bayer: bool = True) -> np.ndarray:
        if self.empty:
            return np.asarray(light, dtype=np.float32)
        data = np.asarray(light, dtype=np.float32).copy()
        for name, master in (("bias", self.bias), ("dark", self.dark), ("flat", self.flat)):
            if master is not None and master.shape != data.shape:
                raise CalibrationError(f"master {name} is {master.shape}, light is {data.shape}")
        if self.dark is not None:
            dark = self.dark
            if self.bias is not None and self.dark_exptime > 0 and exptime > 0 and abs(exptime - self.dark_exptime) > 1e-3:
                # Scale thermal signal only.
                dark = self.bias + (self.dark - self.bias) * (exptime / self.dark_exptime)
            data -= dark
        elif self.bias is not None:
            data -= self.bias
        if self.flat is not None:
            data /= np.maximum(self.flat, 1e-3)
        if self.hot_pixels is not None and self.hot_pixels.any():
            data = fix_pixels(data, self.hot_pixels, step=2 if bayer else 1)
        return data


def normalize_flat(flat: np.ndarray, bayer: bool = True) -> np.ndarray:
    """Normalize a master flat to unit median.

    For CFA data the four Bayer cells are normalized to one common median so the
    flat corrects vignetting and dust without changing the white balance of the
    light (the color calibration step handles balance).
    """
    flat = np.asarray(flat, dtype=np.float32)
    level = float(np.nanmedian(flat))
    if not np.isfinite(level) or level <= 0:
        raise CalibrationError("master flat has no signal")
    out = flat / level
    if bayer:
        # Remove the flat panel's own color: equalize each CFA cell to median 1.
        for r in range(2):
            for c in range(2):
                cell = out[r::2, c::2]
                m = float(np.nanmedian(cell))
                if m > 0:
                    out[r::2, c::2] = cell / m
    return np.where(np.isfinite(out) & (out > 0.05), out, 1.0).astype(np.float32)


def hot_pixel_map(dark: np.ndarray, bias: np.ndarray | None, sigma: float = 8.0) -> np.ndarray:
    thermal = dark - bias if bias is not None else dark - np.median(dark)
    med = float(np.median(thermal))
    mad = float(np.median(np.abs(thermal - med))) * 1.4826
    mad = max(mad, 1e-3)
    return (thermal - med) > sigma * mad


def fix_pixels(data: np.ndarray, mask: np.ndarray, step: int = 2) -> np.ndarray:
    """Replace masked pixels with the median of same-color neighbours."""
    out = data.copy()
    ys, xs = np.nonzero(mask)
    h, w = data.shape
    for y, x in zip(ys, xs):
        vals = []
        for dy in (-step, 0, step):
            for dx in (-step, 0, step):
                if dy == 0 and dx == 0:
                    continue
                yy, xx = y + dy, x + dx
                if 0 <= yy < h and 0 <= xx < w and not mask[yy, xx]:
                    vals.append(data[yy, xx])
        if vals:
            out[y, x] = float(np.median(vals))
    return out


def save_master(path: str | Path, image: np.ndarray, kind: str, exptime: float = 0.0) -> None:
    header = fits.Header()
    header["IMAGETYP"] = f"Master {kind}"
    header["EXPTIME"] = float(exptime)
    header["CREATOR"] = "StackTogether"
    fits.writeto(path, np.asarray(image, dtype=np.float32), header, overwrite=True)


def _median_filter_par(img: np.ndarray, footprint: np.ndarray, parts: int = 4) -> np.ndarray:
    """scipy median_filter(img, footprint, mode="mirror") in row strips on threads (ndimage releases the GIL).
    Each strip carries a halo of the footprint radius, so the result is identical to one call."""
    from concurrent.futures import ThreadPoolExecutor
    from scipy.ndimage import median_filter

    h = img.shape[0]
    halo = footprint.shape[0] // 2
    if h < 64 * parts:
        return median_filter(img, footprint=footprint, mode="mirror")
    bounds = [(h * i // parts, h * (i + 1) // parts) for i in range(parts)]
    out = np.empty_like(img)

    def run(b):
        r0, r1 = b
        a0, a1 = max(0, r0 - halo), min(h, r1 + halo)
        # Mirror at real image edges; inner strip edges see real rows through the halo.
        res = median_filter(img[a0:a1], footprint=footprint, mode="mirror")
        out[r0:r1] = res[r0 - a0:r0 - a0 + (r1 - r0)]

    with ThreadPoolExecutor(max_workers=parts) as pool:
        list(pool.map(run, bounds))
    return out


def _same_colour_median_at(data: np.ndarray, bad: np.ndarray, step: int) -> np.ndarray:
    """At each bad pixel, what median_filter(data, footprint=<8 same-colour neighbours>, mode="mirror") gives,
    computed only there (rank 4 of 8 sorted, like scipy) instead of over all 26 MP."""
    ys, xs = np.nonzero(bad)
    h, w = data.shape

    def mirror(i, n):
        i = np.where(i < 0, -i, i)
        return np.where(i >= n, 2 * (n - 1) - i, i)

    vals = [data[mirror(ys + dy, h), mirror(xs + dx, w)]
            for dy in (-step, 0, step) for dx in (-step, 0, step) if dy or dx]
    return np.sort(np.stack(vals, axis=1), axis=1)[:, len(vals) // 2]


def cosmetic_correct(raw: np.ndarray, cfa: bool = True, sigma: float = 6.0) -> tuple[np.ndarray, int]:
    """Remove isolated hot/cold pixels (no dark needed), like Siril's cosmetic correction.

    A pixel is hot when it stands far above the median of its 8 immediate
    neighbours *and* those neighbours are not themselves lit (a star, even an
    undersampled one, lights its neighbours; a hot pixel does not). It is
    replaced by the median of its same-colour neighbours (2 px away on a CFA).
    """
    from scipy.ndimage import median_filter

    data = np.asarray(raw, dtype=np.float32)
    # Equalize the four CFA cells so sky colour does not look like pixel-to-pixel structure.
    eq = data.copy()
    if cfa:
        for r in range(2):
            for c in range(2):
                m = float(np.median(eq[r::2, c::2]))
                if m > 0:
                    eq[r::2, c::2] /= m
    else:
        m = float(np.median(eq))
        if m > 0:
            eq /= m
    ring = np.ones((3, 3), bool)
    ring[1, 1] = False
    med8 = _median_filter_par(eq, ring)
    excess = eq - med8
    spread = 1.4826 * float(np.median(np.abs(excess - np.median(excess))))
    spread = max(spread, 1e-6)
    level = float(np.median(eq))
    lit = med8 - level
    hot = (excess > sigma * spread) & (lit < 0.15 * excess)
    cold = excess < -sigma * 2 * spread
    bad = hot | cold
    n = int(bad.sum())
    if n == 0:
        return data, 0
    step = 2 if cfa else 1
    out = data.copy()
    out[bad] = _same_colour_median_at(data, bad, step)
    return out, n
