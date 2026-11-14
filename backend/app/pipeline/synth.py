"""Generate calibrated-looking demo subs for two rigs of one field."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS
from astropy.wcs.utils import proj_plane_pixel_scales

from .catalog import TRUE_DEC, TRUE_RA, demo_stars


@dataclass
class DemoFile:
    path: Path
    owner: str
    trailed: bool
    mono: bool
    pixscale: float
    rotation: float


def camera_wcs(ra: float, dec: float, width: int, height: int, pixscale: float, rotation_deg: float) -> WCS:
    scale = pixscale / 3600.0
    theta = np.deg2rad(rotation_deg)
    cd = np.array(
        [
            [-scale * np.cos(theta), scale * np.sin(theta)],
            [scale * np.sin(theta), scale * np.cos(theta)],
        ],
        dtype=float,
    )
    wcs = WCS(naxis=2)
    wcs.wcs.crpix = [(width + 1) / 2.0, (height + 1) / 2.0]
    wcs.wcs.crval = [ra, dec]
    wcs.wcs.cd = cd
    wcs.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    return wcs


def render_rgb(wcs: WCS, shape: tuple[int, int], rng: np.random.Generator, *, noise: float, exptime: float) -> np.ndarray:
    height, width = shape
    pixscale = float(np.mean(proj_plane_pixel_scales(wcs)) * 3600.0)
    # ADU per pixel scales with pixel area. ``noise`` is the reference sigma at 3.6"/px.
    area_factor = (pixscale / 3.6) ** 2
    image = np.full((height, width, 3), 55.0 * area_factor, np.float32)
    sigma = max(5.5 / pixscale, 1.05)
    stars = demo_stars()
    ras = np.array([star[0] for star in stars])
    decs = np.array([star[1] for star in stars])
    mags = np.array([star[2] for star in stars])
    xs, ys = wcs.world_to_pixel_values(ras, decs)
    scale_exp = exptime / 60.0
    for x, y, mag in zip(xs, ys, mags):
        if not np.isfinite(x) or x < -30 or y < -30 or x > width + 30 or y > height + 30:
            continue
        flux = 28000.0 * scale_exp * 10 ** (-0.4 * (mag - 7.0))
        amplitude = flux / (2 * np.pi * sigma * sigma)
        radius = int(sigma * 5 + 2)
        x0, x1 = max(0, int(np.floor(x)) - radius), min(width, int(np.ceil(x)) + radius + 1)
        y0, y1 = max(0, int(np.floor(y)) - radius), min(height, int(np.ceil(y)) + radius + 1)
        if x0 >= x1 or y0 >= y1:
            continue
        yy, xx = np.mgrid[y0:y1, x0:x1]
        stamp = amplitude * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * sigma * sigma))
        image[y0:y1, x0:x1] += stamp[..., None]
    image += rng.normal(0, noise * area_factor, image.shape).astype(np.float32)
    return np.clip(image, 0, 65000)


def smear(image: np.ndarray, pixels: int = 14) -> np.ndarray:
    total = np.zeros_like(image)
    shifts = np.linspace(-pixels / 2, pixels / 2, 11)
    for shift in shifts:
        total += np.roll(image, int(round(shift)), axis=1)
    return total / len(shifts)


def mosaic_rggb(rgb: np.ndarray) -> np.ndarray:
    height, width, _ = rgb.shape
    height -= height % 2
    width -= width % 2
    rgb = rgb[:height, :width]
    mosaic = np.empty((height, width), np.float32)
    mosaic[0::2, 0::2] = rgb[0::2, 0::2, 0]
    mosaic[0::2, 1::2] = rgb[0::2, 1::2, 1]
    mosaic[1::2, 0::2] = rgb[1::2, 0::2, 1]
    mosaic[1::2, 1::2] = rgb[1::2, 1::2, 2]
    return mosaic


def _sex_ra(degrees: float) -> str:
    hours = (degrees % 360.0) / 15.0
    hour = int(hours)
    minute = int((hours - hour) * 60)
    second = (hours - hour - minute / 60.0) * 3600
    return f"{hour:02d} {minute:02d} {second:05.2f}"


def _sex_dec(degrees: float) -> str:
    sign = "-" if degrees < 0 else "+"
    absolute = abs(degrees)
    degree = int(absolute)
    minute = int((absolute - degree) * 60)
    second = (absolute - degree - minute / 60.0) * 3600
    return f"{sign}{degree:02d} {minute:02d} {second:04.1f}"


def write_fits(
    path: Path,
    image: np.ndarray,
    *,
    exptime: float,
    pixscale: float,
    bayer: str | None,
    instrument: str,
    object_name: str,
    filter_name: str | None,
    ra_hint: float,
    dec_hint: float,
) -> None:
    data = np.clip(image, 0, 65535).astype(np.uint16)
    header = fits.Header()
    header["EXPTIME"] = float(exptime)
    header["EXPOSURE"] = float(exptime)
    header["GAIN"] = 100
    header["INSTRUME"] = instrument
    header["TELESCOP"] = "Synthetic rig"
    header["OBJECT"] = object_name
    header["IMAGETYP"] = "Light"
    header["XPIXSZ"] = 3.76
    header["YPIXSZ"] = 3.76
    header["XBINNING"] = 1
    header["FOCALLEN"] = round(206.265 * 3.76 / pixscale, 3)
    header["OBJCTRA"] = _sex_ra(ra_hint)
    header["OBJCTDEC"] = _sex_dec(dec_hint)
    header["RA"] = float(ra_hint)
    header["DEC"] = float(dec_hint)
    header["DATE-OBS"] = "2026-11-13T02:20:00"
    if bayer:
        header["BAYERPAT"] = bayer
        header["FILTER"] = "OSC"
    else:
        header["FILTER"] = filter_name or "L"
    header.add_comment("Calibrated light. Demo file: no darks or flats required.")
    fits.writeto(path, data, header, overwrite=True)


def build_demo_directory(directory: Path) -> list[DemoFile]:
    """Two observers, different scale and rotation, plus one trailed sub and one mono sub."""
    directory.mkdir(parents=True, exist_ok=True)
    stars_wcs_note = TRUE_RA, TRUE_DEC
    rigs = [
        {
            "owner": "a",
            "pixscale": 2.4,
            "rotation": 0.0,
            "shape": (270, 360),
            "count": 6,
            "instrument": "ZWO ASI2600MC Pro",
            "object": "M42",
            "noise": 11.0,
        },
        {
            "owner": "b",
            "pixscale": 3.6,
            "rotation": 18.0,
            "shape": (220, 300),
            "count": 6,
            "instrument": "ZWO ASI294MC Pro",
            "object": "OrionNebula",
            "noise": 12.0,
        },
    ]
    written: list[DemoFile] = []
    serial = 0
    for rig in rigs:
        for index in range(rig["count"]):
            serial += 1
            wcs = camera_wcs(TRUE_RA, TRUE_DEC, rig["shape"][1], rig["shape"][0], rig["pixscale"], rig["rotation"])
            rgb = render_rgb(wcs, rig["shape"], np.random.default_rng(1000 + serial), noise=rig["noise"], exptime=60)
            mosaic = mosaic_rggb(rgb)
            path = directory / f"{rig['owner']}_{index:02d}.fits"
            # Hints are close, not exact, so the solve has to do the work.
            write_fits(
                path,
                mosaic,
                exptime=60,
                pixscale=rig["pixscale"],
                bayer="RGGB",
                instrument=rig["instrument"],
                object_name=rig["object"],
                filter_name=None,
                ra_hint=TRUE_RA + 0.012,
                dec_hint=TRUE_DEC - 0.008,
            )
            written.append(
                DemoFile(path, rig["owner"], trailed=False, mono=False, pixscale=rig["pixscale"], rotation=rig["rotation"])
            )
    # Trailed frame from rig A. Still the same sky, but it should be rejected.
    wcs = camera_wcs(TRUE_RA, TRUE_DEC, 360, 270, 2.4, 0.0)
    trailed = smear(render_rgb(wcs, (270, 360), np.random.default_rng(42), noise=11.0, exptime=60), pixels=16)
    path = directory / "a_trail.fits"
    write_fits(
        path,
        mosaic_rggb(trailed),
        exptime=60,
        pixscale=2.4,
        bayer="RGGB",
        instrument="ZWO ASI2600MC Pro",
        object_name="M42",
        filter_name=None,
        ra_hint=TRUE_RA + 0.012,
        dec_hint=TRUE_DEC - 0.008,
    )
    written.append(DemoFile(path, "a", trailed=True, mono=False, pixscale=2.4, rotation=0.0))
    # Mono luminance of the same field. Must not crash the color stack.
    mono = render_rgb(wcs, (270, 360), np.random.default_rng(77), noise=11.0, exptime=60).mean(axis=2)
    path = directory / "a_mono.fits"
    write_fits(
        path,
        mono,
        exptime=60,
        pixscale=2.4,
        bayer=None,
        instrument="ZWO ASI2600MM Pro",
        object_name="M42",
        filter_name="L",
        ra_hint=TRUE_RA,
        dec_hint=TRUE_DEC,
    )
    written.append(DemoFile(path, "a", trailed=False, mono=True, pixscale=2.4, rotation=0.0))
    assert stars_wcs_note[0] == TRUE_RA
    return written
