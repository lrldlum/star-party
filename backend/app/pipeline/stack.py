"""Reproject every rig onto one WCS grid and winsorized-sigma-clip stack."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS
from astropy.wcs.utils import proj_plane_pixel_scales
from reproject import reproject_interp
from reproject.mosaicking import find_optimal_celestial_wcs

from .grouping import angular_separation_deg


@dataclass
class StackResult:
    data: np.ndarray  # HxW or HxWx3
    wcs: WCS
    snr: float
    is_color: bool


def optimal_grid(frames: list, max_edge: int = 1800, resolution_arcsec: float | None = None) -> tuple[WCS, tuple[int, int]]:
    inputs = []
    for frame in frames:
        sample = frame.rgb[:, :, 0] if frame.rgb.ndim == 3 else frame.rgb
        inputs.append((sample, frame.wcs))
    resolution = None
    if resolution_arcsec:
        from astropy import units as u

        resolution = resolution_arcsec * u.arcsec
    wcs, shape = find_optimal_celestial_wcs(
        inputs, frame="icrs", auto_rotate=True, projection="TAN", resolution=resolution
    )
    height, width = int(shape[0]), int(shape[1])
    edge = max(height, width)
    if max_edge and edge > max_edge:
        factor = edge / max_edge
        if getattr(wcs.wcs, "cd", None) is not None:
            wcs.wcs.cd = wcs.wcs.cd * factor
        else:
            wcs.wcs.cdelt = wcs.wcs.cdelt * factor
        height = max(32, int(round(height / factor)))
        width = max(32, int(round(width / factor)))
    return wcs, (height, width)


def _pixel_area_deg2(wcs: WCS) -> float:
    scales = proj_plane_pixel_scales(wcs)
    return float(scales[0] * scales[1])


def _reproject(frame, wcs_out: WCS, shape_out: tuple[int, int]) -> np.ndarray:
    """Reproject ADU/pixel data onto the output grid, conserving flux.

    Bilinear resampling preserves surface brightness, so a coarse pixel must be
    scaled by the ratio of pixel areas or a fine-scale rig looks artificially faint.
    """
    rgb = frame.rgb
    if rgb.ndim == 2:
        rgb = np.repeat(rgb[:, :, None], 3, axis=2)
    scale = _pixel_area_deg2(wcs_out) / max(_pixel_area_deg2(frame.wcs), 1e-20)
    planes = []
    for channel in range(3):
        projected, _ = reproject_interp(
            (np.ascontiguousarray(rgb[:, :, channel] * scale, dtype=np.float32), frame.wcs),
            wcs_out,
            shape_out=shape_out,
            order="bilinear",
        )
        planes.append(projected.astype(np.float32))
    return np.stack(planes, axis=0)


def _winsorized_mean(cube: np.ndarray, weights: np.ndarray, sigma: float = 2.6, rounds: int = 2) -> np.ndarray:
    data = cube.astype(np.float32, copy=True)
    for _ in range(rounds):
        center = np.nanmedian(data, axis=0)
        mad = np.nanmedian(np.abs(data - center), axis=0)
        spread = np.maximum(1.4826 * mad, 1e-4)
        low = center - sigma * spread
        high = center + sigma * spread
        finite = np.isfinite(data)
        data = np.where(finite, np.clip(data, low, high), np.nan)
    weight = weights.astype(np.float32)[:, None, None, None]
    valid = np.isfinite(data)
    weighted = np.where(valid, weight, 0.0)
    total = weighted.sum(axis=0)
    summed = np.nansum(np.where(valid, data, 0.0) * weight, axis=0)
    mean = summed / np.maximum(total, 1e-8)
    mean[total <= 0] = np.nan
    return mean


def stack_frames(frames: list, grid: tuple[WCS, tuple[int, int]] | None = None, max_edge: int = 1800) -> StackResult:
    usable = [frame for frame in frames if frame.weight > 0 and frame.wcs is not None and frame.rgb is not None]
    if not usable:
        raise ValueError("no frames to stack")
    wcs_out, shape_out = grid if grid else optimal_grid(usable, max_edge=max_edge)
    projected = [_reproject(frame, wcs_out, shape_out) for frame in usable]
    cube = np.stack(projected, axis=0)
    weights = np.array([frame.weight for frame in usable], dtype=np.float32)
    # Soft-focus frames still contribute, but much less.
    fwhm = np.array([getattr(frame, "fwhm_arcsec", 0.0) or 0.0 for frame in usable], dtype=np.float64)
    positive = fwhm[fwhm > 0]
    if positive.size >= 4:
        typical = float(np.median(positive))
        for index, value in enumerate(fwhm):
            if value > 2.2 * typical:
                weights[index] *= 0.15
                if hasattr(usable[index], "flags") and "outlier" not in usable[index].flags:
                    usable[index].flags.append("outlier")
                usable[index].downweight_note = "downweighted: soft compared with the field"
    mean = _winsorized_mean(cube, weights)
    all_mono = all(getattr(frame, "is_mono", False) for frame in usable)
    if all_mono:
        image = mean[0]
        color = False
    else:
        image = np.moveaxis(mean, 0, -1)
        color = True
    snr = estimate_snr(image)
    return StackResult(data=image, wcs=wcs_out, snr=snr, is_color=color)


def estimate_snr(image: np.ndarray) -> float:
    lum = image.mean(axis=2) if image.ndim == 3 else image
    finite = lum[np.isfinite(lum)]
    if finite.size < 100:
        return 0.0
    background = float(np.median(finite))
    noise = float(np.median(np.abs(finite - background)) * 1.4826)
    peak = float(np.percentile(finite, 99.7))
    if noise <= 0:
        return 0.0
    return max(0.0, (peak - background) / noise)


def aperture_snr(image: np.ndarray, wcs: WCS, ra: float, dec: float, radius_arcsec: float = 12.0) -> float:
    lum = np.array(image.mean(axis=2) if image.ndim == 3 else image, dtype=np.float64)
    x, y = wcs.world_to_pixel_values(ra, dec)
    if not np.isfinite(x) or not np.isfinite(y):
        return 0.0
    scale = float(np.mean(proj_plane_pixel_scales(wcs)) * 3600.0)
    radius = max(radius_arcsec / scale, 2.0)
    inner = radius * 1.6
    outer = radius * 2.8
    height, width = lum.shape
    y0, y1 = max(0, int(y - outer - 1)), min(height, int(y + outer + 2))
    x0, x1 = max(0, int(x - outer - 1)), min(width, int(x + outer + 2))
    yy, xx = np.mgrid[y0:y1, x0:x1]
    rr = np.hypot(xx - x, yy - y)
    patch = lum[y0:y1, x0:x1]
    ap = (rr <= radius) & np.isfinite(patch)
    ann = (rr >= inner) & (rr <= outer) & np.isfinite(patch)
    if ap.sum() < 3 or ann.sum() < 8:
        return 0.0
    sky = float(np.median(patch[ann]))
    signal = float(np.sum(patch[ap] - sky))
    # Local sky, not the whole mosaic. The union canvas includes pixels only
    # one rig covers, and those would hide the noise drop in the overlap.
    y0, y1 = max(0, int(y) - 36), min(height, int(y) + 37)
    x0, x1 = max(0, int(x) - 36), min(width, int(x) + 37)
    window = lum[y0:y1, x0:x1]
    wy, wx = np.mgrid[y0:y1, x0:x1]
    local = window[(np.hypot(wx - x, wy - y) > radius * 2.4) & np.isfinite(window)]
    if local.size < 30:
        local = patch[ann]
    faint_cut = np.percentile(local, 55)
    faint = local[local <= faint_cut]
    rms = float(np.median(np.abs(faint - np.median(faint))) * 1.4826)
    noise = rms * np.sqrt(float(ap.sum()))
    if noise <= 0:
        return 0.0
    return signal / noise


def stretch_preview(image: np.ndarray) -> np.ndarray:
    """Linked asinh stretch to an 8-bit RGB preview."""
    if image.ndim == 2:
        working = np.repeat(image[:, :, None], 3, axis=2)
    else:
        working = image
    luminance = np.nanmean(working, axis=2)
    finite = luminance[np.isfinite(luminance)]
    canvas = np.zeros((*working.shape[:2], 3), dtype=np.uint8)
    if finite.size < 20:
        return canvas
    black = float(np.percentile(finite, 18))
    white = float(np.percentile(finite, 99.85))
    span = max(white - black, 1e-6)
    scaled = np.clip((working - black) / span, 0, 12)
    scaled = np.nan_to_num(scaled, nan=0.0)
    softened = 0.08
    stretched = np.arcsinh(scaled / softened) / np.arcsinh(1.0 / softened)
    return (np.clip(stretched, 0, 1) * 255).astype(np.uint8)


def stack_channels(frames_by_channel: dict, max_edge: int = 1800) -> tuple[dict, tuple[WCS, tuple[int, int]]]:
    """Stack each filter's frames into its own master on ONE shared grid.

    ``frames_by_channel`` maps a channel ("color", "L", "R", "G", "B", "Ha",
    "OIII", "SII", "other") to its frames. Every master lands on the same WCS
    grid, so masters are pixel-aligned (needed for Ha-to-R / Ha-to-L blends).
    Channels with no usable frames are left out of the result.
    """
    def ok(frame):
        return frame.weight > 0 and frame.wcs is not None and frame.rgb is not None

    usable = {ch: [f for f in frames if ok(f)] for ch, frames in frames_by_channel.items()}
    usable = {ch: frames for ch, frames in usable.items() if frames}
    if not usable:
        raise ValueError("no frames to stack")
    grid = optimal_grid([f for frames in usable.values() for f in frames], max_edge=max_edge)
    return {ch: stack_frames(frames, grid=grid, max_edge=max_edge) for ch, frames in usable.items()}, grid


def write_master_fits(path, result: StackResult, *, name: str, exposure: float, count: int, contributors: list[str],
                      filter_name: str | None = None) -> None:
    data = np.asarray(result.data, dtype=np.float32)
    if data.ndim == 3:
        payload = np.moveaxis(data, -1, 0)
    else:
        payload = data
    def fits_text(value: str, limit: int = 68) -> str:
        cleaned = value.replace("·", "-").encode("ascii", "ignore").decode()
        return cleaned[:limit] or "field"

    header = result.wcs.to_header()
    header["BUNIT"] = "ADU"
    header["OBJECT"] = fits_text(name)
    header["EXPTIME"] = float(exposure)
    header["NCOMBINE"] = int(count)
    header["CREATOR"] = "StackTogether"
    header["STACKED"] = True
    if filter_name:
        header["FILTER"] = fits_text(filter_name)
    names = fits_text(", ".join(contributors))
    if names:
        header["CONTRIB"] = names
    header.add_history("Inputs are calibrated light frames. StackTogether does not apply darks or flats.")
    header.add_history("Winsorized sigma-clipped mean, weighted by exposure, background variance, and FWHM.")
    fits.writeto(path, payload, header, overwrite=True)


def same_field(ra: float, dec: float, other_ra: float, other_dec: float, limit_deg: float = 0.02) -> bool:
    return angular_separation_deg(ra, dec, other_ra, other_dec) <= limit_deg
