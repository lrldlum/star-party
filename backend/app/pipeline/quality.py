"""Star-based quality: count, FWHM, eccentricity, background, trail flag."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

try:
    import sep
except Exception:  # pragma: no cover - import guard for odd platforms
    sep = None


@dataclass
class Quality:
    star_count: int
    fwhm_px: float
    eccentricity: float
    background: float
    rms: float
    snr: float
    flags: list[str] = field(default_factory=list)
    status: str = "accepted"
    reason: str | None = None


def _empty(reason: str) -> Quality:
    return Quality(0, 0.0, 0.0, 0.0, 0.0, 0.0, flags=["few_stars"], status="rejected", reason=reason)


def score_luminance(image: np.ndarray) -> Quality:
    data = np.ascontiguousarray(image, dtype=np.float32)
    if data.ndim != 2 or data.size < 64 or sep is None:
        return _empty("unreadable frame")
    finite = np.isfinite(data)
    if int(finite.sum()) < data.size * 0.8:
        data = np.where(finite, data, np.nanmedian(data))
    data = np.ascontiguousarray(data, dtype=np.float32)
    try:
        background = sep.Background(data)
    except Exception:
        return _empty("background failed")
    residual = np.ascontiguousarray(data - background.back(), dtype=np.float32)
    rms = float(background.globalrms or 0.0)
    level = float(background.globalback)
    if rms <= 0:
        return _empty("no noise estimate")
    try:
        objects = sep.extract(residual, thresh=7.0, err=rms, minarea=5)
    except Exception:
        return _empty("star detection failed")
    if objects is None or len(objects) == 0:
        return Quality(0, 0.0, 1.0, level, rms, 0.0, flags=["few_stars"], status="rejected", reason="too few stars")
    major = np.asarray(objects["a"], dtype=np.float64)
    minor = np.asarray(objects["b"], dtype=np.float64)
    flux = np.asarray(objects["flux"], dtype=np.float64)
    keep = (major > 0.4) & (minor > 0.3) & (major < 40) & (flux > 0)
    if keep.sum() < 5:
        return Quality(
            int(keep.sum()),
            0.0,
            1.0,
            level,
            rms,
            0.0,
            flags=["few_stars"],
            status="rejected",
            reason="too few stars",
        )
    major, minor, flux = major[keep], minor[keep], flux[keep]
    # Prefer real stars over noise detections.
    bright = flux >= np.median(flux)
    if bright.sum() >= 5:
        major, minor, flux = major[bright], minor[bright], flux[bright]
    ratio = np.clip(minor / np.maximum(major, 1e-6), 0, 1)
    eccentricity = np.sqrt(np.clip(1 - ratio**2, 0, 1))
    fwhm = 2.3548 * np.sqrt(major * minor)
    med_fwhm = float(np.median(fwhm))
    med_ecc = float(np.median(eccentricity))
    peak = float(np.percentile(residual, 99.5))
    snr = peak / rms
    flags: list[str] = []
    status = "accepted"
    reason = None
    if med_ecc >= 0.72:
        flags.append("trail")
        status = "rejected"
        reason = "trailed stars"
    elif med_fwhm < 0.9:
        flags.append("outlier")
        status = "rejected"
        reason = "stars not resolved"
    elif len(major) < 8:
        flags.append("few_stars")
        status = "rejected"
        reason = "too few stars"
    return Quality(
        star_count=int(len(major)),
        fwhm_px=med_fwhm,
        eccentricity=med_ecc,
        background=level,
        rms=rms,
        snr=float(snr),
        flags=flags,
        status=status,
        reason=reason,
    )


def weight_for(quality: Quality, exptime: float, pixscale: float | None) -> float:
    """Inverse-variance weight in surface-brightness units.

    Fine pixels have less read noise per pixel and also less signal. Dividing the
    noise by pixel area keeps a small-pixel rig from drowning out a coarser one.
    """
    if quality.status != "accepted":
        return 0.0
    scale = pixscale or 1.0
    fwhm_arcsec = quality.fwhm_px * scale
    area = max(scale, 0.2) ** 2
    variance = max(quality.rms, 1e-3) ** 2
    return float(exptime) * area * area / variance / max(fwhm_arcsec, 0.6) ** 2
