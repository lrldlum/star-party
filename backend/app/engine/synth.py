"""Synthetic OSC star fields and calibration frames for tests and demos.

A "sky" is a list of stars and a small emission nebula on a tangent plane in
arcseconds. A ``Rig`` images that sky at its own plate scale, rotation, flip,
dither and size, through an RGGB (or other) Bayer filter with a green-heavy
response and a green/yellow light-polluted sky, the way a real ZWO OSC
camera behaves. Darks, bias and vignetted flats are generated to match.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from astropy.io import fits

from .debayer import mosaic


@dataclass
class Sky:
    x: np.ndarray  # arcsec
    y: np.ndarray
    flux: np.ndarray  # e-/s at reference response
    color: np.ndarray  # (N, 3) relative RGB
    nebula: list = field(default_factory=list)  # (x, y, sigma_arcsec, peak e-/s/arcsec2, rgb)
    ra: float = 83.82
    dec: float = -5.39


def make_sky(seed: int = 7, n_stars: int = 450, extent_arcsec: float = 1400.0) -> Sky:
    rng = np.random.default_rng(seed)
    x = rng.uniform(-extent_arcsec / 2, extent_arcsec / 2, n_stars)
    y = rng.uniform(-extent_arcsec / 2, extent_arcsec / 2, n_stars)
    flux = 40.0 * (rng.pareto(1.3, n_stars) + 1.0) ** 1.6
    flux = np.minimum(flux, 6e4)
    # Star colors: mostly white-ish, spread from blue to orange.
    t = rng.normal(0, 0.18, n_stars)
    color = np.column_stack([1 + t, np.ones(n_stars), 1 - t])
    color = np.clip(color, 0.4, 1.8)
    nebula = [
        (60.0, -40.0, 150.0, 1.6, (1.0, 0.25, 0.35)),  # H-alpha red
        (-80.0, 70.0, 90.0, 0.8, (0.35, 0.8, 1.0)),  # OIII teal
    ]
    return Sky(x, y, flux, color, nebula)


@dataclass
class Rig:
    name: str = "justin-600mm-2600mc"
    width: int = 480
    height: int = 360
    scale: float = 1.29  # arcsec/px (600 mm, 3.76 um)
    rotation_deg: float = 0.0
    flip: bool = False
    fwhm_arcsec: float = 3.2
    bayer: str = "RGGB"
    response: tuple = (0.72, 1.0, 0.62)  # QE x filter: green-heavy like IMX571 OSC
    sky_rate: float = 12.0  # e-/s/px at G
    sky_color: tuple = (0.95, 1.0, 0.55)  # light pollution: yellow-green
    gain: float = 1.0  # ADU / e-
    bias: float = 500.0
    read_noise: float = 3.0
    dark_rate: float = 0.02  # e-/s/px
    hot_fraction: float = 0.0005
    vignetting: float = 0.25
    amp_glow: float = 0.0  # e-/s at the glowing corner (ZWO-style amp glow; 0 = none). QA P3-F
    aperture_factor: float = 1.0  # light-gathering relative to Justin's
    focallen: float = 600.0
    xpixsz: float = 3.76
    instrument: str = "ZWO ASI2600MC Pro"
    telescope: str = "600mm Newtonian"
    seed: int = 1

    def pixel_to_sky(self, px, py, dx=0.0, dy=0.0):
        cx, cy = (self.width - 1) / 2, (self.height - 1) / 2
        u = (px - cx) * self.scale
        v = (py - cy) * self.scale
        if self.flip:
            u = -u
        th = np.radians(self.rotation_deg)
        sx = np.cos(th) * u - np.sin(th) * v + dx
        sy = np.sin(th) * u + np.cos(th) * v + dy
        return sx, sy

    def sky_to_pixel(self, sx, sy, dx=0.0, dy=0.0):
        th = np.radians(self.rotation_deg)
        a, b = sx - dx, sy - dy
        u = np.cos(th) * a + np.sin(th) * b
        v = -np.sin(th) * a + np.cos(th) * b
        if self.flip:
            u = -u
        cx, cy = (self.width - 1) / 2, (self.height - 1) / 2
        return u / self.scale + cx, v / self.scale + cy

    # -- fixed-pattern maps ---------------------------------------------------
    def hot_map(self) -> np.ndarray:
        rng = np.random.default_rng(self.seed + 1000)
        m = np.zeros((self.height, self.width), np.float32)
        n = int(self.hot_fraction * m.size)
        ys = rng.integers(0, self.height, n)
        xs = rng.integers(0, self.width, n)
        m[ys, xs] = rng.uniform(5, 60, n)  # e-/s
        return m

    def glow_map(self) -> np.ndarray:
        """Amp glow: e-/s per pixel, brightest at the top-right corner, falling off over ~1/4 of the width."""
        yy, xx = np.mgrid[0:self.height, 0:self.width].astype(np.float32)
        d = np.hypot(xx - (self.width - 1), yy) / (0.25 * self.width)
        return (self.amp_glow * np.exp(-d)).astype(np.float32)

    def flat_map(self) -> np.ndarray:
        yy, xx = np.mgrid[0:self.height, 0:self.width].astype(np.float32)
        cx, cy = (self.width - 1) / 2, (self.height - 1) / 2
        r2 = ((xx - cx) ** 2 + (yy - cy) ** 2) / (cx**2 + cy**2)
        flat = 1.0 - self.vignetting * r2
        # one dust donut
        d = np.hypot(xx - self.width * 0.3, yy - self.height * 0.65)
        flat *= 1.0 - 0.12 * np.exp(-((d - 14) ** 2) / 18.0)
        return flat.astype(np.float32)


def _render_rgb(sky: Sky, rig: Rig, exptime: float, dx: float, dy: float, trail_px: float = 0.0,
                satellite: bool = False, rng=None) -> np.ndarray:
    h, w = rig.height, rig.width
    img = np.zeros((h, w, 3), np.float64)
    sigma = rig.fwhm_arcsec / rig.scale / 2.3548
    px, py = rig.sky_to_pixel(sky.x, sky.y, dx, dy)
    rad = int(np.ceil(5 * sigma + trail_px))
    resp = np.asarray(rig.response)
    for x0, y0, f, col in zip(px, py, sky.flux, sky.color):
        if x0 < -rad or y0 < -rad or x0 > w + rad or y0 > h + rad:
            continue
        xa, xb = max(0, int(x0) - rad), min(w, int(x0) + rad + 2)
        ya, yb = max(0, int(y0) - rad), min(h, int(y0) + rad + 2)
        if xa >= xb or ya >= yb:
            continue
        yy, xx = np.mgrid[ya:yb, xa:xb]
        if trail_px > 0:
            prof = np.zeros(yy.shape)
            steps = max(2, int(trail_px * 2))
            for s in np.linspace(-trail_px / 2, trail_px / 2, steps):
                prof += np.exp(-((xx - x0 - s) ** 2 + (yy - y0) ** 2) / (2 * sigma**2))
            prof /= steps
        else:
            prof = np.exp(-((xx - x0) ** 2 + (yy - y0) ** 2) / (2 * sigma**2))
        prof /= 2 * np.pi * sigma**2
        total = f * exptime * rig.aperture_factor
        img[ya:yb, xa:xb] += prof[..., None] * (total * resp * col)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    sx, sy = rig.pixel_to_sky(xx, yy, dx, dy)
    pix_area = rig.scale**2
    for nx, ny, ns, peak, col in sky.nebula:
        val = peak * np.exp(-((sx - nx) ** 2 + (sy - ny) ** 2) / (2 * ns**2)) * pix_area * exptime * rig.aperture_factor
        img += val[..., None] * (np.asarray(col) * resp)
    img += rig.sky_rate * exptime * np.asarray(rig.sky_color) * (resp / resp[1])
    if satellite:
        rng = rng or np.random.default_rng()
        y_line = rng.uniform(0.2, 0.8) * h
        slope = rng.uniform(-0.3, 0.3)
        dist = np.abs(yy - (y_line + slope * (xx - w / 2))) / np.sqrt(1 + slope**2)
        img += (np.exp(-dist**2 / 2.0) * 4000.0)[..., None]
    return img


def make_light(sky: Sky, rig: Rig, exptime: float = 60.0, dither=(0.0, 0.0), index: int = 0,
               trail_px: float = 0.0, satellite: bool = False, noise: bool = True) -> np.ndarray:
    """Raw CFA (or mono if rig.bayer is None) frame in ADU, float32."""
    rng = np.random.default_rng(rig.seed * 1000 + index)
    rgb = _render_rgb(sky, rig, exptime, dither[0], dither[1], trail_px, satellite, rng)
    flat = rig.flat_map()[..., None]
    electrons = rgb * flat
    raw = mosaic(electrons.astype(np.float32), rig.bayer) if rig.bayer else electrons.mean(axis=2)
    raw = raw + (rig.dark_rate + rig.hot_map()) * exptime
    if noise:
        raw = rng.poisson(np.maximum(raw, 0)).astype(np.float64)
        raw += rng.normal(0, rig.read_noise, raw.shape)
    adu = raw * rig.gain + rig.bias
    return np.clip(adu, 0, 65535).astype(np.float32)


def make_dark(rig: Rig, exptime: float, index: int = 0) -> np.ndarray:
    rng = np.random.default_rng(rig.seed * 7000 + index)
    e = (rig.dark_rate + rig.hot_map() + (rig.glow_map() if rig.amp_glow else 0.0)) * exptime
    raw = rng.poisson(e).astype(np.float64) + rng.normal(0, rig.read_noise, e.shape)
    return np.clip(raw * rig.gain + rig.bias, 0, 65535).astype(np.float32)


def make_bias(rig: Rig, index: int = 0) -> np.ndarray:
    rng = np.random.default_rng(rig.seed * 9000 + index)
    raw = rng.normal(0, rig.read_noise, (rig.height, rig.width))
    return np.clip(raw * rig.gain + rig.bias, 0, 65535).astype(np.float32)


def make_flat(rig: Rig, level: float = 25000.0, index: int = 0, exptime: float = 0.0) -> np.ndarray:
    """``exptime`` only adds the rig's dark current and amp glow for that exposure (0 = none, as before)."""
    rng = np.random.default_rng(rig.seed * 8000 + index)
    resp = np.asarray(rig.response)
    # flat panel: slightly blue-white
    panel = np.ones((rig.height, rig.width, 3)) * (level * np.array([0.9, 1.0, 1.1]) * resp / resp[1])
    e = panel * rig.flat_map()[..., None]
    raw = mosaic(e.astype(np.float32), rig.bayer) if rig.bayer else e.mean(axis=2)
    if exptime:
        raw = raw + (rig.dark_rate + rig.hot_map() + (rig.glow_map() if rig.amp_glow else 0.0)) * exptime
    raw = rng.poisson(raw).astype(np.float64) + rng.normal(0, rig.read_noise, raw.shape)
    return np.clip(raw * rig.gain + rig.bias, 0, 65535).astype(np.float32)


def write_asiair_fits(path, data: np.ndarray, rig: Rig, imagetyp: str = "Light", exptime: float = 60.0,
                      sky: Sky | None = None, index: int = 0, object_name: str = "M42",
                      filter_name: str | None = None) -> Path:
    """Write a 16-bit FITS with the header cards an ASIAIR Plus writes."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    hdr = fits.Header()
    hdr["EXPTIME"] = float(exptime)
    hdr["EXPOSURE"] = float(exptime)
    hdr["DATE-OBS"] = f"2026-11-14T02:{index // 60 % 60:02d}:{index % 60:02d}.000"
    hdr["IMAGETYP"] = imagetyp
    hdr["XBINNING"] = 1
    hdr["YBINNING"] = 1
    hdr["GAIN"] = 100
    hdr["OFFSET"] = 50
    hdr["XPIXSZ"] = rig.xpixsz
    hdr["YPIXSZ"] = rig.xpixsz
    hdr["CCD-TEMP"] = -10.0
    hdr["SET-TEMP"] = -10.0
    hdr["INSTRUME"] = rig.instrument
    hdr["TELESCOP"] = rig.telescope
    hdr["FOCALLEN"] = rig.focallen
    if filter_name:
        hdr["FILTER"] = filter_name
    if rig.bayer:
        hdr["BAYERPAT"] = rig.bayer
        hdr["XBAYROFF"] = 0
        hdr["YBAYROFF"] = 0
    if sky is not None and imagetyp == "Light":
        hdr["OBJECT"] = object_name
        hdr["RA"] = sky.ra
        hdr["DEC"] = sky.dec
    u16 = np.clip(np.round(data), 0, 65535).astype(np.uint16)
    hdu = fits.PrimaryHDU(u16, header=hdr)
    hdu.writeto(path, overwrite=True)
    return path
