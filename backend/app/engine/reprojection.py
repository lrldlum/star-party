"""Flux-conserving reprojection onto a shared party grid."""

from __future__ import annotations

import numpy as np
from astropy.wcs import WCS
from reproject import reproject_exact


def _triangle_area(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Solid angle of a spherical triangle given three unit vectors."""
    numerator = np.abs(np.sum(a * np.cross(b - a, c - a), axis=-1))
    denominator = 1 + np.sum(a * b + b * c + c * a, axis=-1)
    return 2 * np.arctan2(numerator, denominator)


def _pixel_areas(wcs: WCS, shape: tuple[int, int]) -> np.ndarray:
    """Solid angle of each pixel using the same corners as reproject_exact."""
    height, width = shape
    x = np.arange(width + 1)[None, :] - 0.5
    y = np.arange(height + 1)[:, None] - 0.5
    corners = wcs.pixel_to_world(x, y).cartesian.get_xyz(xyz_axis=-1).value
    a, b = corners[:-1, :-1], corners[:-1, 1:]
    c, d = corners[1:, 1:], corners[1:, :-1]
    return _triangle_area(a, b, c) + _triangle_area(a, c, d)


def reproject_frame(
    frame: np.ndarray,
    frame_wcs: WCS,
    party_wcs: WCS,
    shape_out: tuple[int, int],
    *,
    weight_map: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (flux per pixel, weight, fractional footprint) on the party grid.

    Pass the WCS and (height, width) returned by build_party_wcs. Input
    values are integrated flux per pixel. Weights default to one and are
    averaged by overlap as a fraction of each full output pixel. Nonfinite
    data and nonfinite or nonpositive weights contribute neither flux nor
    coverage. All three outputs are zero wherever there is no valid overlap.
    """
    frame = np.asarray(frame, dtype=float)
    weights = np.ones_like(frame) if weight_map is None else np.asarray(weight_map, dtype=float)
    if frame.ndim != 2 or frame.shape != weights.shape:
        raise ValueError("Frame and weight map must have the same 2D shape")

    source_wcs = frame_wcs.celestial
    target_wcs = party_wcs.celestial
    source_areas = _pixel_areas(source_wcs, frame.shape)
    valid = np.isfinite(frame) & np.isfinite(weights) & (weights > 0)
    valid &= np.isfinite(source_areas) & (source_areas > 0)
    density = np.divide(frame, source_areas, out=np.zeros_like(frame), where=valid)

    # Spherical overlap returns averages over the covered region. Undo that
    # normalization to integrate flux over the actual area of overlap.
    projected, coverage = reproject_exact(
        (np.stack((density, np.where(valid, weights, 0), valid)), source_wcs),
        target_wcs,
        shape_out=(3, *shape_out),
    )
    covered = coverage > 0
    integrated = np.multiply(projected, coverage, out=np.zeros_like(projected), where=covered)
    flux, weight, footprint = integrated
    return flux * _pixel_areas(target_wcs, shape_out), weight, np.clip(footprint, 0, 1)
