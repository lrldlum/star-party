"""Dithered self-calibration of CFA throughput.

Block coordinate descent in the sense of Arendt, Fixsen and Moseley: given a
throughput, fit a per-frame illumination; given that illumination, update the
throughput from samples that land on blank sky. Stars and extended emission
are masked in sky coordinates and projected back into each raw frame, so they
are not divided into ``F``. Detector-fixed dust is kept only when the dithers
span it and it repeats in independent frame groups.

Amp glow is additive. This flat does not remove it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import warnings

import numpy as np
from scipy import ndimage

from .additive import AdditiveModel, fit_uniform_bias, unconstrained, zero_additive
from .cfa import even_full_shift, join_planes, normalize_pattern, plane_names, split_planes, to_plane_shift
from .gpu import active_backend, tiled_percentile, tiled_robust_median

def _quiet_median(batch) -> np.ndarray:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        return np.nanmedian(np.stack(batch, axis=0), axis=0)


ALGORITHM = "arendt-fixsen-cfa-superflat"
MIN_FRAMES = 4
MIN_SAMPLES = 3
COVERAGE_FAIL = 0.50
DUST_MIN_SPAN = 6  # plane pixels; a 2 px full-frame dither is 1 plane pixel and does not qualify
DUST_MIN_FRAMES = 8
DUST_MIN_DEPTH = 0.02
FULL_FIELD_FRAC = 0.55
N_ITER = 4


@dataclass
class Frame:
    """One raw mosaic in detector coordinates, before debayer."""

    data: np.ndarray
    dither_yx: tuple[float, float] = (0.0, 0.0)
    exptime: float = 0.0
    gain: float | None = None
    offset: float | None = None
    temperature: float | None = None
    instrument: str | None = None
    telescope: str | None = None
    filter_name: str | None = None
    focus: float | None = None
    binning: int = 1
    pattern: str | None = None


@dataclass
class SyntheticFlatResult:
    flat: np.ndarray | None
    confidence: str
    high_confidence: bool
    coverage: float
    notes: list[str] = field(default_factory=list)
    additive_kind: str = "unconstrained"
    dust_features: list[dict] = field(default_factory=list)
    dust_applied: bool = False
    pattern: str = "RGGB"
    algorithm: str = ALGORITHM
    device: str = "cpu"
    gpu_fallbacks: int = 0
    holdout: dict | None = None
    plane_medians: dict = field(default_factory=dict)
    comparison: dict = field(default_factory=dict)

    @property
    def dimensionless(self) -> bool:
        return self.flat is not None


def _same(a, b) -> bool:
    if a is None or b is None:
        return True
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return float(a) == float(b)
    return str(a).strip().upper() == str(b).strip().upper()


def _group_problem(frames: list[Frame], pattern: str) -> str | None:
    if len(frames) < MIN_FRAMES:
        return f"need at least {MIN_FRAMES} frames"
    shape = np.asarray(frames[0].data).shape
    for frame in frames[1:]:
        if np.asarray(frame.data).shape != shape:
            return "frames differ in shape"
        for attr in ("gain", "offset", "instrument", "telescope", "filter_name", "focus", "binning"):
            if not _same(getattr(frames[0], attr), getattr(frame, attr)):
                return f"frames differ in {attr}"
        pat = frame.pattern or pattern
        if normalize_pattern(pat) != normalize_pattern(frames[0].pattern or pattern):
            return "frames differ in Bayer pattern"
    return None


def _shifts(frames: list[Frame]) -> list[tuple[int, int]] | None:
    out = []
    for frame in frames:
        dy, dx = frame.dither_yx
        even = even_full_shift(dy, dx)
        if even is None:
            return None
        out.append(even)
    return out


def _renorm(plane: np.ndarray) -> np.ndarray:
    med = float(np.nanmedian(plane))
    if not np.isfinite(med) or med <= 0:
        return plane
    return (plane / med).astype(np.float32)


def _fit_plane(z: np.ndarray, mask: np.ndarray) -> np.ndarray:
    h, w = z.shape
    step = max(1, int(max(h, w) // 32))
    zz = z[::step, ::step]
    mm = mask[::step, ::step]
    yy, xx = np.mgrid[0:h:step, 0:w:step]
    xn = (xx - (w - 1) / 2.0) / (w / 2.0)
    yn = (yy - (h - 1) / 2.0) / (h / 2.0)
    ok = mm & np.isfinite(zz)
    if int(ok.sum()) < 12:
        level = float(np.nanmedian(z)) if np.isfinite(z).any() else 0.0
        return np.full((h, w), level, dtype=np.float32)
    design = np.column_stack([np.ones(int(ok.sum())), xn[ok], yn[ok]])
    values = zz[ok].astype(np.float64)
    keep = np.ones(values.size, dtype=bool)
    coef = np.linalg.lstsq(design, values, rcond=None)[0]
    for _ in range(3):
        resid = values - design @ coef
        mad = 1.4826 * float(np.median(np.abs(resid[keep] - np.median(resid[keep])))) or 1e-6
        new = np.abs(resid) < 3.5 * mad
        if int(new.sum()) < 12 or bool(np.array_equal(new, keep)):
            break
        keep = new
        coef = np.linalg.lstsq(design[keep], values[keep], rcond=None)[0]
    yy, xx = np.mgrid[0:h, 0:w]
    xn = (xx - (w - 1) / 2.0) / (w / 2.0)
    yn = (yy - (h - 1) / 2.0) / (h / 2.0)
    return (coef[0] + coef[1] * xn + coef[2] * yn).astype(np.float32)


def _radial_model(image: np.ndarray) -> np.ndarray:
    """Positive even radial polynomial about a searched center. Dust dips are left out of the fit."""
    h, w = image.shape
    finite = np.isfinite(image) & (image > 0.05)
    if int(finite.sum()) < 16:
        return np.ones((h, w), dtype=np.float32)

    def model_at(cx: float, cy: float) -> tuple[np.ndarray, float]:
        yy, xx = np.mgrid[0:h, 0:w]
        r2 = ((xx - cx) / (w / 2.0)) ** 2 + ((yy - cy) / (h / 2.0)) ** 2
        step = max(1, int(max(h, w) // 40))
        rr = r2[::step, ::step][finite[::step, ::step]]
        vv = image[::step, ::step][finite[::step, ::step]].astype(np.float64)
        if vv.size < 12:
            return np.ones((h, w), dtype=np.float32), 1e9
        basis = np.column_stack([np.ones(vv.size), rr, rr ** 2, rr ** 3])
        keep = np.ones(vv.size, dtype=bool)
        coef = np.linalg.lstsq(basis, vv, rcond=None)[0]
        for _ in range(4):
            resid = vv - basis @ coef
            mad = 1.4826 * float(np.median(np.abs(resid[keep]))) or 1e-6
            # Dust is a negative residual. Keep it out of the vignetting fit.
            new = (resid > -2.0 * mad) & (resid < 3.5 * mad)
            if int(new.sum()) < 12 or bool(np.array_equal(new, keep)):
                break
            keep = new
            coef = np.linalg.lstsq(basis[keep], vv[keep], rcond=None)[0]
        full = np.column_stack([
            np.ones(h * w), r2.ravel(), (r2 ** 2).ravel(), (r2 ** 3).ravel(),
        ])
        pred = (full @ coef).reshape(h, w)
        pred = np.where(np.isfinite(pred) & (pred > 0.05), pred, np.nan)
        score = float(np.nanmedian(np.abs(np.log(np.maximum(image, 1e-3)) - np.log(np.maximum(pred, 1e-3)))))
        return pred.astype(np.float32), score

    best = None
    for cy in np.linspace(h * 0.35, h * 0.65, 5):
        for cx in np.linspace(w * 0.35, w * 0.65, 5):
            pred, score = model_at(float(cx), float(cy))
            if best is None or score < best[0]:
                best = (score, pred, float(cx), float(cy))
    cx, cy = best[2], best[3]
    for cy2 in (cy - h * 0.06, cy, cy + h * 0.06):
        for cx2 in (cx - w * 0.06, cx, cx + w * 0.06):
            pred, score = model_at(float(np.clip(cx2, 0, w - 1)), float(np.clip(cy2, 0, h - 1)))
            if score < best[0]:
                best = (score, pred, float(cx2), float(cy2))
    return _renorm(np.where(np.isfinite(best[1]), best[1], np.nanmedian(image[finite])))


def _sky_canvas(image: np.ndarray, dy: int, dx: int, sky_shape: tuple[int, int], origin: tuple[int, int]) -> np.ndarray:
    canvas = np.full(sky_shape, np.nan, dtype=np.float32)
    h, w = image.shape
    y0 = -dy + origin[0]
    x0 = -dx + origin[1]
    canvas[y0:y0 + h, x0:x0 + w] = image
    return canvas


def _project(mask: np.ndarray, shape: tuple[int, int], dy: int, dx: int, origin: tuple[int, int]) -> np.ndarray:
    h, w = shape
    y0 = -dy + origin[0]
    x0 = -dx + origin[1]
    return mask[y0:y0 + h, x0:x0 + w]


def _scene_fill(images: list[np.ndarray], shifts: list[tuple[int, int]]) -> float:
    """Fraction of pixels whose frame-to-frame ratio moves with the dither.

    A multiplicative flat cancels in ``L_i / L_j``. Blank sky stays near 1.
    Structured emission that covers the field does not, and is not separable
    when that fraction is high. A uniform change in sky brightness cancels
    after the ratio is normalized, so it is not treated as nebulosity.
    """
    if len(images) < 2:
        return 0.0
    pairs = []
    for i in range(len(images)):
        for j in range(i + 1, len(images)):
            dist = float(np.hypot(shifts[i][0] - shifts[j][0], shifts[i][1] - shifts[j][1]))
            if dist >= 1.0:
                pairs.append((dist, i, j))
    pairs.sort(reverse=True)
    fills = []
    used = set()
    for dist, i, j in pairs:
        if len(fills) >= 4:
            break
        if i in used or j in used:
            continue
        ratio = images[i] / np.maximum(images[j], 1e-3)
        level = float(np.nanmedian(ratio))
        if not np.isfinite(level) or level == 0:
            continue
        ratio = ratio / level
        fills.append(float(np.mean(np.abs(ratio - 1.0) > 0.08)))
        used.add(i)
        used.add(j)
    return float(np.median(fills)) if fills else 0.0


def _source_mask(images: list[np.ndarray], shifts: list[tuple[int, int]]) -> tuple[np.ndarray, float]:
    """Sky-coordinate star and extended-emission mask.

    Frames are scalar-normalized and stacked on the sky. A detector-fixed
    pattern blurs once the dithers move; a sky-fixed nebula does not. The
    radial model is not divided out here, so a nebula that happens to look
    like vignetting is still visible.
    """
    h, w = images[0].shape
    dys = [s[0] for s in shifts]
    dxs = [s[1] for s in shifts]
    origin = (max(dys), max(dxs))
    sky_shape = (h + max(dys) - min(dys), w + max(dxs) - min(dxs))
    chunk = 4
    partials = []
    batch = []
    for image, shift in zip(images, shifts):
        level = float(np.nanmedian(image))
        norm = image / level if np.isfinite(level) and level > 0 else image
        batch.append(_sky_canvas(np.asarray(norm, dtype=np.float32), shift[0], shift[1], sky_shape, origin))
        if len(batch) == chunk:
            partials.append(_quiet_median(batch))
            batch = []
    if batch:
        partials.append(_quiet_median(batch))
    sky = partials[0] if len(partials) == 1 else _quiet_median(partials)
    finite = np.isfinite(sky)
    if int(finite.sum()) < 16:
        return np.zeros(sky_shape, dtype=bool), 0.0
    med = float(np.nanmedian(sky))
    mad = 1.4826 * float(np.nanmedian(np.abs(sky[finite] - med)))
    mad = max(mad, 1e-6)
    stars = finite & (sky > med + 8.0 * mad)
    stars = ndimage.binary_dilation(stars, iterations=2)
    filled = np.where(np.isfinite(sky), sky, med)
    filled = np.where(stars, med, filled)
    smooth = ndimage.gaussian_filter(filled.astype(np.float64), 1.5)
    floor = float(np.nanpercentile(sky[finite], 20))
    low_cut = float(np.nanpercentile(sky[finite], 40))
    low = sky[finite & (sky <= low_cut)]
    sigma = 1.4826 * float(np.median(np.abs(low - np.median(low)))) if low.size else mad
    sigma = max(sigma, 1e-6)
    # A few percent is a radial-fit residual. Real nebulosity in these fields is much brighter.
    nebula = smooth > (floor + max(6.0 * sigma, 0.06 * max(abs(floor), 1.0)))
    nebula = ndimage.binary_dilation(nebula, iterations=2)
    nebula &= ~stars
    labeled, nlab = ndimage.label(nebula)
    if nlab:
        counts = np.bincount(labeled.ravel())
        keep = counts >= 12
        keep[0] = False
        nebula = keep[labeled]
    extended = float(nebula.mean())
    return stars | nebula, extended


def _confirm_dust(superflat: np.ndarray, radial: np.ndarray, groups: list[np.ndarray]) -> np.ndarray:
    if len(groups) < 2:
        return np.zeros(superflat.shape, dtype=bool)
    masks = []
    for group in groups:
        resid = group / np.maximum(radial, 1e-3) - 1.0
        masks.append(resid < -DUST_MIN_DEPTH)
    both = masks[0] & masks[1]
    labeled, nlab = ndimage.label(both)
    if not nlab:
        return both
    counts = np.bincount(labeled.ravel())
    keep = counts >= 8
    keep[0] = False
    return keep[labeled]


def _iterate(images: list[np.ndarray], masks: list[np.ndarray], start: np.ndarray, xp) -> tuple[np.ndarray, int]:
    """Alternate illumination planes and throughput. The mean plane is not removed from ``F``."""
    current = start
    fallbacks = 0
    for _ in range(N_ITER):
        fitted = [_fit_plane(image / np.maximum(current, 1e-3), mask) for image, mask in zip(images, masks)]
        common = np.mean(np.stack(fitted, axis=0), axis=0)
        samples = []
        for image, mask, plane in zip(images, masks, fitted):
            nuisance = plane - common
            z = image / np.maximum(current, 1e-3)
            level = float(np.nanmedian((z - nuisance)[mask])) if np.any(mask) else float(np.nanmedian(z))
            if not np.isfinite(level):
                level = 0.0
            denom = nuisance + level
            ratio = np.full(image.shape, np.nan, dtype=np.float32)
            good = mask & np.isfinite(image) & (denom > 1e-3)
            ratio[good] = image[good] / denom[good]
            samples.append(ratio)
        # 25th percentile: stars and nebulosity are positive and move, so they sit
        # above the blank-sky samples. A detector-fixed flat is in every sample.
        updated, pcounts, fell = tiled_percentile(samples, q=25.0, xp=xp)
        fallbacks += fell
        updated = np.where(pcounts >= 1, updated, np.nan)
        current = _renorm(np.where(np.isfinite(updated), updated, current))
    return current, fallbacks


def _dust_features(flat_planes: dict[str, np.ndarray], dust_masks: dict[str, np.ndarray]) -> list[dict]:
    features = []
    for name, plane in flat_planes.items():
        mask = dust_masks.get(name)
        if mask is None or not np.any(mask):
            continue
        labeled, nlab = ndimage.label(mask)
        for lab in range(1, nlab + 1):
            comp = labeled == lab
            if int(comp.sum()) < 8:
                continue
            ys, xs = np.nonzero(comp)
            depth = float(1.0 - np.median(plane[comp]))
            features.append({
                "plane": name,
                "cy": float(np.mean(ys)),
                "cx": float(np.mean(xs)),
                "depth": depth,
                "area": int(comp.sum()),
            })
    return features


def _prepare_additive(frames: list[Frame], additive: AdditiveModel | None, pattern: str) -> AdditiveModel:
    if additive is None:
        return fit_uniform_bias(frames, pattern)
    return additive


def _subtract(frame: Frame, model: AdditiveModel) -> np.ndarray | None:
    image = model.image(np.asarray(frame.data).shape, frame.exptime)
    if image is None:
        return None
    if image.shape != np.asarray(frame.data).shape:
        raise ValueError("additive model shape does not match the frame")
    # Negatives are real (a hot pixel, an over-subtracted corner). Do not clip.
    return np.asarray(frame.data, dtype=np.float32) - np.asarray(image, dtype=np.float32)


def estimate(
    frames: list[Frame],
    *,
    pattern: str = "RGGB",
    additive: AdditiveModel | None = None,
    holdout_fraction: float = 0.0,
    tile_rows: int = 32,
) -> SyntheticFlatResult:
    """Estimate dimensionless ``F`` on the training frames.

    ``holdout_fraction`` scores withheld frames and does not fit them.
    ``flat`` is ``None`` when the data cannot support a correction.
    """
    pattern = normalize_pattern(frames[0].pattern if frames and frames[0].pattern else pattern)
    notes: list[str] = [
        "amp glow is additive and is not removed by this flat",
        "F_hat is dimensionless throughput; do not subtract a dark flat from it",
    ]
    empty = SyntheticFlatResult(
        flat=None, confidence="insufficient", high_confidence=False, coverage=0.0,
        notes=notes, pattern=pattern, additive_kind="unconstrained",
    )
    if not frames:
        empty.notes.append("no frames")
        return empty
    problem = _group_problem(frames, pattern)
    if problem:
        empty.notes.append(problem)
        return empty
    shifts = _shifts(frames)
    if shifts is None:
        empty.notes.append("odd dither would mix Bayer cells; refusing to interpolate across CFA samples")
        return empty

    model = _prepare_additive(frames, additive, pattern)
    empty.additive_kind = model.kind
    notes.extend(model.notes)
    if model.kind == "unconstrained":
        empty.notes = notes
        empty.notes.append("refusing a high-confidence flat because the additive term is unconstrained")
        return empty

    corrected = []
    for frame in frames:
        image = _subtract(frame, model)
        if image is None:
            empty.notes = notes
            empty.notes.append("additive model could not be evaluated")
            return empty
        corrected.append(image)

    n_hold = 0
    if holdout_fraction > 0 and len(frames) >= 8:
        n_hold = max(1, int(round(len(frames) * float(holdout_fraction))))
        n_hold = min(n_hold, len(frames) // 3)
    train_idx = list(range(len(frames) - n_hold))
    hold_idx = list(range(len(frames) - n_hold, len(frames)))
    if len(train_idx) < MIN_FRAMES:
        empty.notes = notes
        empty.notes.append("not enough training frames after the holdout split")
        return empty

    train_shifts = [shifts[i] for i in train_idx]
    span = 0
    if train_shifts:
        dys = [s[0] for s in train_shifts]
        dxs = [s[1] for s in train_shifts]
        span = max(max(dys) - min(dys), max(dxs) - min(dxs))
    plane_span = span // 2 if pattern != "MONO" else span
    if plane_span < 1:
        empty.notes = notes
        empty.notes.append("no dither: scene structure is not separable from the flat; no correction applied")
        return empty

    xp, device = active_backend()
    names = plane_names(pattern)
    per_plane: dict[str, np.ndarray] = {}
    dust_masks: dict[str, np.ndarray] = {}
    coverages = []
    fallbacks = 0
    dust_applied = False
    extended_hit = False

    for name in names:
        images = [np.asarray(split_planes(corrected[index], pattern)[name], dtype=np.float32) for index in train_idx]
        plane_shifts = [(0, 0) if pattern == "MONO" else to_plane_shift(*shifts[index]) for index in train_idx]
        fill = _scene_fill(images, plane_shifts)
        if fill >= 0.45:
            notes.append(f"{name}: widest dithers still move {fill:.0%} of pixels; extended emission is not separable from the flat")
            extended_hit = True
            break
        scalar = []
        for image in images:
            level = float(np.nanmedian(image))
            scalar.append((image / level).astype(np.float32) if np.isfinite(level) and level > 0 else image)
        rough, _, fell = tiled_robust_median(scalar, tile_rows=tile_rows, xp=xp)
        fallbacks += fell
        radial_prior = _radial_model(_renorm(np.where(np.isfinite(rough), rough, np.nan)))
        divided = [image / np.maximum(radial_prior, 1e-3) for image in images]
        source, extended = _source_mask(divided, plane_shifts)
        if extended >= FULL_FIELD_FRAC:
            extended_hit = True
            break
        masks = []
        blank_samples = []
        for image, shift in zip(images, plane_shifts):
            mask = ~_project(source, image.shape, shift[0], shift[1], (max(s[0] for s in plane_shifts), max(s[1] for s in plane_shifts)))
            mask &= np.isfinite(image)
            masks.append(mask)
            level = float(np.nanmedian(image[mask])) if np.any(mask) else float(np.nanmedian(image))
            sample = np.full(image.shape, np.nan, dtype=np.float32)
            if np.isfinite(level) and abs(level) > 1e-6:
                sample[mask] = image[mask] / level
            blank_samples.append(sample)
        superflat, counts, fell = tiled_robust_median(blank_samples, tile_rows=tile_rows, xp=xp)
        fallbacks += fell
        coverage = float(np.mean(counts >= MIN_SAMPLES))
        coverages.append(coverage)
        radial_fill = _radial_model(_renorm(np.where(np.isfinite(superflat), superflat, np.nan)))
        filled = np.where(counts >= MIN_SAMPLES, superflat, radial_fill)
        filled = _renorm(np.where(np.isfinite(filled), filled, 1.0).astype(np.float32))
        refined, fell = _iterate(images, masks, filled, xp)
        fallbacks += fell
        # Keep the joint update when it stays a small correction of the masked superflat.
        if float(np.nanmedian(np.abs(refined - filled))) > 0.08:
            notes.append(f"{name}: joint illumination step moved the flat by more than 8 percent; keeping the masked superflat")
            refined = filled
        radial = _radial_model(refined)
        allow_dust = plane_span >= DUST_MIN_SPAN and len(images) >= DUST_MIN_FRAMES
        dust = np.zeros(refined.shape, dtype=bool)
        if allow_dust:
            mid = max(1, len(images) // 2)
            g1, _, _ = tiled_robust_median(blank_samples[:mid], tile_rows=tile_rows, xp=xp)
            g2, _, _ = tiled_robust_median(blank_samples[mid:], tile_rows=tile_rows, xp=xp)
            dust = _confirm_dust(refined, radial, [_renorm(np.where(np.isfinite(g1), g1, radial)),
                                                   _renorm(np.where(np.isfinite(g2), g2, radial))])
            # The masked superflat already carries repeatable dust. Replacing it
            # with the radial polynomial would add model error.
            plane = refined
            dust_applied = True
        else:
            plane = radial
            dust = np.zeros(refined.shape, dtype=bool)
        plane = np.where(np.isfinite(plane) & (plane > 0.02), plane, np.nan)
        if not np.isfinite(plane).any():
            extended_hit = True
            break
        fill_value = float(np.nanmedian(plane))
        plane = _renorm(np.where(np.isfinite(plane), plane, fill_value).astype(np.float32))
        per_plane[name] = plane.astype(np.float32)
        dust_masks[name] = dust

    if extended_hit or not per_plane:
        empty.notes = notes
        empty.notes.append("extended emission fills the field or dithers do not reveal blank sky; no correction applied")
        empty.device = device
        empty.gpu_fallbacks = fallbacks
        empty.additive_kind = model.kind
        return empty
    coverage = float(np.median(coverages)) if coverages else 0.0
    if coverage < COVERAGE_FAIL:
        empty.notes = notes
        empty.notes.append(f"blank-sky coverage {coverage:.2f} is below {COVERAGE_FAIL:.2f}; no correction applied")
        empty.coverage = coverage
        empty.device = device
        empty.gpu_fallbacks = fallbacks
        empty.additive_kind = model.kind
        return empty

    shape = np.asarray(frames[0].data).shape
    flat = join_planes(per_plane, pattern, shape)
    features = _dust_features(per_plane, dust_masks)
    if dust_applied and features:
        confidence = "validated_reusable"
        high = True
        notes.append("dust residuals kept where both frame groups agree and the dither spans them")
    elif dust_applied:
        confidence = "validated_reusable"
        high = True
        notes.append("large dither: masked superflat, no repeatable dust above the threshold")
    else:
        confidence = "provisional_vignetting"
        high = False
        dust_applied = False
        notes.append("dither does not span dust scales; smooth vignetting only, dust not applied")

    holdout = None
    if hold_idx:
        residuals = []
        for index in hold_idx:
            image = corrected[index]
            pred = image / np.maximum(flat, 1e-3)
            planes = split_planes(pred, pattern)
            for plane in planes.values():
                residuals.append(float(np.nanmedian(np.abs(plane - np.nanmedian(plane)))))
        holdout = {
            "frames": len(hold_idx),
            "median_abs_deviation": float(np.median(residuals)) if residuals else None,
            "fitted_on": len(train_idx),
        }
        notes.append(f"withheld {len(hold_idx)} frames from the fit")

    medians = {name: 1.0 for name in per_plane}
    return SyntheticFlatResult(
        flat=flat.astype(np.float32),
        confidence=confidence,
        high_confidence=high and model.high_confidence,
        coverage=coverage,
        notes=notes,
        additive_kind=model.kind,
        dust_features=features,
        dust_applied=bool(dust_applied and features) or (dust_applied and confidence == "validated_reusable"),
        pattern=pattern,
        device=device,
        gpu_fallbacks=fallbacks,
        holdout=holdout,
        plane_medians=medians,
        comparison={"illumination": "division_joint", "plane_subtraction": "not used as the estimator"},
    )


def unconditional_plane_superflat(
    frames: list[Frame],
    *,
    pattern: str = "RGGB",
    additive: AdditiveModel | None = None,
    tile_rows: int = 32,
) -> np.ndarray | None:
    """The plane-before-flat hypothesis: subtract a detector plane from each light, then median.

    Kept only as a comparison. The estimator itself fits illumination inside
    ``L / F``, and does not subtract that plane from the raw light.
    """
    if additive is None:
        additive = zero_additive()
    pattern = normalize_pattern(pattern)
    corrected = []
    for frame in frames:
        image = _subtract(frame, additive)
        if image is None:
            return None
        corrected.append(image)
    xp, _ = active_backend()
    names = plane_names(pattern)
    planes = {}
    for name in names:
        samples = []
        for image in corrected:
            plane = split_planes(image, pattern)[name]
            fit = _fit_plane(plane, np.isfinite(plane))
            # Remove the tilt and leave the level. Subtracting the whole plane
            # (including its mean) drives the residual through zero.
            tilt = fit - float(np.nanmedian(fit))
            resid = plane - tilt
            level = float(np.nanmedian(resid))
            samples.append((resid / level).astype(np.float32) if level else resid)
        med, _, _ = tiled_robust_median(samples, tile_rows=tile_rows, xp=xp)
        planes[name] = _renorm(med)
    return join_planes(planes, pattern, corrected[0].shape)
