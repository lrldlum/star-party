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
