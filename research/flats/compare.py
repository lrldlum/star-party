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

__all__ = ["FlatComparison", "compare_flats"]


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
                  star_mask: np.ndarray | None = None) -> FlatComparison:
    """Measure ``synthetic`` against a real dark-flat-calibrated ``reference``.

    Both must already be normalized. Metrics:

    * ``donut_residual`` — median |synthetic / reference - 1| on the reference dust mask
    * ``donut_depth_*`` — how far those pixels sit below a radial median model
    * ``vignetting_rms`` — RMS of the difference of radial median profiles
    * ``color_channel_ratios`` — per-CFA median(synthetic) / median(reference)
    * ``star_leakage`` — median(synthetic on ``star_mask``) / median(sky) - 1

    ``reproduces_donuts`` is true only when the reference has a dust residual and
    the synthetic dip on that mask is at least half as deep. A smooth vignetting
    model fails this. The function does not build either flat.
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
    ref_model = _radial_model(ref)
    synth_model = _radial_model(synth)
    ref_residual = ref / np.maximum(ref_model, 1e-3) - 1
    mask = _donut_mask(ref_residual)
    if mask is None:
        notes.append("reference flat has no dust-donut residual")
        ref_depth = synth_depth = residual = depth_error = None
        reproduces = False
    else:
        ref_depth = float(-np.nanmedian(ref_residual[mask]))
        synth_residual = synth / np.maximum(synth_model, 1e-3) - 1
        synth_depth = float(-np.nanmedian(synth_residual[mask]))
        residual = float(np.nanmedian(np.abs(synth / np.maximum(ref, 1e-3) - 1)[mask]))
        depth_error = abs(synth_depth - ref_depth)
        reproduces = ref_depth >= 0.02 and synth_depth >= 0.5 * ref_depth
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


def _radial_model(image: np.ndarray, bins: int = 16) -> np.ndarray:
    radius = _radius(image.shape)
    edges = np.linspace(0, 1, bins + 1)
    model = np.empty(image.shape, np.float32)
    for i, (lo, hi) in enumerate(zip(edges[:-1], edges[1:])):
        mask = (radius >= lo) & (radius <= hi if i == bins - 1 else radius < hi)
        if not mask.any():
            continue
        model[mask] = np.float32(np.nanmedian(image[mask]))
    return model


def _radius(shape) -> np.ndarray:
    h, w = shape
    yy, xx = np.ogrid[:h, :w]
    cy, cx = (h - 1) / 2.0, (w - 1) / 2.0
    radius = np.hypot(yy - cy, xx - cx)
    peak = float(radius.max()) or 1.0
    return radius / peak


def _donut_mask(residual: np.ndarray) -> np.ndarray | None:
    """Negative residual pixels that form a connected patch, not isolated specks.

    The minimum patch is a fixed pixel count. A fraction of the frame would hide
    a dust ring on a 26 MP sensor, where the ring is a few hundred pixels.
    """
    from scipy.ndimage import label

    finite = np.isfinite(residual)
    if int(finite.sum()) < 16:
        return None
    center = float(np.nanmedian(residual))
    sigma = 1.4826 * float(np.nanmedian(np.abs(residual - center)))
    candidates = finite & (residual < center - max(4 * sigma, 0.02))
    if int(candidates.sum()) < 12:
        return None
    structure = np.ones((3, 3), dtype=int)
    labeled, count = label(candidates, structure=structure)
    keep = np.zeros(candidates.shape, dtype=bool)
    for index in range(1, int(count) + 1):
        component = labeled == index
        if int(component.sum()) >= 12:
            keep |= component
    if int(keep.sum()) < 12:
        return None
    return keep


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

