"""Star detection and per-frame quality metrics."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import sep

sep.set_extract_pixstack(3_000_000)
sep.set_sub_object_limit(4096)


@dataclass
class StarList:
    x: np.ndarray
    y: np.ndarray
    flux: np.ndarray
    fwhm: np.ndarray
    ecc: np.ndarray
    background: float
    noise: float

    def __len__(self) -> int:
        return int(self.x.size)

    def xy(self, n: int | None = None) -> np.ndarray:
        pts = np.column_stack([self.x, self.y])
        return pts if n is None else pts[:n]


@dataclass
class FrameQuality:
    star_count: int
    fwhm: float
    eccentricity: float
    background: float
    noise: float
    status: str = "accepted"
    reason: str | None = None
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "star_count": self.star_count,
            "fwhm_px": round(self.fwhm, 3),
            "eccentricity": round(self.eccentricity, 3),
            "background": round(self.background, 3),
            "noise": round(self.noise, 4),
            "status": self.status,
            "reason": self.reason,
            "flags": list(self.flags),
        }


def luminance(rgb: np.ndarray) -> np.ndarray:
    if rgb.ndim == 2:
        return np.asarray(rgb, dtype=np.float32)
    return np.asarray(rgb.mean(axis=2), dtype=np.float32)


def detect_stars(image: np.ndarray, thresh: float = 5.0, max_stars: int = 400, min_area: int = 4) -> StarList:
    data = np.ascontiguousarray(image, dtype=np.float32)
    finite = np.isfinite(data)
    if not finite.all():
        fill = float(np.nanmedian(data)) if finite.any() else 0.0
        data = np.ascontiguousarray(np.where(finite, data, fill), dtype=np.float32)
    bkg = sep.Background(data, bw=64, bh=64, fw=3, fh=3)
    resid = np.ascontiguousarray(data - bkg.back(), dtype=np.float32)
    noise = float(bkg.globalrms)
    if noise <= 0:
        noise = float(np.std(resid)) or 1.0
    try:
        objs = sep.extract(resid, thresh, err=noise, minarea=min_area, deblend_cont=0.005)
    except Exception:
        objs = np.zeros(0, dtype=[("x", "f8"), ("y", "f8"), ("flux", "f8"), ("a", "f8"), ("b", "f8"), ("flag", "i4"), ("peak", "f8")])
    empty = np.zeros(0)
    if len(objs) == 0:
        return StarList(empty, empty, empty, empty, empty, float(bkg.globalback), noise)
    a = np.asarray(objs["a"], float)
    b = np.asarray(objs["b"], float)
    flux = np.asarray(objs["flux"], float)
    h, w = data.shape
    x = np.asarray(objs["x"], float)
    y = np.asarray(objs["y"], float)
    edge = 6
    keep = (a > 0.3) & (b > 0.2) & (a < 30) & (flux > 0)
    keep &= (x > edge) & (x < w - edge) & (y > edge) & (y < h - edge)
    a, b, flux, x, y = a[keep], b[keep], flux[keep], x[keep], y[keep]
    order = np.argsort(-flux)[:max_stars]
    a, b, flux, x, y = a[order], b[order], flux[order], x[order], y[order]
    fwhm = 2.3548 * np.sqrt(a * b)
    ecc = np.sqrt(np.clip(1 - (b / np.maximum(a, 1e-6)) ** 2, 0, 1))
    return StarList(x, y, flux, fwhm, ecc, float(bkg.globalback), noise)


def assess(stars: StarList, min_stars: int = 8, max_ecc: float = 0.72, min_fwhm: float = 0.8) -> FrameQuality:
    n = len(stars)
    if n == 0:
        return FrameQuality(0, 0.0, 1.0, stars.background, stars.noise, "rejected", "no stars detected", ["few_stars"])
    # Measure shape on the brighter, well-detected half.
    top = max(5, n // 2)
    fwhm = float(np.median(stars.fwhm[:top]))
    ecc = float(np.median(stars.ecc[:top]))
    q = FrameQuality(n, fwhm, ecc, stars.background, stars.noise)
    if n < min_stars:
        q.status, q.reason = "rejected", f"too few stars ({n})"
        q.flags.append("few_stars")
    elif ecc >= max_ecc:
        q.status, q.reason = "rejected", f"trailed or elongated stars (eccentricity {ecc:.2f})"
        q.flags.append("trail")
    elif fwhm < min_fwhm:
        q.status, q.reason = "rejected", "stars not resolved (hot pixels or noise)"
        q.flags.append("unresolved")
    return q


# ---------------------------------------------------------------- PSF measurement v2 (star size for the leaderboard)
# Plan F5 (FEATURE_PLAN_2026-11-24): `assess()` above decides accept/reject and is unchanged. `measure_psf()` is the
# star-size number the sharpness rating uses. Why a second measurement: sep's isophotal moments of the brightest half
# of the detections (saturated cores included) on debayered, interpolated data read high; on a real 1.28"/px sub
# they gave 6.7". Here:
#   1. one-shot-colour (CFA) frames are measured on 2x2 superpixels (sum of the RGGB cell, no interpolation), mono
#      frames as they are; results are reported in NATIVE sensor pixels;
#   2. stars: sep detections that are unflagged (not blended / truncated), not near saturation, isolated (no other
#      detection within ISOLATION_PX), bright enough (peak >= MIN_PEAK_SNR x noise), from the 10-90 % flux range;
#   3. FWHM per star from a 2-D elliptical Gaussian fit (with a local background term) on a small cutout, the same
#      model Siril's findstar uses by default; HFR (half-flux radius) from sep.flux_radius;
#   4. frame values are medians, with the MAD as the spread.
ISOLATION_PX = 10.0
MIN_PEAK_SNR = 15.0
SAT_FRACTION = 0.8
MAX_PSF_STARS = 60
DETECT_SIGMA = 20.0  # bright-star pass first (0.3 s on a 26 MP superpixel frame vs 3.2 s at 5 sigma) ...
FALLBACK_SIGMA = 5.0  # ... and the faint pass only when it finds fewer than MIN_CANDIDATES (short subs, small scopes)
MIN_CANDIDATES = 30


@dataclass
class PsfResult:
    n: int
    fwhm_px: float | None  # native sensor pixels
    fwhm_mad_px: float | None
    hfr_px: float | None
    ecc: float | None
    round_pct: float | None  # share of measured stars with eccentricity < 0.5
    method: str
    factor: int  # measurement-grid pixel = factor x native pixels (2 for CFA superpixels)
    fwhm_grid_px: float | None = None  # as fitted on the measurement grid, before the superpixel correction

    def to_dict(self, scale_arcsec_px: float | None = None, scale_src: str | None = None) -> dict:
        d = {"n": self.n, "fwhm_px": _r(self.fwhm_px), "fwhm_mad_px": _r(self.fwhm_mad_px), "hfr_px": _r(self.hfr_px),
             "ecc": _r(self.ecc), "round_pct": _r(self.round_pct, 1), "method": self.method, "factor": self.factor, "fwhm_grid_px": _r(self.fwhm_grid_px),
             "scale": _r(scale_arcsec_px, 4),
             "scale_src": (scale_src or "header") if scale_arcsec_px else "none",
             "fwhm_as": _r(self.fwhm_px * scale_arcsec_px) if self.fwhm_px and scale_arcsec_px else None,
             "hfr_as": _r(self.hfr_px * scale_arcsec_px) if self.hfr_px and scale_arcsec_px else None}
        return d


def _r(v, nd: int = 3):
    return None if v is None else round(float(v), nd)


def superpixel(cfa: np.ndarray) -> np.ndarray:
    """2x2 sum of a raw CFA frame (any Bayer order: every cell has R, 2 G, B), no interpolation."""
    a = np.asarray(cfa, dtype=np.float32)
    h, w = (a.shape[0] // 2) * 2, (a.shape[1] // 2) * 2
    a = a[:h, :w]
    return (a[0::2, 0::2] + a[0::2, 1::2] + a[1::2, 0::2] + a[1::2, 1::2]).astype(np.float32)


def _gauss2d(p, xx, yy):
    amp, x0, y0, sx, sy, th, bg = p
    c, s = np.cos(th), np.sin(th)
    dx, dy = xx - x0, yy - y0
    u = (c * dx + s * dy) / sx
    v = (-s * dx + c * dy) / sy
    return amp * np.exp(-0.5 * (u * u + v * v)) + bg


def fit_star(cut: np.ndarray, x0: float, y0: float, sigma0: float) -> tuple[float, float] | None:
    """Elliptical Gaussian fit on a background-subtracted cutout -> (sigma_major, sigma_minor) in grid px, or None."""
    from scipy.optimize import least_squares
    h, w = cut.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    amp0 = float(cut.max() - np.median(cut))
    if amp0 <= 0:
        return None
    p0 = [amp0, x0, y0, sigma0, sigma0, 0.0, float(np.median(cut))]
    lo = [0, x0 - 3, y0 - 3, 0.3, 0.3, -np.pi, -np.inf]
    hi = [np.inf, x0 + 3, y0 + 3, w, h, np.pi, np.inf]
    try:
        res = least_squares(lambda p: (_gauss2d(p, xx, yy) - cut).ravel(), p0, bounds=(lo, hi), max_nfev=200,
                            x_scale="jac")
    except Exception:
        return None
    if not res.success:
        return None
    sx, sy = abs(res.x[3]), abs(res.x[4])
    if not (0.3 < sx < w / 2 and 0.3 < sy < h / 2):
        return None
    return max(sx, sy), min(sx, sy)


def measure_psf(image: np.ndarray, cfa: bool = False, saturation: float | None = None,
                max_stars: int = MAX_PSF_STARS) -> PsfResult:
    """Star size of one frame. ``image``: raw 2-D frame (CFA if ``cfa``) or a 2-D mono / luminance frame.
    ``saturation``: the sensor's clip level in the input's units (None: 0.98 x the frame maximum)."""
    raw = np.asarray(image, dtype=np.float32)
    if raw.ndim == 3:
        raw = raw.mean(axis=2)
        cfa = False
    sat_in = float(saturation) if saturation else float(np.nanmax(raw)) * 0.98
    if cfa:
        a = raw[: (raw.shape[0] // 2) * 2, : (raw.shape[1] // 2) * 2]
        cell_max = np.maximum(np.maximum(a[0::2, 0::2], a[0::2, 1::2]), np.maximum(a[1::2, 0::2], a[1::2, 1::2]))
        grid, factor, method = superpixel(raw), 2, "gauss2d-superpixel"
    else:
        cell_max, grid, factor, method = raw, raw, 1, "gauss2d"
    data = np.ascontiguousarray(np.where(np.isfinite(grid), grid, np.nanmedian(grid)), dtype=np.float32)
    bkg = sep.Background(data, bw=64, bh=64, fw=3, fh=3)
    resid = np.ascontiguousarray(data - bkg.back(), dtype=np.float32)
    noise = float(bkg.globalrms) or float(np.std(resid)) or 1.0
    empty = PsfResult(0, None, None, None, None, None, method, factor)
    objs = None
    for sigma in (DETECT_SIGMA, FALLBACK_SIGMA):
        try:
            objs = sep.extract(resid, sigma, err=noise, minarea=5, deblend_cont=0.005)
        except Exception:
            objs = None
        if objs is not None and len(objs) >= MIN_CANDIDATES:
            break
    if objs is None or len(objs) < 3:
        return empty
    x, y = np.asarray(objs["x"], float), np.asarray(objs["y"], float)
    h, w = resid.shape
    keep = (np.asarray(objs["flag"]) == 0) & (np.asarray(objs["peak"], float) >= MIN_PEAK_SNR * noise)
    keep &= (x > 12) & (x < w - 13) & (y > 12) & (y < h - 13) & (np.asarray(objs["a"], float) < 15)
    from scipy.spatial import cKDTree
    tree = cKDTree(np.column_stack([x, y]))
    d, _ = tree.query(np.column_stack([x, y]), k=2)
    keep &= d[:, 1] > ISOLATION_PX
    # near-saturated stars bloat and flatten: drop any whose brightest native pixel is above SAT_FRACTION of clip
    xi, yi = np.clip(np.round(x).astype(int), 0, w - 1), np.clip(np.round(y).astype(int), 0, h - 1)
    peak_native = np.array([float(cell_max[max(0, b - 2):b + 3, max(0, a_ - 2):a_ + 3].max()) for a_, b in zip(xi, yi)])
    keep &= peak_native < SAT_FRACTION * sat_in
    idx = np.nonzero(keep)[0]
    if idx.size < 3:
        return empty
    flux = np.asarray(objs["flux"], float)[idx]
    lo_q, hi_q = np.quantile(flux, [0.10, 0.90])
    idx = idx[(flux >= lo_q) & (flux <= hi_q)] if idx.size >= 10 else idx
    idx = idx[np.argsort(-np.asarray(objs["flux"], float)[idx])][:max_stars]
    a_axis = np.asarray(objs["a"], float)
    b_axis = np.asarray(objs["b"], float)
    fw, el = [], []
    for i in idx:
        r = int(np.clip(np.ceil(4 * a_axis[i]), 5, 15))
        cx, cy = int(round(x[i])), int(round(y[i]))
        cut = resid[cy - r:cy + r + 1, cx - r:cx + r + 1].astype(np.float64)
        if cut.shape != (2 * r + 1, 2 * r + 1):
            continue
        got = fit_star(cut, x[i] - (cx - r), y[i] - (cy - r), max(0.5, float(np.sqrt(a_axis[i] * b_axis[i]))))
        if got is None:
            continue
        smaj, smin = got
        fw.append(2.3548 * np.sqrt(smaj * smin))
        el.append(np.sqrt(max(0.0, 1 - (smin / smaj) ** 2)))
    if len(fw) < 3:
        return empty
    fw, el = np.asarray(fw), np.asarray(el)
    med = float(np.median(fw))
    mad = float(1.4826 * np.median(np.abs(fw - med)))
    try:
        rr, fl = sep.flux_radius(resid, x[idx], y[idx], np.clip(6.0 * a_axis[idx], 3, 40), 0.5, subpix=5)
        good = (fl == 0) & np.isfinite(rr) & (rr > 0)
        hfr = float(np.median(rr[good])) if good.any() else None
    except Exception:
        hfr = None
    native = superpixel_to_native(med, factor)
    ratio = native / (med * factor) if med > 0 else 1.0
    return PsfResult(int(fw.size), native, mad * factor * ratio, (hfr * factor * ratio) if hfr else None,
                     float(np.median(el)), float(100.0 * np.mean(el < 0.5)), method, factor, med)


def superpixel_to_native(fwhm_grid: float, factor: int) -> float:
    """FWHM measured on factor x factor summed pixels -> native sensor pixels. A pixel integrates the PSF over a box,
    which adds width^2/12 of variance; a superpixel box is ``factor`` native pixels wide, so it adds
    (factor^2 - 1)/12 native px^2 more than the native pixels would. Removed in quadrature (validated against Siril
    findstar on the full-resolution debayered frames, qa/psf_gate)."""
    if factor <= 1:
        return float(fwhm_grid)
    sigma2 = (fwhm_grid * factor / 2.3548) ** 2 - (factor * factor - 1) / 12.0
    return float(2.3548 * np.sqrt(max(sigma2, 0.04)))


def saturation_level(header_info) -> float | None:
    """Sensor clip level in loaded-data units from the FITS header (DATAMAX / SATURATE), else None (frame max)."""
    for k in ("datamax", "saturate"):
        v = getattr(header_info, k, None)
        if v:
            try:
                return float(v)
            except (TypeError, ValueError):
                pass
    return None


# ---------------------------------------------------------------- relative rejection against the rig's own subs (step 2)
# Justin's multi-camera workflow: throw out bad subs (clouds, trails, poor tracking). The absolute checks in assess()
# stay. On top of them, once a member+rig has MIN_RIG_SUBS accepted subs, a new sub is compared with THAT rig's accepted
# subs only (never another rig's: different scopes and cameras have different star counts, FWHM and sky levels).
MIN_RIG_SUBS = 3
REL_MAX_FWHM = 1.5  # FWHM > 1.5 x rig median: soft focus / poor seeing
REL_MIN_STARS = 0.5  # star count < 0.5 x rig median: clouds / haze
REL_BACKGROUND_MADS = 3.0  # background > rig median + 3 MAD: bright sky (clouds, moon, twilight)
# The background limit never sits closer than this fraction of the median, so a rig whose sky barely varies (MAD ~ 0)
# does not reject a normal sub.
REL_BACKGROUND_MIN_FRAC = 0.10


@dataclass
class RigBaseline:
    n: int
    fwhm: float
    star_count: float
    background: float
    background_mad: float

    def to_dict(self) -> dict:
        return {"subs": self.n, "fwhm_px": round(self.fwhm, 3), "star_count": round(self.star_count, 1),
                "background": round(self.background, 3), "background_mad": round(self.background_mad, 4)}


def _mad(values: np.ndarray) -> float:
    return float(np.median(np.abs(values - np.median(values))))


def rig_baseline(qualities: list[dict]) -> RigBaseline | None:
    """Medians of FWHM, star count and background over one member+rig's accepted subs (None if too few)."""
    f, n, b = [], [], []
    for q in qualities:
        if not q:
            continue
        try:
            fw, sc, bg = float(q.get("fwhm_px")), float(q.get("star_count")), float(q.get("background"))
        except (TypeError, ValueError):
            continue
        if not (np.isfinite(fw) and np.isfinite(sc) and np.isfinite(bg)) or fw <= 0:
            continue
        f.append(fw)
        n.append(sc)
        b.append(bg)
    if len(f) < MIN_RIG_SUBS:
        return None
    bb = np.asarray(b, float)
    return RigBaseline(len(f), float(np.median(f)), float(np.median(n)), float(np.median(bb)), _mad(bb))


def background_limit(base: RigBaseline) -> float:
    spread = max(REL_BACKGROUND_MADS * base.background_mad, REL_BACKGROUND_MIN_FRAC * abs(base.background))
    return base.background + spread


def relative_reject(quality: dict, base: RigBaseline | None) -> tuple[str | None, list[str]]:
    """(reason, flags) when this sub is well outside its rig's baseline, else (None, [])."""
    if base is None or not quality:
        return None, []
    try:
        fw, sc, bg = float(quality.get("fwhm_px")), float(quality.get("star_count")), float(quality.get("background"))
    except (TypeError, ValueError):
        return None, []
    reasons, flags = [], []
    if np.isfinite(fw) and base.fwhm > 0 and fw > REL_MAX_FWHM * base.fwhm:
        reasons.append(f"soft or poor tracking: FWHM {fw:.2f} px is over {REL_MAX_FWHM:g}x this rig's median "
                       f"{base.fwhm:.2f} px")
        flags.append("rel_fwhm")
    if np.isfinite(sc) and base.star_count > 0 and sc < REL_MIN_STARS * base.star_count:
        reasons.append(f"clouds or haze: {int(sc)} stars is under {REL_MIN_STARS:g}x this rig's median "
                       f"{base.star_count:.0f}")
        flags.append("rel_stars")
    limit = background_limit(base)
    if np.isfinite(bg) and bg > limit:
        reasons.append(f"bright background: {bg:.1f} is over this rig's median {base.background:.1f} + "
                       f"{REL_BACKGROUND_MADS:g} MAD ({limit:.1f})")
        flags.append("rel_background")
    if not reasons:
        return None, []
    return "; ".join(reasons) + f" ({base.n} accepted subs of this rig)", flags
