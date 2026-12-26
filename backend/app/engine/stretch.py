"""Applied (non-destructive) stretch for linear stacks.

The linear master is never modified: every function here works on a copy and
returns display-referred data in [0, 1].

Pipeline (each step switchable in ``StretchParams``):
  1. normalize linear data to [0, 1]
  2. background neutralization (per-channel sky to a common level)
  3. color calibration (star white reference, or whole-image average)
  4. stretch: PixInsight-style STF auto stretch (median / MAD -> MTF),
     arcsinh, or generalized hyperbolic (GHS), linked or unlinked
  5. optional saturation boost
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np

from .stars import detect_stars


@dataclass
class StretchParams:
    mode: str = "stf"  # "stf" | "arcsinh" | "ghs" | "linear"
    linked: bool = True
    # STF (PixInsight ScreenTransferFunction defaults)
    shadows_clip: float = -2.8  # in normalized-MAD units from the median
    target_background: float = 0.25
    # arcsinh
    arcsinh_factor: float | None = None  # None = auto so background lands on target_background
    # GHS
    ghs_D: float | None = None  # stretch factor ln(D+1); None = auto
    ghs_b: float = 6.0  # local intensity
    ghs_SP: float | None = None  # symmetry point; None = background level
    ghs_LP: float = 0.0  # shadow protection
    ghs_HP: float = 1.0  # highlight protection
    # color
    background_neutralization: bool = True
    color_calibration: str = "stars"  # "stars" | "average" | "none"
    saturation: float = 1.0
    # manual overrides (normalized 0..1 after step 1); None = auto
    black_point: float | None = None
    midtones: float | None = None
    white_point: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "StretchParams":
        base = cls()
        for k, v in (d or {}).items():
            if not hasattr(base, k):
                raise ValueError(f"unknown stretch parameter {k!r}")
            setattr(base, k, v)
        base.validate()
        return base

    def validate(self) -> None:
        if self.mode not in {"stf", "arcsinh", "ghs", "linear"}:
            raise ValueError("mode must be stf, arcsinh, ghs or linear")
        if self.color_calibration not in {"stars", "average", "none"}:
            raise ValueError("color_calibration must be stars, average or none")
        if not 0.01 <= float(self.target_background) <= 0.6:
            raise ValueError("target_background must be between 0.01 and 0.6")
        if not -10 <= float(self.shadows_clip) <= 0:
            raise ValueError("shadows_clip must be between -10 and 0")
        if not 0 <= float(self.saturation) <= 3:
            raise ValueError("saturation must be between 0 and 3")
        for name in ("black_point", "midtones", "white_point"):
            v = getattr(self, name)
            if v is not None and not 0 <= float(v) <= 1:
                raise ValueError(f"{name} must be between 0 and 1")
        if not 0 <= self.ghs_LP <= 1 or not 0 <= self.ghs_HP <= 1 or self.ghs_LP > self.ghs_HP:
            raise ValueError("ghs_LP/ghs_HP must satisfy 0 <= LP <= HP <= 1")


@dataclass
class StretchReport:
    params: dict
    background_before: list[float]
    background_after: list[float]
    color_gains: list[float]
    color_source: str
    black: list[float]
    midtones: list[float]
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- primitives
def mtf(m, x):
    """Midtones transfer function (PixInsight). MTF(m, m) = 0.5."""
    x = np.asarray(x)
    if x.dtype not in (np.float32, np.float64):
        x = x.astype(np.float64)
    m = np.asarray(m, dtype=x.dtype)
    with np.errstate(all="ignore"):
        y = ((m - 1) * x) / ((2 * m - 1) * x - m)
    y = np.where(x <= 0, 0.0, np.where(x >= 1, 1.0, y))
    return y


def _sample(values: np.ndarray, limit: int = 1_500_000) -> np.ndarray:
    v = values[np.isfinite(values)]
    if v.size > limit:
        v = v[:: v.size // limit + 1]
    return v


def _median_madn(v: np.ndarray) -> tuple[float, float]:
    v = _sample(v)
    if v.size == 0:
        return 0.0, 0.0
    med = float(np.median(v))
    return med, 1.4826 * float(np.median(np.abs(v - med)))


def _sky_level(plane: np.ndarray, tiles: int = 16) -> float:
    """Robust sky: low quartile of tile medians (ignores nebula and stars)."""
    h, w = plane.shape
    th, tw = max(1, h // tiles), max(1, w // tiles)
    meds = []
    for y in range(0, h - th + 1, th):
        for x in range(0, w - tw + 1, tw):
            t = plane[y:y + th, x:x + tw]
            t = t[np.isfinite(t)]
            if t.size > 16:
                meds.append(np.median(t))
    if not meds:
        return float(np.nanmedian(plane))
    return float(np.percentile(meds, 25))


def normalize01(image: np.ndarray) -> tuple[np.ndarray, float, float]:
    data = np.array(image, dtype=np.float32, copy=True)
    finite = np.isfinite(data)
    if not finite.any():
        return np.zeros_like(data), 0.0, 1.0
    lo = float(np.min(data[finite]))
    hi = float(np.percentile(_sample(data), 99.999))
    hi = max(hi, float(np.max(data[finite])) if hi <= lo else hi)
    span = max(hi - lo, 1e-12)
    out = np.clip((data - lo) / span, 0, 1)
    out[~finite] = 0.0
    return out, lo, span


def neutralize_background(rgb: np.ndarray) -> tuple[np.ndarray, list[float], list[float]]:
    sky = [_sky_level(rgb[..., c]) for c in range(3)]
    target = float(np.mean(sky))
    out = rgb.copy()
    for c in range(3):
        out[..., c] = out[..., c] - sky[c] + target
    out = np.clip(out, 0, 1)
    after = [_sky_level(out[..., c]) for c in range(3)]
    return out, sky, after


def _star_photometry(rgb: np.ndarray, max_stars: int = 200) -> np.ndarray | None:
    lum = rgb.mean(axis=2).astype(np.float32)
    try:
        stars = detect_stars(lum, thresh=8.0, max_stars=max_stars)
    except Exception:
        return None
    if len(stars) < 5:
        return None
    h, w = lum.shape
    sat = 0.95
    fluxes = []
    for x, y, f in zip(stars.x, stars.y, stars.fwhm):
        r = max(3.0, 2.0 * f)
        r_in, r_out = r * 1.8, r * 3.0
        x0, x1 = int(max(0, x - r_out - 1)), int(min(w, x + r_out + 2))
        y0, y1 = int(max(0, y - r_out - 1)), int(min(h, y + r_out + 2))
        patch = rgb[y0:y1, x0:x1]
        yy, xx = np.mgrid[y0:y1, x0:x1]
        rr = np.hypot(xx - x, yy - y)
        ap, ann = rr <= r, (rr >= r_in) & (rr <= r_out)
        if ap.sum() < 5 or ann.sum() < 10:
            continue
        if patch[ap].max() >= sat:  # saturated star has no color information
            continue
        vals = []
        for c in range(3):
            sky = np.median(patch[..., c][ann])
            vals.append(float(np.sum(patch[..., c][ap] - sky)))
        if min(vals) > 0:
            fluxes.append(vals)
    if len(fluxes) < 5:
        return None
    return np.asarray(fluxes)


def color_calibrate(rgb: np.ndarray, method: str = "stars") -> tuple[np.ndarray, list[float], str]:
    """Scale R and B (about the sky level) so the white reference is neutral.

    "stars": median per-star R/G and B/G aperture flux ratios (unsaturated
    stars as a broadband white reference, like PCC's average-star fallback).
    "average": whole-image background-subtracted mean.
    """
    if method == "none":
        return rgb, [1.0, 1.0, 1.0], "none"
    sky = np.array([_sky_level(rgb[..., c]) for c in range(3)])
    gains = None
    source = method
    if method == "stars":
        fl = _star_photometry(rgb)
        if fl is not None:
            ratios = np.median(fl / fl[:, 1:2], axis=0)
            gains = 1.0 / np.maximum(ratios, 1e-6)
        else:
            source = "average (too few unsaturated stars)"
    if gains is None:
        signal = np.array([np.nanmean(np.clip(rgb[..., c] - sky[c], 0, None)) for c in range(3)])
        if signal[1] <= 0 or np.any(signal <= 0):
            return rgb, [1.0, 1.0, 1.0], "none (no signal)"
        gains = signal[1] / signal
    gains = np.clip(gains, 0.2, 5.0)
    out = rgb.copy()
    for c in range(3):
        out[..., c] = (out[..., c] - sky[c]) * gains[c] + sky[c]
    # Keep the brightest channel inside [0, 1] without clipping color.
    peak = float(np.percentile(_sample(out), 99.999))
    if peak > 1:
        out = sky.mean() + (out - sky.mean()) / peak
    return np.clip(out, 0, 1), [float(g) for g in gains], source


def stf_params(plane_or_planes, shadows_clip: float, target: float) -> tuple[float, float]:
    """Auto STF (black point c0, midtones m) from median and normalized MAD."""
    med, madn = plane_or_planes
    if madn <= 0:
        c0 = 0.0
    else:
        c0 = float(np.clip(med + shadows_clip * madn, 0, 1))
    m = float(mtf(target, np.clip(med - c0, 0, 1)))
    if not np.isfinite(m) or m <= 0:
        m = 0.5
    return c0, float(np.clip(m, 1e-6, 1 - 1e-6))


def ghs_transform(x, D: float, b: float, SP: float, LP: float = 0.0, HP: float = 1.0):
    """Generalized hyperbolic stretch (Payne & Cranfield), normalized so T(0)=0, T(1)=1."""
    x = np.asarray(x, dtype=np.float64)
    if D <= 0:
        return x.copy()
    Dp = np.exp(D) - 1.0

    def base(u):
        # u >= 0 distance from SP
        if b == -1:
            return np.log1p(Dp * u)
        if b < 0:
            return (1 - np.power(np.maximum(1 - b * Dp * u, 1e-12), (b + 1) / b)) / (Dp * (b + 1))
        if b == 0:
            return 1 - np.exp(-Dp * u)
        return 1 - np.power(1 + b * Dp * u, -1.0 / b)

    def dbase(u):
        if b == -1:
            return Dp / (1 + Dp * u)
        if b < 0:
            return np.power(np.maximum(1 - b * Dp * u, 1e-12), 1.0 / b)
        if b == 0:
            return Dp * np.exp(-Dp * u)
        return Dp * np.power(1 + b * Dp * u, -(1.0 + b) / b)

    def T(v):
        v = np.asarray(v, dtype=np.float64)
        out = np.empty_like(v)
        mid = (v >= LP) & (v <= HP)
        hi_side = mid & (v >= SP)
        lo_side = mid & (v < SP)
        out[hi_side] = base(v[hi_side] - SP)
        out[lo_side] = -base(SP - v[lo_side])
        # Linear protection segments keep slope continuity at LP and HP.
        if (v < LP).any():
            t_lp = -base(SP - LP) if LP < SP else base(LP - SP)
            s_lp = dbase(abs(SP - LP))
            out[v < LP] = t_lp + s_lp * (v[v < LP] - LP)
        if (v > HP).any():
            t_hp = base(HP - SP) if HP >= SP else -base(SP - HP)
            s_hp = dbase(abs(HP - SP))
            out[v > HP] = t_hp + s_hp * (v[v > HP] - HP)
        return out

    t0, t1 = T(np.array([0.0]))[0], T(np.array([1.0]))[0]
    return np.clip((T(x) - t0) / max(t1 - t0, 1e-12), 0, 1)


def _solve_monotone(fn, target: float, lo: float, hi: float, iters: int = 60) -> float:
    """Find p in [lo, hi] with fn(p) ~= target, fn increasing in p."""
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        if fn(mid) < target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _maybe_mps_curve(xr, mode, midtone, beta, cpu_fn):
    from . import gpu
    kind, mods = gpu.accelerator()
    if kind != "mps" or not mods:
        return cpu_fn()
    from . import gpu_mps
    return gpu.run("stretch", lambda torch, _nd: gpu_mps.stretch_plane(torch, xr, mode, midtone, beta), cpu_fn)


def _stretch_plane(x: np.ndarray, med: float, madn: float, p: StretchParams) -> tuple[np.ndarray, float, float]:
    c0, m = stf_params((med, madn), p.shadows_clip, p.target_background)
    if p.black_point is not None:
        c0 = float(p.black_point)
    white = float(p.white_point) if p.white_point is not None else 1.0
    span = max(white - c0, 1e-9)
    xr = np.clip((x - c0) / span, 0, 1)
    bg = float(np.clip((med - c0) / span, 0, 1))
    if p.mode == "stf":
        if p.midtones is not None:
            m = float(p.midtones)
        return _maybe_mps_curve(xr, "stf", m, 0.0, lambda: mtf(m, xr)), c0, m
    if p.mode == "linear":
        return _maybe_mps_curve(xr, "linear", 0.5, 0.0, lambda: xr), c0, 0.5
    if p.mode == "arcsinh":
        beta = p.arcsinh_factor
        if beta is None:
            beta = _solve_monotone(lambda q: np.arcsinh(q * bg) / np.arcsinh(q), p.target_background, 1e-3, 1e6) if bg > 0 else 50.0
        curve = lambda: np.arcsinh(beta * xr) / np.arcsinh(beta)
        return _maybe_mps_curve(xr, "arcsinh", 0.0, float(beta), curve), c0, float(beta)
    if p.mode == "ghs":
        sp = bg if p.ghs_SP is None else float(p.ghs_SP)
        D = p.ghs_D
        if D is None:
            D = _solve_monotone(lambda d: float(ghs_transform(np.array([bg * 1.0 + 1e-9]), d, p.ghs_b, sp, p.ghs_LP, p.ghs_HP)[0]),
                                p.target_background, 0.0, 20.0) if bg > 0 else 5.0
        return ghs_transform(xr, D, p.ghs_b, sp, p.ghs_LP, p.ghs_HP), c0, float(D)
    raise ValueError(p.mode)


def _saturate(rgb: np.ndarray, amount: float) -> np.ndarray:
    if abs(amount - 1.0) < 1e-6:
        return rgb
    lum = rgb.mean(axis=2, keepdims=True)
    return np.clip(lum + (rgb - lum) * amount, 0, 1)


def apply_stretch(image: np.ndarray, params: StretchParams | None = None) -> tuple[np.ndarray, StretchReport]:
    """Return (display image float64 in [0,1], report). ``image`` is not modified."""
    p = params or StretchParams()
    p.validate()
    data = np.asarray(image)
    mono = data.ndim == 2
    rgb = np.repeat(data[..., None], 3, axis=2) if mono else data[..., :3]
    work, _, _ = normalize01(rgb)
    notes: list[str] = []
    bg_before = [_sky_level(work[..., c]) for c in range(3)]
    bg_after = list(bg_before)
    gains = [1.0, 1.0, 1.0]
    source = "none"
    if not mono and p.background_neutralization:
        work, bg_before, bg_after = neutralize_background(work)
    if not mono and p.color_calibration != "none":
        work, gains, source = color_calibrate(work, p.color_calibration)
        if p.background_neutralization:
            work, _, bg_after = neutralize_background(work)
    blacks, mids = [], []
    out = np.empty_like(work)
    if p.linked or mono:
        stats = [_median_madn(work[..., c]) for c in range(3)]
        med = float(np.mean([s[0] for s in stats]))
        madn = float(np.mean([s[1] for s in stats]))
        if p.mode == "arcsinh":
            # Color-preserving: stretch luminance, scale RGB by the same ratio.
            lum = work.mean(axis=2)
            s_lum, c0, m = _stretch_plane(lum, med, madn, p)
            span = max((p.white_point if p.white_point is not None else 1.0) - c0, 1e-9)
            base = np.clip((lum - c0) / span, 0, 1)
            with np.errstate(all="ignore"):
                ratio = np.where(base > 1e-9, s_lum / base, 0.0)
            out = np.clip(np.clip((work - c0) / span, 0, 1) * ratio[..., None], 0, 1)
            blacks, mids = [c0] * 3, [m] * 3
        else:
            for c in range(3):
                out[..., c], c0, m = _stretch_plane(work[..., c], med, madn, p)
                blacks.append(c0)
                mids.append(m)
    else:
        for c in range(3):
            med, madn = _median_madn(work[..., c])
            out[..., c], c0, m = _stretch_plane(work[..., c], med, madn, p)
            blacks.append(c0)
            mids.append(m)
        notes.append("unlinked: each channel stretched on its own statistics")
    if not mono:
        out = _saturate(out, float(p.saturation))
    if mono:
        out = out[..., :1].repeat(3, axis=2)
    report = StretchReport(
        params=p.to_dict(),
        background_before=[float(v) for v in bg_before],
        background_after=[float(v) for v in bg_after],
        color_gains=gains,
        color_source=source,
        black=[float(v) for v in blacks],
        midtones=[float(v) for v in mids],
        notes=notes,
    )
    return np.clip(out, 0, 1), report


def channel_balance(display: np.ndarray) -> dict:
    """Median background and its green excess, for tests and the API."""
    sky = [_sky_level(display[..., c]) for c in range(3)]
    return {
        "sky_rgb": [round(float(v), 4) for v in sky],
        "green_excess": round(float(sky[1] - 0.5 * (sky[0] + sky[2])), 4),
    }


# ----------------------------------------------------------------------------------------------- live preview
LIVE_TARGET_BACKGROUND = 0.14
LIVE_SHADOWS_CLIP = -2.6
LIVE_BG_CHROMA_DAMP = 0.45


def _tile_sky(plane: np.ndarray, gy: int, gx: int):
    """Sky level per tile (median of the tile without its stars) with the tile centres; NaN where empty."""
    h, w = plane.shape
    g = np.full((gy, gx), np.nan)
    for i in range(gy):
        for j in range(gx):
            t = plane[i * h // gy:(i + 1) * h // gy, j * w // gx:(j + 1) * w // gx]
            t = t[np.isfinite(t)]
            if t.size < 32:
                continue
            med = float(np.median(t))
            madn = 1.4826 * float(np.median(np.abs(t - med)))
            sky = t[t < med + 2.0 * madn] if madn > 0 else t
            g[i, j] = float(np.median(sky)) if sky.size else med
    return g


def _radial_terms(y, x):
    r2 = x * x + y * y
    return [np.ones_like(x), x, y, x * y, x * x - y * y, r2, r2 * r2, r2 * r2 * r2]


def _radial_model(plane: np.ndarray, gy: int = 16, gx: int = 24) -> np.ndarray:
    """Vignetting + gradient: a + tilt + saddle + r^2, r^4, r^6, fitted robustly to the tile skies (tiles that
    stand ABOVE the fit, i.e. the object, are rejected over a few rounds). Extrapolates sensibly to the corners."""
    h, w = plane.shape
    g = _tile_sky(plane, gy, gx)
    ii, jj = np.nonzero(np.isfinite(g))
    if ii.size < 12:
        return np.full(plane.shape, float(np.nanmedian(g)) if np.isfinite(g).any() else 0.0, np.float32)
    ys = ((ii + 0.5) * h / gy - h / 2) / (w / 2)
    xs = ((jj + 0.5) * w / gx - w / 2) / (w / 2)
    vs = g[ii, jj]
    A = np.stack(_radial_terms(ys, xs), axis=1)
    keep = np.ones(vs.size, bool)
    coef = np.linalg.lstsq(A, vs, rcond=None)[0]
    for _ in range(5):
        coef = np.linalg.lstsq(A[keep], vs[keep], rcond=None)[0]
        res = vs - A @ coef
        sd = 1.4826 * float(np.median(np.abs(res[keep]))) or 1e-12
        new = res < 2.5 * sd
        if new.sum() < A.shape[1] + 4 or (new == keep).all():
            break
        keep = new
    yy = ((np.arange(h) + 0.5 - h / 2) / (w / 2))[:, None]
    xx = ((np.arange(w) + 0.5 - w / 2) / (w / 2))[None, :]
    return sum(c * t for c, t in zip(coef, _radial_terms(yy, xx))).astype(np.float32)


def _residual_grid_model(plane: np.ndarray, gy: int = 12, gx: int = 18, sigma: float = 1.2) -> np.ndarray:
    """What the radial fit leaves (off-centre glow, patchy gradient): a coarse tile grid, object tiles replaced by
    their neighbourhood, smoothed, cubic-upsampled."""
    from scipy.ndimage import gaussian_filter, median_filter, zoom

    h, w = plane.shape
    g = _tile_sky(plane, gy, gx)
    if not np.isfinite(g).any():
        return np.zeros(plane.shape, np.float32)
    g = np.where(np.isfinite(g), g, np.nanmedian(g))
    for _ in range(3):
        ref = median_filter(g, size=5, mode="nearest")
        d = g - ref
        sd = 1.4826 * float(np.median(np.abs(d))) or 1e-12
        bad = d > 2.5 * sd
        if not bad.any():
            break
        g = np.where(bad, ref, g)
    g = gaussian_filter(g, sigma, mode="nearest")
    m = zoom(g, (h / gy, w / gx), order=3, mode="nearest", grid_mode=True)
    out = np.empty(plane.shape, np.float32)
    out[: m.shape[0], : m.shape[1]] = m[:h, :w]
    if m.shape[0] < h:
        out[m.shape[0]:] = out[m.shape[0] - 1]
    if m.shape[1] < w:
        out[:, m.shape[1]:] = out[:, m.shape[1] - 1: m.shape[1]]
    return out


def background_model(plane: np.ndarray) -> np.ndarray:
    """Smooth sky model of one channel (what flats + gradient removal would take out): radial vignetting fit plus
    a coarse residual grid. Tuned on Justin's uncalibrated IC 342 subs (2600MC): flat sky, galaxy kept."""
    r = _radial_model(plane)
    return r + _residual_grid_model(plane - r)


def background_models_rgb(rgb: np.ndarray, finite: np.ndarray | None = None,
                          rad_gy: int = 16, rad_gx: int = 24,
                          res_gy: int = 12, res_gx: int = 18,
                          res_sigma: float = 1.2) -> list[np.ndarray]:
    """Smooth per-channel sky models fitted with ONE shared RGB object-rejection mask.

    Using identical tile masks across R, G, and B prevents one channel from masking an
    off-centre gradient lobe while another fits it, which otherwise creates green/magenta
    chromatic halo rings after stretching.
    """
    from scipy.ndimage import gaussian_filter, median_filter, zoom

    h, w = rgb.shape[:2]
    fin = np.isfinite(rgb).all(axis=2) if finite is None else finite
    planes = []
    for c in range(3):
        p = rgb[..., c].astype(np.float32, copy=True)
        p[~fin] = float(np.median(p[fin])) if fin.any() else 0.0
        planes.append(p)

    # 1. Joint-masked radial + gradient polynomial fit
    g_rad = [_tile_sky(np.where(fin, planes[c], np.nan), rad_gy, rad_gx) for c in range(3)]
    valid = np.isfinite(g_rad[0]) & np.isfinite(g_rad[1]) & np.isfinite(g_rad[2])
    ii, jj = np.nonzero(valid)
    if ii.size < 12:
        rad_models = [
            np.full((h, w), float(np.nanmedian(g_rad[c])) if np.isfinite(g_rad[c]).any() else 0.0, np.float32)
            for c in range(3)
        ]
    else:
        ys = ((ii + 0.5) * h / rad_gy - h / 2) / (w / 2)
        xs = ((jj + 0.5) * w / rad_gx - w / 2) / (w / 2)
        A = np.stack(_radial_terms(ys, xs), axis=1)
        vs_list = [g_rad[c][ii, jj] for c in range(3)]
        keep = np.ones(ii.size, bool)
        for _ in range(5):
            max_z = np.zeros(ii.size, dtype=np.float64)
            for c in range(3):
                coef = np.linalg.lstsq(A[keep], vs_list[c][keep], rcond=None)[0]
                res = vs_list[c] - A @ coef
                sd = 1.4826 * float(np.median(np.abs(res[keep]))) or 1e-12
                max_z = np.maximum(max_z, res / sd)
            new = max_z < 2.5
            if new.sum() < A.shape[1] + 4 or (new == keep).all():
                break
            keep = new
        yy = ((np.arange(h) + 0.5 - h / 2) / (w / 2))[:, None]
        xx = ((np.arange(w) + 0.5 - w / 2) / (w / 2))[None, :]
        T_full = _radial_terms(yy, xx)
        rad_models = []
        for c in range(3):
            coef = np.linalg.lstsq(A[keep], vs_list[c][keep], rcond=None)[0]
            rad_models.append(sum(k * t for k, t in zip(coef, T_full)).astype(np.float32))

    # 2. Joint-masked smooth residual grid
    res_planes = [planes[c] - rad_models[c] for c in range(3)]
    gs = [_tile_sky(np.where(fin, res_planes[c], np.nan), res_gy, res_gx) for c in range(3)]
    if not all(np.isfinite(g).any() for g in gs):
        return rad_models
    gs = [np.where(np.isfinite(g), g, float(np.nanmedian(g))) for g in gs]

    gnorm = np.zeros_like(gs[0], dtype=np.float64)
    for g in gs:
        med = float(np.median(g))
        sd = 1.4826 * float(np.median(np.abs(g - med))) or 1e-12
        gnorm += (g - med) / sd
    gnorm /= 3.0

    bad_total = np.zeros_like(gnorm, dtype=bool)
    gwork = gnorm.copy()
    for _ in range(4):
        ref = median_filter(gwork, size=5, mode="nearest")
        d = gwork - ref
        sd = 1.4826 * float(np.median(np.abs(d))) or 1e-12
        bad = d > 2.5 * sd
        if not bad.any():
            break
        bad_total |= bad
        gwork = np.where(bad, ref, gwork)

    models: list[np.ndarray] = []
    for c in range(3):
        g = gs[c].copy()
        if bad_total.any():
            for _ in range(8):
                ref = median_filter(g, size=5, mode="nearest")
                g = np.where(bad_total, ref, g)
        g = gaussian_filter(g, res_sigma, mode="nearest")
        m = zoom(g, (h / res_gy, w / res_gx), order=3, mode="nearest", grid_mode=True)
        out_m = np.empty((h, w), np.float32)
        out_m[: m.shape[0], : m.shape[1]] = m[:h, :w]
        if m.shape[0] < h:
            out_m[m.shape[0]:] = out_m[m.shape[0] - 1]
        if m.shape[1] < w:
            out_m[:, m.shape[1]:] = out_m[:, m.shape[1] - 1: m.shape[1]]
        models.append((rad_models[c] + out_m).astype(np.float32))
    return models


def _damp_sky_chroma(display: np.ndarray, finite: np.ndarray | None, amount: float,
                     lum_med: float | None = None, lum_mad: float | None = None) -> tuple[np.ndarray, float, float]:
    """Gently desaturate low-level sky background chroma noise while leaving stars, galaxies,
    and nebulae above the sky at full colour saturation."""
    if amount <= 0:
        return display, float(lum_med or 0.0), float(lum_mad or 0.0)
    lum = (0.2126 * display[..., 0] + 0.7152 * display[..., 1] + 0.0722 * display[..., 2]).astype(np.float32)
    if lum_med is None or lum_mad is None:
        sample = lum[finite] if finite is not None and finite.any() else lum
        lum_med, lum_mad = _median_madn(sample)
    if lum_mad <= 1e-6:
        return display, float(lum_med), float(lum_mad)
    w_sig = np.clip((lum - (lum_med + 1.2 * lum_mad)) / max(3.5 * lum_mad, 1e-4), 0.0, 1.0)
    w_sig = w_sig * w_sig * (3.0 - 2.0 * w_sig)  # smoothstep from sky (0) to signal (1)
    sat = (1.0 - float(amount) * (1.0 - w_sig)).astype(np.float32)
    out = lum[..., None] + (display - lum[..., None]) * sat[..., None]
    np.clip(out, 0, 1, out=out)
    return out, float(lum_med), float(lum_mad)


def live_autostretch(image: np.ndarray, target: float = LIVE_TARGET_BACKGROUND,
                     shadows_clip: float = LIVE_SHADOWS_CLIP,
                     flatten: bool = True,
                     bg_chroma_damp: float = LIVE_BG_CHROMA_DAMP) -> tuple[np.ndarray, dict]:
    """The Live view look, the same on every refresh whatever calibration the stack has (none, darks, flats, all):

    1. jointly-masked per-channel smooth sky model (vignetting / gradient) so R, G and B never diverge on
       off-centre gradients, put back at each channel's sky median;
    2. background neutralization + gentle STF per channel (black point at median - 2.6 * MAD, midtones so the
       sky lands on ``target`` (0.14) in R, G and B alike — dark natural space without crushing faint arms);
    3. subtle sky-only chroma damping so dark-sky read/shot noise stays neutral while stars and DSOs keep full colour.
    Returns (display float32 HxWx3 in [0, 1], report)."""
    data = np.asarray(image, dtype=np.float32)
    mono = data.ndim == 2
    rgb = np.repeat(data[..., None], 3, axis=2) if mono else data[..., :3]
    finite = np.isfinite(rgb).all(axis=2)
    out = np.zeros(rgb.shape, dtype=np.float32)
    report = {"mode": "live_stf", "target_background": target, "shadows_clip": shadows_clip,
              "flatten": flatten, "bg_chroma_damp": 0.0 if mono else float(bg_chroma_damp),
              "black": [], "midtones": [], "sky": [],
              "lo": [], "span": [], "offset": [], "src_med": [], "src_madn": []}
    models: list[np.ndarray] = []
    if finite.any() and flatten:
        if mono:
            p0 = rgb[..., 0].astype(np.float32, copy=True)
            p0[~finite] = float(np.median(p0[finite]))
            m0 = background_model(np.where(finite, p0, np.nan)).astype(np.float32)
            models = [m0, m0, m0]
        else:
            models = background_models_rgb(rgb, finite=finite)

    for c in range(3):
        p = rgb[..., c].astype(np.float32, copy=True)
        if not finite.any():
            break
        fill = float(np.median(p[finite]))
        p[~finite] = fill
        smed, smad = _median_madn(p[finite])
        report["src_med"].append(smed)
        report["src_madn"].append(smad)
        offset = 0.0
        if flatten and len(models) == 3:
            model = models[c]
            offset = float(np.median(model[finite]))
            p = p - model + offset
        v = p[finite]
        lo, hi = float(np.min(v)), float(np.percentile(_sample(v), 99.995))
        span = max(hi - lo, 1e-12)
        x = np.clip((p - lo) / span, 0, 1)
        med, madn = _median_madn(x[finite])
        c0 = float(np.clip(med + shadows_clip * madn, 0, med)) if madn > 0 else 0.0
        bg = (med - c0) / max(1 - c0, 1e-9)
        m = float(mtf(target, bg)) if 0 < bg < 1 else 0.5
        m = float(np.clip(m if np.isfinite(m) else 0.5, 1e-6, 1 - 1e-6))
        xr = np.clip((x - c0) / max(1 - c0, 1e-9), 0, 1)
        out[..., c] = _maybe_mps_curve(xr, "stf", m, 0.0, lambda xr=xr, m=m: mtf(m, xr))
        report["black"].append(c0)
        report["midtones"].append(m)
        report["sky"].append(med)
        report["lo"].append(lo)
        report["span"].append(span)
        report["offset"].append(offset)

    if finite.any() and not mono and bg_chroma_damp > 0:
        out, lmed, lmad = _damp_sky_chroma(out, finite, bg_chroma_damp)
        report["lum_med"] = lmed
        report["lum_mad"] = lmad

    out[~finite] = 0.0
    if models and len(models) == 3:
        report["_models"] = np.stack(models)  # popped by the caller (saved next to preview.png, not in the manifest)
    return np.clip(out, 0, 1), report


def apply_live_stf_full(image: np.ndarray, stf: dict, models: np.ndarray | None) -> tuple[np.ndarray, dict]:
    """QA e8cd59c P2-E: the full-resolution zoom with the Live preview's EXACT stretch (same sky model, black point,
    midtones per channel, and sky chroma damping), so zooming in never changes brightness or colour."""
    from scipy.ndimage import zoom as _zoom

    data = np.asarray(image, dtype=np.float32)
    rgb = np.repeat(data[..., None], 3, axis=2) if data.ndim == 2 else data[..., :3]
    H, W = rgb.shape[:2]
    out = np.zeros(rgb.shape, dtype=np.float32)
    ph, pw = (models.shape[1], models.shape[2]) if models is not None else (max(1, H // 5), max(1, W // 5))
    f = max(1, int(round(min(H / ph, W / pw))))
    h, w = (H // f) * f, (W // f) * f
    small = rgb[:h, :w].reshape(h // f, f, w // f, f, 3).mean(axis=(1, 3), dtype=np.float32) if f > 1 else rgb
    report = {"mode": "live_stf_exact", "factor": f, "gain": [], "bias": []}
    for c in range(3):
        sp = small[..., c]
        fin = np.isfinite(sp)
        med, madn = _median_madn(sp[fin])
        a = (stf["src_madn"][c] / madn) if madn > 0 and stf["src_madn"][c] > 0 else 1.0
        b = stf["src_med"][c] - a * med
        report["gain"].append(float(a))
        report["bias"].append(float(b))
        lo, span, offset = stf["lo"][c], max(stf["span"][c], 1e-12), stf["offset"][c]
        c0, m = stf["black"][c], stf["midtones"][c]
        x = np.nan_to_num(rgb[..., c], nan=float(med)) * a + b
        if models is not None:
            big = _zoom(models[c], (H / models.shape[1], W / models.shape[2]), order=1)[:H, :W]
            if big.shape != (H, W):
                big = np.pad(big, ((0, H - big.shape[0]), (0, W - big.shape[1])), mode="edge")
            x = x - big + offset
            del big
        x = (x - lo) / span
        np.clip(x, 0, 1, out=x)
        x = (x - c0) / max(1 - c0, 1e-9)
        # Soft black point: at 1:1 the sky noise is ~factor x the preview's, so a hard clip at the preview's black
        # point zeroed 5-15 % of the pixels (one channel at 0 = coloured speckle). A softplus toe of width bg/4 keeps
        # them just above black and moves the sky median by < 1 %.
        bg = (stf["sky"][c] - c0) / max(1 - c0, 1e-9) if stf.get("sky") else 0.0
        tw = max(bg / 4.0, 1e-4)
        x = np.where(x < 4 * tw, tw * np.log1p(np.exp(np.minimum(x, 4 * tw) / tw)), x).astype(np.float32)
        np.clip(x, 0, 1, out=x)
        out[..., c] = mtf(m, x)
        del x
    damp = float(stf.get("bg_chroma_damp") or 0.0)
    if damp > 0:
        out, _, _ = _damp_sky_chroma(out, None, damp, lum_med=stf.get("lum_med"), lum_mad=stf.get("lum_mad"))
    return np.clip(out, 0, 1, out=out), report


FULL_BLACK_FLOOR = 3.0 / 255.0  # QA 263bb4b P3: full.jpg's darkest value, the same in R, G and B


def black_floor(display: np.ndarray, floor: float = FULL_BLACK_FLOOR) -> np.ndarray:
    """Lift the display's black to ``floor`` in all three channels alike (in place): at 1:1 the sky noise reaches
    the black point and a channel at 0 shows as coloured speckle (3.1 % of full.jpg pixels in QA 263bb4b). A common
    floor keeps every channel above 0 after 8-bit/JPEG and leaves the black neutral."""
    display *= (1.0 - floor)
    display += floor
    return display


def live_autostretch_full(image: np.ndarray, factor: int, target: float = LIVE_TARGET_BACKGROUND,
                          shadows_clip: float = LIVE_SHADOWS_CLIP,
                          bg_chroma_damp: float = LIVE_BG_CHROMA_DAMP) -> tuple[np.ndarray, dict]:
    """The Live view look at FULL resolution (fullscreen zoom to 1:1 sensor pixels), matching the small preview:
    the sky model, black point and midtones are measured on a ``factor``x block-averaged copy (what the Live view
    shows) and applied to every pixel, so zooming in changes detail, not brightness or colour."""
    from scipy.ndimage import zoom as _zoom

    data = np.asarray(image, dtype=np.float32)
    mono = data.ndim == 2
    rgb = np.repeat(data[..., None], 3, axis=2) if mono else data[..., :3]
    H, W = rgb.shape[:2]
    f = max(1, int(factor))
    h, w = (H // f) * f, (W // f) * f
    small = rgb[:h, :w].reshape(h // f, f, w // f, f, 3).mean(axis=(1, 3), dtype=np.float32) if f > 1 else rgb
    sfin = np.isfinite(small).all(axis=2)
    out = np.zeros(rgb.shape, dtype=np.float32)
    report = {"mode": "live_stf_full", "factor": f, "target_background": target,
              "black": [], "midtones": []}
    models: list[np.ndarray] = []
    if sfin.any():
        if mono:
            p0 = small[..., 0].astype(np.float32, copy=True)
            p0[~sfin] = float(np.median(p0[sfin]))
            m0 = background_model(np.where(sfin, p0, np.nan)).astype(np.float32)
            models = [m0, m0, m0]
        else:
            models = background_models_rgb(small, finite=sfin)

    for c in range(3):
        if not sfin.any():
            break
        sp = small[..., c].astype(np.float32, copy=True)
        sp[~sfin] = float(np.median(sp[sfin]))
        model = models[c]
        offset = float(np.median(model[sfin]))
        sp = sp - model + offset
        v = sp[sfin]
        lo, hi = float(np.min(v)), float(np.percentile(_sample(v), 99.995))
        span = max(hi - lo, 1e-12)
        xs = np.clip((sp - lo) / span, 0, 1)
        med, madn = _median_madn(xs[sfin])
        c0 = float(np.clip(med + shadows_clip * madn, 0, med)) if madn > 0 else 0.0
        bg = (med - c0) / max(1 - c0, 1e-9)
        m = float(mtf(target, bg)) if 0 < bg < 1 else 0.5
        m = float(np.clip(m if np.isfinite(m) else 0.5, 1e-6, 1 - 1e-6))
        big = _zoom(model.astype(np.float32), (H / model.shape[0], W / model.shape[1]), order=1)[:H, :W]
        if big.shape != (H, W):
            big = np.pad(big, ((0, H - big.shape[0]), (0, W - big.shape[1])), mode="edge")
        p = rgb[..., c]
        x = (np.nan_to_num(p, nan=lo) - big + offset - lo) / span
        np.clip(x, 0, 1, out=x)
        x = (x - c0) / max(1 - c0, 1e-9)
        np.clip(x, 0, 1, out=x)
        out[..., c] = mtf(m, x)
        del big, x
        report["black"].append(c0)
        report["midtones"].append(m)
    if sfin.any() and not mono and bg_chroma_damp > 0:
        out, _, _ = _damp_sky_chroma(out, None, bg_chroma_damp)
    return np.clip(out, 0, 1, out=out), report
