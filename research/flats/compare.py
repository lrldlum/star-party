"""Compare a normalized synthetic flat to a real dark-flat-calibrated master flat.

Both images are dimensionless throughput (median near 1). A raw ADU flat raises
``UnitMismatch``. This module does not estimate a flat from lights.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .masters import MasterFlat, _ensure_normalized, _master_image

# (row, col) of the CFA cell -> name, for the patterns ZWO writes.
_PATTERN_NAMES = {
    "RGGB": {(0, 0): "R", (0, 1): "G1", (1, 0): "G2", (1, 1): "B"},
    "BGGR": {(0, 0): "B", (0, 1): "G1", (1, 0): "G2", (1, 1): "R"},
    "GRBG": {(0, 0): "G1", (0, 1): "R", (1, 0): "B", (1, 1): "G2"},
    "GBRG": {(0, 0): "G1", (0, 1): "B", (1, 0): "R", (1, 1): "G2"},
}

# Dust on a normalized master is a few tenths of a percent. The gate is the
# larger of a robust noise multiple and this absolute floor (throughput).
DONUT_SIGMA = 3.0
DONUT_ABS_FLOOR = 0.001
DONUT_MIN_PIXELS = 12
DONUT_LOWPASS_PX = 40

# Previous gate: 4 sigma and a 2% floor. A 0.3% donut never clears it.
# compare_flats(..., donut_sigma=LEGACY_DONUT_SIGMA, donut_floor=LEGACY_DONUT_ABS_FLOOR)
LEGACY_DONUT_SIGMA = 4.0
LEGACY_DONUT_ABS_FLOOR = 0.02
LEGACY_DONUT_MIN_PIXELS = 12

# Local annulus used only for the depth number. Gap skips the dark shoulder.
_DONUT_RING_GAP = 2
_DONUT_RING_WIDTH = 3

__all__ = [
    "DONUT_ABS_FLOOR",
    "DONUT_LOWPASS_PX",
    "DONUT_MIN_PIXELS",
    "DONUT_SIGMA",
    "LEGACY_DONUT_ABS_FLOOR",
    "LEGACY_DONUT_MIN_PIXELS",
    "LEGACY_DONUT_SIGMA",
    "FlatComparison",
    "compare_flats",
]


@dataclass(frozen=True)
class FlatComparison:
    """How a synthetic flat differs from a real normalized master flat."""

    donut_residual: float | None
    donut_depth_reference: float | None
    donut_depth_synthetic: float | None
    donut_depth_error: float | None
    vignetting_rms: float
    corner_to_center_reference: float
    corner_to_center_synthetic: float
    color_channel_ratios: dict
    star_leakage: float | None
    reproduces_donuts: bool
    notes: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "donut_residual": self.donut_residual,
            "donut_depth_reference": self.donut_depth_reference,
            "donut_depth_synthetic": self.donut_depth_synthetic,
            "donut_depth_error": self.donut_depth_error,
            "vignetting_rms": self.vignetting_rms,
            "corner_to_center_reference": self.corner_to_center_reference,
            "corner_to_center_synthetic": self.corner_to_center_synthetic,
            "color_channel_ratios": dict(self.color_channel_ratios),
            "star_leakage": self.star_leakage,
            "reproduces_donuts": self.reproduces_donuts,
            "notes": list(self.notes),
        }


def compare_flats(synthetic, reference, *, bayer: bool = True, pattern: str | None = None,
                  star_mask: np.ndarray | None = None,
                  donut_sigma: float = DONUT_SIGMA, donut_floor: float = DONUT_ABS_FLOOR,
                  donut_min_pixels: int = DONUT_MIN_PIXELS,
                  donut_lowpass_px: int = DONUT_LOWPASS_PX) -> FlatComparison:
    """Measure ``synthetic`` against a real dark-flat-calibrated ``reference``.

    Both must already be normalized. Metrics:

    * ``donut_residual`` — median |synthetic / reference - 1| on the reference dust mask
    * ``donut_depth_*`` — median(local ring) - median(dark patch), in throughput
    * ``vignetting_rms`` — RMS of the difference of radial median profiles
    * ``color_channel_ratios`` — per-CFA median(synthetic) / median(reference)
    * ``star_leakage`` — median(synthetic on ``star_mask``) / median(sky) - 1

    Dust is a high-pass residual on the superpixel (or the single plane). A patch
    is kept when it is darker than about ``donut_sigma`` times the residual MAD
    and darker than ``donut_floor``, and it covers at least ``donut_min_pixels``
    plane pixels. ``reproduces_donuts`` is true only when that reference depth is
    at least ``donut_floor`` and the synthetic dip on the same pixels is at least
    half as deep. When no patch is kept, the note gives the measured noise and
    the deepest residual. The function does not build either flat.
    """
    synth = np.asarray(_master_image(synthetic) if isinstance(synthetic, MasterFlat) else synthetic, np.float32)
    ref = np.asarray(_master_image(reference) if isinstance(reference, MasterFlat) else reference, np.float32)
    if synth.shape != ref.shape or synth.ndim != 2:
        raise ValueError(f"synthetic {synth.shape} and reference {ref.shape} must be the same 2-D shape")
    _ensure_normalized(synth, "synthetic flat")
    _ensure_normalized(ref, "reference flat")
    if star_mask is not None and np.shape(star_mask) != synth.shape:
        raise ValueError("star_mask must match the flat shape")
    notes: list[str] = []
    if isinstance(reference, MasterFlat) and reference.warning:
        notes.append(reference.warning)
    if isinstance(reference, MasterFlat) and not reference.darkflat_subtracted:
        notes.append("reference master was built without a dark-flat subtraction")

    ref_profile = _radial_profile(ref)
    synth_profile = _radial_profile(synth)
    vignetting_rms = float(np.sqrt(np.mean((synth_profile - ref_profile) ** 2)))
    ref_grid = _detection_grid(ref, bayer)
    synth_grid = _detection_grid(synth, bayer)
    found = _find_donuts(
        ref_grid, sigma_k=donut_sigma, abs_floor=donut_floor,
        min_pixels=donut_min_pixels, lowpass_px=donut_lowpass_px,
    )
    if found.mask is None:
        notes.append(_no_donut_note(found))
        ref_depth = synth_depth = residual = depth_error = None
        reproduces = False
    else:
        ref_depth = _donut_depth(ref_grid, found.mask)
        synth_depth = _donut_depth(synth_grid, found.mask)
        full_mask = _upsample_mask(found.mask, ref.shape)
        residual = float(np.nanmedian(np.abs(synth / np.maximum(ref, 1e-3) - 1)[full_mask]))
        depth_error = abs(synth_depth - ref_depth)
        reproduces = (
            np.isfinite(ref_depth) and np.isfinite(synth_depth)
            and ref_depth >= donut_floor and synth_depth >= 0.5 * ref_depth
        )
        if not reproduces:
            notes.append("synthetic flat does not reproduce the reference dust donut")
    return FlatComparison(
        donut_residual=residual,
        donut_depth_reference=ref_depth,
        donut_depth_synthetic=synth_depth,
        donut_depth_error=depth_error,
        vignetting_rms=vignetting_rms,
        corner_to_center_reference=_corner_center(ref),
        corner_to_center_synthetic=_corner_center(synth),
        color_channel_ratios=_color_ratios(synth, ref, bayer=bayer, pattern=pattern),
        star_leakage=None if star_mask is None else _star_leakage(synth, np.asarray(star_mask, bool)),
        reproduces_donuts=reproduces,
        notes=tuple(notes),
    )


def _radial_profile(image: np.ndarray, bins: int = 16) -> np.ndarray:
    radius = _radius(image.shape)
    edges = np.linspace(0, 1, bins + 1)
    profile = np.empty(bins, np.float64)
    for i, (lo, hi) in enumerate(zip(edges[:-1], edges[1:])):
        mask = (radius >= lo) & (radius <= hi if i == bins - 1 else radius < hi)
        profile[i] = float(np.nanmedian(image[mask])) if mask.any() else np.nan
    return profile


def _radius(shape) -> np.ndarray:
    h, w = shape
    yy, xx = np.ogrid[:h, :w]
    cy, cx = (h - 1) / 2.0, (w - 1) / 2.0
    radius = np.hypot(yy - cy, xx - cx)
    peak = float(radius.max()) or 1.0
    return radius / peak


@dataclass(frozen=True)
class _DonutFind:
    mask: np.ndarray | None
    sigma: float
    deepest: float
    threshold: float
    min_pixels: int
    largest_patch: int
    reached_threshold: bool


def _detection_grid(image: np.ndarray, bayer: bool) -> np.ndarray:
    """Superpixel mean for a Bayer flat, otherwise the plane itself.

    Each superpixel is one sample of every CFA cell, so a count on this grid
    is a count in plane pixels. The mean (not the star-detection sum) keeps
    the grid in throughput, near 1.
    """
    if not (bayer and image.shape[0] >= 2 and image.shape[1] >= 2):
        return np.asarray(image, np.float64)
    height, width = (image.shape[0] // 2) * 2, (image.shape[1] // 2) * 2
    view = np.asarray(image[:height, :width], np.float64)
    return (
        view[0::2, 0::2] + view[0::2, 1::2] + view[1::2, 0::2] + view[1::2, 1::2]
    ) * 0.25


def _upsample_mask(mask: np.ndarray, shape) -> np.ndarray:
    if mask.shape == shape:
        return mask
    full = np.zeros(shape, dtype=bool)
    up = np.repeat(np.repeat(mask, 2, axis=0), 2, axis=1)
    full[:up.shape[0], :up.shape[1]] = up
    return full


def _find_donuts(image: np.ndarray, *, sigma_k: float, abs_floor: float,
                 min_pixels: int, lowpass_px: int) -> _DonutFind:
    """Dark connected patches on a high-pass residual.

    The low-pass is a box of ``lowpass_px`` (40 on a superpixel flat). Vignetting
    varies more slowly than that, so the box follows it and the residual does
    not. A dust ring is narrower than the box, so it stays in the residual.
    A margin of half the box is ignored: at the border the box no longer tracks
    the vignette, and that bowl is deeper than a 0.3% donut. On a frame too
    small for the margin, the whole frame is used and the sigma gate has to
    separate a deep ring from the leftover vignette.
    """
    from scipy.ndimage import label, uniform_filter

    empty = _DonutFind(None, float("nan"), float("nan"), float("nan"), int(min_pixels), 0, False)
    finite = np.isfinite(image)
    if int(finite.sum()) < 16:
        return empty
    filled = np.where(finite, image, float(np.median(image[finite])))
    size = max(1, int(lowpass_px))
    low = uniform_filter(filled, size=size, mode="nearest")
    residual = np.where(finite, filled / np.maximum(low, 1e-3) - 1.0, np.nan)
    height, width = residual.shape
    margin = size // 2
    interior = finite.copy()
    if margin > 0 and min(height, width) > 4 * margin:
        interior[:margin, :] = False
        interior[-margin:, :] = False
        interior[:, :margin] = False
        interior[:, -margin:] = False
    if int(interior.sum()) < 16:
        interior = finite
    sample = residual[interior]
    center = float(np.median(sample))
    sigma = 1.4826 * float(np.median(np.abs(sample - center)))
    if not np.isfinite(sigma):
        sigma = 0.0
    gate = max(float(sigma_k) * sigma, float(abs_floor))
    threshold = center - gate
    deepest = float(np.min(sample))
    candidates = interior & np.isfinite(residual) & (residual < threshold)
    structure = np.ones((3, 3), dtype=int)
    labeled, count = label(candidates, structure=structure)
    keep = np.zeros(candidates.shape, dtype=bool)
    largest = 0
    need = max(1, int(min_pixels))
    for index in range(1, int(count) + 1):
        component = labeled == index
        pixels = int(component.sum())
        largest = max(largest, pixels)
        if pixels >= need:
            keep |= component
    if int(keep.sum()) < need:
        return _DonutFind(
            None, sigma, deepest, threshold, need, largest, bool(candidates.any()),
        )
    return _DonutFind(keep, sigma, deepest, threshold, need, largest, True)


def _donut_depth(image: np.ndarray, mask: np.ndarray, *,
                 gap: int = _DONUT_RING_GAP, width: int = _DONUT_RING_WIDTH) -> float:
    """median(ring) - median(inside), on throughput.

    ``inside`` is the dark patch. ``ring`` is the annulus just outside it, so
    the same dust reads the same depth on flats whose vignetting differs.
    """
    from scipy.ndimage import binary_dilation

    inside = mask & np.isfinite(image)
    if int(inside.sum()) < 1:
        return float("nan")
    outer = binary_dilation(mask, iterations=gap + width)
    cleared = binary_dilation(mask, iterations=gap)
    ring = outer & ~cleared & np.isfinite(image)
    if int(ring.sum()) < 1:
        return float("nan")
    return float(np.median(image[ring]) - np.median(image[inside]))


def _no_donut_note(found: _DonutFind) -> str:
    if not np.isfinite(found.sigma) or not np.isfinite(found.deepest):
        return "reference flat has no dust-donut residual (not enough finite pixels to estimate noise)"
    measured = (
        f"noise={found.sigma:.6g}, deepest residual={found.deepest:.6g}, "
        f"threshold={found.threshold:.6g}"
    )
    if found.reached_threshold:
        return (
            "reference flat has no dust-donut residual: deepest residual is below "
            f"the threshold but the largest connected patch is {found.largest_patch} "
            f"plane pixels, under the minimum of {found.min_pixels} ({measured})"
        )
    return (
        "reference flat has no dust-donut residual: deepest residual stays above "
        f"the threshold ({measured})"
    )


def _corner_center(image: np.ndarray) -> float:
    h, w = image.shape
    k = max(1, min(h, w) // 10)
    cy, cx = h // 2, w // 2
    ry, rx = max(1, h // 10), max(1, w // 10)
    corners = np.concatenate([
        image[:k, :k].ravel(), image[:k, -k:].ravel(),
        image[-k:, :k].ravel(), image[-k:, -k:].ravel(),
    ])
    center = image[max(0, cy - ry):cy + ry, max(0, cx - rx):cx + rx]
    return float(np.nanmedian(corners) / np.nanmedian(center))


def _color_ratios(synthetic, reference, *, bayer: bool, pattern: str | None) -> dict:
    cells = [(0, 0)] if not (bayer and synthetic.shape[0] >= 2 and synthetic.shape[1] >= 2) else [
        (r, c) for r in range(2) for c in range(2)
    ]
    names = _PATTERN_NAMES.get((pattern or "").upper(), {})
    ratios = {}
    for r, c in cells:
        if len(cells) == 1:
            synth_cell, ref_cell = synthetic, reference
            key = "mono"
        else:
            synth_cell, ref_cell = synthetic[r::2, c::2], reference[r::2, c::2]
            key = names.get((r, c), f"r{r}c{c}")
        ref_med = float(np.nanmedian(ref_cell))
        synth_med = float(np.nanmedian(synth_cell))
        ratios[key] = float(synth_med / ref_med) if ref_med else float("nan")
    return ratios


def _star_leakage(image: np.ndarray, mask: np.ndarray) -> float | None:
    stars = mask & np.isfinite(image)
    sky = ~mask & np.isfinite(image)
    if int(stars.sum()) < 1 or int(sky.sum()) < 1:
        return None
    sky_med = float(np.median(image[sky]))
    if sky_med == 0:
        return None
    return float(np.median(image[stars]) / sky_med - 1.0)

