"""Celestial panel planning and seam blending for linear masters."""

from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from astropy.wcs import WCS
from reproject import reproject_interp
from scipy.ndimage import distance_transform_edt

from .party_wcs import _fit_union, _footprint, _project_footprints
from .preempt import check as preempt_check


def tangent_grid(ra, dec, rotation=0):
    """TAN coordinates in degrees, with x pointing east at zero rotation."""
    grid = WCS(naxis=2)
    grid.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    grid.wcs.radesys = "ICRS"
    grid.wcs.crval = [ra, dec]
    grid.wcs.crpix = [1, 1]
    angle = np.deg2rad(rotation)
    c, s = np.cos(angle), np.sin(angle)
    grid.wcs.cd = [[c, s], [-s, c]]
    return grid


def panel_grid(ra, dec, rows, columns, width, height, overlap_pct=15, rotation=0):
    grid = tangent_grid(ra, dec, rotation)
    step = 1 - overlap_pct / 100
    panels = []
    for row in range(rows):
        for column in range(columns):
            x = (column - (columns - 1) / 2) * width * step
            y = ((rows - 1) / 2 - row) * height * step
            center = grid.pixel_to_world(x, y).icrs
            panels.append(dict(panel_id=f"{chr(65 + row)}{column + 1}", ra=float(center.ra.deg),
                               dec=float(center.dec.deg), rotation=rotation))
    return panels


def nearest_panel(center, panels, width, height):
    """Choose the nearest panel whose planned footprint contains the solved center."""
    candidates = []
    for panel in panels:
        grid = tangent_grid(panel["ra"], panel["dec"], panel["rotation"])
        x, y = grid.world_to_pixel(center)
        if abs(x) <= width / 2 and abs(y) <= height / 2:
            candidates.append((center.separation(grid.pixel_to_world(0, 0)).deg, panel["panel_id"]))
    return min(candidates)[1] if candidates else None


def panel_overlap(rig_fov, panel_fov):
    """Fraction of a panel covered by the rig when centered and aligned on it."""
    return float(np.prod([min(rig, panel) / panel for rig, panel in zip(rig_fov, panel_fov)]))


def union_grid(fields, *, max_pixels=48_000_000):
    grid, outlines, margins = _project_footprints(fields, coarse=True)
    shape = _fit_union(grid, outlines, margins)
    # Cap the canvas for many high-resolution panels, retaining their complete footprint.
    if shape[0] * shape[1] > max_pixels:
        factor = np.sqrt(shape[0] * shape[1] / max_pixels) * 1.01
        grid.wcs.cdelt *= factor
        shape = _fit_union(grid, [outline / factor for outline in outlines], margins)
    return grid, shape


def _project_panel(image, valid, wcs, grid, shape, scratch, output):
    height, width = image.shape[:2]
    outline = np.asarray(grid.world_to_pixel(_footprint(wcs, width, height))).T
    left, bottom = np.maximum(0, np.floor(outline.min(axis=0) - 2).astype(int))
    right, top = np.minimum(shape[::-1], np.ceil(outline.max(axis=0) + 3).astype(int))
    cutout = grid[bottom:top, left:right]
    taper = distance_transform_edt(np.pad(valid, 1))[1:-1, 1:-1]
    taper /= max(1, min(height, width) * 0.15)
    np.minimum(taper, 1, out=taper)
    planes = np.moveaxis(image, -1, 0) if image.ndim == 3 else image[None]
    channels = len(planes) + 2
    data = np.memmap(scratch, dtype=np.float32, mode="w+", shape=(channels, height, width))
    data[-2], data[-1] = valid, taper
    del taper
    for index, plane in enumerate(planes):
        np.copyto(data[index], plane, where=valid)
    out_shape = (channels, top - bottom, right - left)
    projected = np.memmap(output, dtype=np.float32, mode="w+", shape=out_shape)
    reproject_interp((data, wcs), cutout, shape_out=out_shape, output_array=projected,
                     block_size=(channels, 512, 512), return_footprint=False)
    del data
    for start in range(0, out_shape[1], 256):
        block = projected[:, start:start+256]
        np.nan_to_num(block, copy=False)
        values, mask, weight = block[:-2], block[-2], block[-1]
        np.divide(values, mask, out=values, where=mask > 0)
        weight[mask < 0.01] = 0
    return (left, bottom, right, top), projected[:-2], projected[-1]


def _offsets(projected):
    """Fit per-plane additive offsets using the median difference in each overlap."""
    constraints, differences = [], []
    for i, j in combinations(range(len(projected)), 2):
        (lx, ly, rx, ry), a, aw = projected[i]
        (mx, my, sx, sy), b, bw = projected[j]
        left, bottom, right, top = max(lx, mx), max(ly, my), min(rx, sx), min(ry, sy)
        if right <= left or top <= bottom:
            continue
        ia = np.s_[bottom-ly:top-ly, left-lx:right-lx]
        ib = np.s_[bottom-my:top-my, left-mx:right-mx]
        # Sample the same pixels in both images. Ignore tapered extrema and missing data.
        stride = max(1, int(np.sqrt((right-left) * (top-bottom) / 100_000)))
        sample = np.s_[::stride, ::stride]
        mask = np.minimum(aw[ia][sample], bw[ib][sample]) > 0.05
        if mask.sum() < 8:
            continue
        row = np.zeros(len(projected))
        row[i], row[j] = 1, -1
        constraints.append(row)
        differences.append(np.median((b[(slice(None), *ib)][:, ::stride, ::stride] -
                                      a[(slice(None), *ia)][:, ::stride, ::stride])[:, mask], axis=1))
    if not constraints:
        return np.zeros((len(projected), projected[0][1].shape[0]))
    # The minimum-norm solution preserves the mean level of each connected group.
    return np.linalg.lstsq(constraints, differences, rcond=None)[0]


def stitch_panels(panels, grid, shape, *, scratch_dir=None):
    """Blend (image, coverage mask, WCS) tuples without changing panel pixels."""
    with TemporaryDirectory(prefix="mosaic-", dir=scratch_dir, ignore_cleanup_errors=True) as directory:
        root = Path(directory)
        projected = []
        try:
            for index, (image, valid, wcs) in enumerate(panels):
                preempt_check()
                projected.append(_project_panel(image, valid, wcs, grid, shape, root / "input",
                                                root / f"projected-{index}"))
            return _blend(projected, shape, panels[0][0].ndim == 2)
        finally:
            projected.clear()


def _blend(projected, shape, mono):
    offsets = _offsets(projected)
    planes = projected[0][1].shape[0]
    sums = np.zeros((planes, *shape), np.float32)
    weights = np.zeros(shape, np.float32)
    for ((left, bottom, right, top), values, weight), offset in zip(projected, offsets):
        correction = offset.astype(np.float32)[:, None, None]
        for start in range(bottom, top, 256):
            preempt_check()
            stop = min(start + 256, top)
            band = slice(start - bottom, stop - bottom)
            w = weight[band]
            sums[:, start:stop, left:right] += (values[:, band] + correction) * w
            weights[start:stop, left:right] += w
    for start in range(0, shape[0], 256):
        band = slice(start, start + 256)
        np.divide(sums[:, band], weights[band], out=sums[:, band], where=weights[band] > 0)
    return sums[0] if mono else np.moveaxis(sums, 0, -1), weights > 0
