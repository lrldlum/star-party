"""Sky-background measurement and optional dark-sky stack weights.

Each incoming light is measured on the calibrated, debayered frame before
registration or sky-matching, so mixed-Bortle parties keep the original
background of every contributor. The standard master keeps its existing
weights. The optional dark-sky master multiplies those weights by inverse
sky background and a signal-to-noise factor, so darker, cleaner subs count
for more.
"""

from __future__ import annotations

import math
from typing import Iterable

import numpy as np

from .stars import luminance

_SKY_FLOOR = 1e-6
_MAD_SCALE = 1.4826


def measure_sky_background(frame: np.ndarray, exptime: float | None) -> dict:
    """Median / MAD background of a mono or channel-last RGB frame.

    ``sky_flux_per_s`` is the median ADU divided by exposure time, so two
    subs of different length can be compared. Non-finite pixels are ignored.
    """
    image = np.asarray(frame)
    if image.size == 0 or (image.ndim != 2 and not (image.ndim == 3 and image.shape[-1] in (1, 3))):
        raise ValueError("expected a non-empty 2D mono or channel-last RGB frame")
    lum = luminance(image if image.ndim == 2 or image.shape[-1] == 3 else image[..., 0])
    finite = lum[np.isfinite(lum)]
    if finite.size == 0:
        return {
            "sky_median_adu": None,
            "sky_mad_adu": None,
            "sky_flux_per_s": None,
            "exptime": _exposure(exptime),
        }
    median = float(np.median(finite))
    mad = float(np.median(np.abs(finite - median))) * _MAD_SCALE
    exposure = _exposure(exptime)
    flux = median / exposure if exposure else None
    return {
        "sky_median_adu": round(median, 4),
        "sky_mad_adu": round(mad, 4),
        "sky_flux_per_s": None if flux is None else round(float(flux), 6),
        "exptime": exposure,
    }


def sky_from_sub(sub: dict) -> dict | None:
    """Persisted measurement, or a fallback from the quality background."""
    stored = sub.get("sky")
    if isinstance(stored, dict) and stored.get("sky_median_adu") is not None:
        return stored
    quality = sub.get("quality") or {}
    background = quality.get("background")
    if background is None:
        return None
    try:
        background = float(background)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(background):
        return None
    exposure = _exposure((sub.get("header") or {}).get("exptime"))
    noise = quality.get("noise")
    mad = None
    try:
        if noise is not None and math.isfinite(float(noise)):
            mad = float(noise)
    except (TypeError, ValueError):
        mad = None
    return {
        "sky_median_adu": round(background, 4),
        "sky_mad_adu": None if mad is None else round(mad, 4),
        "sky_flux_per_s": None if not exposure else round(background / exposure, 6),
        "exptime": exposure,
        "fallback": True,
    }


def contributor_sky(subs: Iterable[dict]) -> dict | None:
    """Median sky of a contributor's accepted subs."""
    rows = [sky_from_sub(sub) for sub in subs]
    rows = [row for row in rows if row and row.get("sky_median_adu") is not None]
    if not rows:
        return None
    medians = [float(row["sky_median_adu"]) for row in rows]
    mads = [float(row["sky_mad_adu"]) for row in rows if row.get("sky_mad_adu") is not None]
    fluxes = [float(row["sky_flux_per_s"]) for row in rows if row.get("sky_flux_per_s") is not None]
    return {
        "sky_median_adu": round(float(np.median(medians)), 4),
        "sky_mad_adu": round(float(np.median(mads)), 4) if mads else None,
        "sky_flux_per_s": round(float(np.median(fluxes)), 6) if fluxes else None,
        "subs": len(rows),
    }


def dark_sky_weight(standard_weight: float, sub: dict, *, reference_sky: float | None = None,
                    reference_snr: float | None = None) -> float:
    """Standard weight times inverse sky background and relative SNR.

    Darker sky (lower ``sky_flux_per_s``) and higher star-flux / noise raise
    the weight. Missing sky or SNR is treated as neutral.
    """
    weight = float(standard_weight or 0.0)
    if not math.isfinite(weight) or weight <= 0:
        return 0.0
    sky = sky_from_sub(sub) or {}
    flux = sky.get("sky_flux_per_s")
    sky_factor = 1.0
    if flux is not None and math.isfinite(float(flux)) and float(flux) > 0:
        ref = reference_sky if reference_sky and reference_sky > 0 else float(flux)
        sky_factor = ref / max(float(flux), _SKY_FLOOR)
    snr = _snr(sub)
    snr_factor = 1.0
    if snr is not None and reference_snr and reference_snr > 0:
        snr_factor = snr / reference_snr
    elif snr is not None:
        snr_factor = snr
    return float(weight * sky_factor * max(snr_factor, _SKY_FLOOR))


def dark_sky_weights(subs: dict[str, dict], ids: list[str]) -> dict[str, float]:
    """Per-sub dark-sky weights for ``ids``, scaled to the stack medians."""
    skies = []
    snrs = []
    for sid in ids:
        sky = sky_from_sub(subs[sid]) or {}
        flux = sky.get("sky_flux_per_s")
        if flux is not None and math.isfinite(float(flux)) and float(flux) > 0:
            skies.append(float(flux))
        snr = _snr(subs[sid])
        if snr is not None:
            snrs.append(snr)
    ref_sky = float(np.median(skies)) if skies else None
    ref_snr = float(np.median(snrs)) if snrs else None
    return {
        sid: dark_sky_weight(subs[sid].get("stack_weight") or subs[sid].get("weight") or 0.0, subs[sid],
                             reference_sky=ref_sky, reference_snr=ref_snr)
        for sid in ids
    }


def format_sky_label(sky: dict | None) -> str | None:
    if not sky or sky.get("sky_flux_per_s") is None:
        return None
    flux = float(sky["sky_flux_per_s"])
    median = sky.get("sky_median_adu")
    if median is None:
        return f"{flux:.1f} ADU/s"
    return f"{flux:.1f} ADU/s · {float(median):.0f} ADU"


def _exposure(exptime: float | None) -> float | None:
    try:
        value = float(exptime) if exptime is not None else None
    except (TypeError, ValueError):
        return None
    if value is None or not math.isfinite(value) or value <= 0:
        return None
    return value


def _snr(sub: dict) -> float | None:
    quality = sub.get("quality") or {}
    noise = quality.get("noise", sub.get("noise_ref_units"))
    flux = sub.get("star_ratio")
    if flux is None:
        flux = quality.get("star_count")
    try:
        noise_v = float(noise) if noise is not None else None
        flux_v = float(flux) if flux is not None else None
    except (TypeError, ValueError):
        return None
    if noise_v is None or not math.isfinite(noise_v) or noise_v <= 0:
        return None
    if flux_v is None or not math.isfinite(flux_v) or flux_v <= 0:
        return 1.0 / noise_v
    return flux_v / noise_v
