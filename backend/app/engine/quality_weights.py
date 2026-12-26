"""CPU frame measurements and reference-relative stack weights."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .stars import assess, detect_stars, luminance

_MIN_FACTOR = 0.1
_MAX_FACTOR = 10.0
_ARCSEC_PER_DEG = 3600.0
_SCALE_FROM_OPTICS = 206.265  # arcsec/px ≈ 206.265 * pixel_um / focal_mm


@dataclass(frozen=True)
class FrameMetrics:
    """Background RMS and median stellar shape and flux in input pixel units."""

    noise: float
    fwhm_px: float | None
    eccentricity: float | None
    star_flux: float | None


@dataclass(frozen=True)
class WeightBreakdown:
    """Reference-relative stack weight and the factors that produced it."""

    weight: float
    noise: float
    sharpness: float
    overlap: float
    roundness: float
    transparency: float
    fwhm_unit: str
    fwhm: float | None
    pixel_scale: float | None

    def to_dict(self) -> dict:
        return {
            "weight": _round_factor(self.weight),
            "noise": _round_factor(self.noise),
            "sharpness": _round_factor(self.sharpness),
            "overlap": _round_factor(self.overlap),
            "roundness": _round_factor(self.roundness),
            "transparency": _round_factor(self.transparency),
            "fwhm_unit": self.fwhm_unit,
            "fwhm": None if self.fwhm is None else round(float(self.fwhm), 4),
            "pixel_scale": None if self.pixel_scale is None else round(float(self.pixel_scale), 4),
        }


def measure_frame(frame: np.ndarray) -> FrameMetrics:
    """Measure a mono or channel-last RGB frame with the engine's SEP detector.

    Shape and flux are measured on the brighter detections. Use frames of the
    same star field, with comparable sampling and intensity units, for the
    median star flux to serve as a transparency estimate.
    """
    frame = np.asarray(frame)
    if not frame.size or (frame.ndim != 2 and not (frame.ndim == 3 and frame.shape[2] == 3)):
        raise ValueError("expected a non-empty 2D mono or channel-last RGB frame")

    image = luminance(frame)
    finite = np.isfinite(image)
    if not finite.any():
        return FrameMetrics(math.nan, None, None, None)
    if not finite.all():
        image = np.where(finite, image, np.median(image[finite]))
    if image.min() == image.max():
        return FrameMetrics(0.0, None, None, None)

    stars = detect_stars(image)
    if not len(stars):
        return FrameMetrics(stars.noise, None, None, None)
    quality = assess(stars)
    bright_count = max(5, len(stars) // 2)
    return FrameMetrics(
        quality.noise,
        quality.fwhm,
        quality.eccentricity,
        float(np.median(stars.flux[:bright_count])),
    )


def _valid(value: float | None, *, allow_zero: bool = False) -> bool:
    return value is not None and math.isfinite(value) and (value > 0 or (allow_zero and value == 0))


def _positive(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def _round_factor(value: float) -> float:
    if not math.isfinite(value):
        return 0.0
    return round(float(value), 6)


def _clamp_factor(value: float) -> float:
    return min(_MAX_FACTOR, max(_MIN_FACTOR, value))


def _relative_factor(
    value: float | None, reference: float | None, *, inverse: bool = False
) -> float:
    if not _valid(reference):
        return 1.0
    if not _valid(value):
        return _MIN_FACTOR
    return _clamp_factor(reference / value if inverse else value / reference)


def _noise_factor(noise: float, reference_noise: float) -> float:
    if not _valid(reference_noise, allow_zero=True):
        return 1.0
    if not _valid(noise, allow_zero=True):
        return _MIN_FACTOR
    if noise == reference_noise:
        return 1.0
    if noise == 0:
        return _MAX_FACTOR
    ratio = reference_noise / noise
    return _clamp_factor(ratio * ratio)


def _roundness(eccentricity: float | None) -> float | None:
    if not _valid(eccentricity, allow_zero=True):
        return None
    return max(_MIN_FACTOR, 1.0 - min(1.0, eccentricity) ** 2)


def _wcs_scale_arcsec(header: dict) -> float | None:
    """Pixel scale from a stored WCS CD matrix, in arcsec/px."""
    wcs = header.get("wcs") if isinstance(header, dict) else None
    if not isinstance(wcs, dict):
        return None
    cd = wcs.get("cd")
    try:
        sx = math.hypot(float(cd[0][0]), float(cd[1][0]))
        sy = math.hypot(float(cd[0][1]), float(cd[1][1]))
    except (TypeError, ValueError, IndexError):
        return None
    scale = 0.5 * (sx + sy) * _ARCSEC_PER_DEG
    return scale if math.isfinite(scale) and scale > 0 else None


def pixel_scale_arcsec(rec: dict | None) -> tuple[float | None, str]:
    """Native pixel scale in arcsec/px, and where it came from.

    Order: plate-solve WCS, header pixscale, FOCALLEN+XPIXSZ, rig specs.
    Returns (None, "none") only when every source is missing.
    """
    rec = rec or {}
    header = rec.get("header") if isinstance(rec.get("header"), dict) else {}
    wcs_scale = _wcs_scale_arcsec(header)
    if wcs_scale:
        return wcs_scale, "wcs"
    pixscale = _positive(header.get("pixscale"))
    if pixscale:
        return pixscale, "header"
    focallen = _positive(header.get("focallen"))
    xpixsz = _positive(header.get("xpixsz"))
    if focallen and xpixsz:
        return _SCALE_FROM_OPTICS * xpixsz / focallen, "header optics"
    rig = rec.get("rig_profile") if isinstance(rec.get("rig_profile"), dict) else {}
    rig_scale = _positive(rig.get("image_scale_arcsec_px"))
    if rig_scale:
        return rig_scale, "rig"
    return None, "none"


def native_fwhm_px(rec: dict | None, *, bin_factor: int = 1) -> float | None:
    """Native-pixel FWHM: PSF measurement first, then the detector estimate."""
    rec = rec or {}
    psf = rec.get("psf") if isinstance(rec.get("psf"), dict) else {}
    native = _positive(psf.get("fwhm_px"))
    if native:
        return native
    quality = rec.get("quality") if isinstance(rec.get("quality"), dict) else {}
    measured = _positive(quality.get("fwhm_px") or quality.get("fwhm"))
    if not measured:
        return None
    factor = max(1, int(bin_factor or 1))
    return measured * factor


def comparison_fwhm(
    fwhm_px: float | None, pixel_scale: float | None, reference_scale: float | None
) -> tuple[float | None, str]:
    """FWHM in one unit for a pair of frames.

    Arcseconds only when both frames have a pixel scale. Raw pixels only when
    neither frame has a scale. A mixed pair returns unit ``mixed`` so the
    caller can keep sharpness neutral instead of dividing arcseconds by pixels.
    """
    frame_scaled = _valid(pixel_scale)
    ref_scaled = _valid(reference_scale)
    if frame_scaled != ref_scaled:
        return None, "mixed"
    unit = "arcsec" if frame_scaled else "px"
    if not _valid(fwhm_px):
        return None, unit
    if frame_scaled:
        return float(fwhm_px) * float(pixel_scale), unit
    return float(fwhm_px), unit


def quality_weight_breakdown(
    metrics: FrameMetrics,
    reference: FrameMetrics,
    *,
    coverage: float = 1.0,
    pixel_scale: float | None = None,
    reference_scale: float | None = None,
) -> WeightBreakdown:
    """Noise, sharpness, overlap and the other bounded quality factors."""
    if not math.isfinite(coverage) or coverage <= 0:
        return WeightBreakdown(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, "px", metrics.fwhm_px, pixel_scale)

    noise = _noise_factor(metrics.noise, reference.noise)
    frame_fwhm, unit = comparison_fwhm(metrics.fwhm_px, pixel_scale, reference_scale)
    ref_fwhm, ref_unit = comparison_fwhm(reference.fwhm_px, reference_scale, pixel_scale)
    if unit == "mixed" or ref_unit == "mixed" or unit != ref_unit:
        # Never divide an arcsecond FWHM by a pixel FWHM. Neutral sharpness
        # keeps a long-focal rig from being punished when one scale is missing.
        sharpness = 1.0
        unit = "mixed"
        frame_fwhm = metrics.fwhm_px
    else:
        sharpness = _relative_factor(frame_fwhm, ref_fwhm, inverse=True)
    roundness = _relative_factor(
        _roundness(metrics.eccentricity), _roundness(reference.eccentricity)
    )
    transparency = _relative_factor(metrics.star_flux, reference.star_flux)
    overlap = min(1.0, coverage)
    weight = max(math.ulp(0.0), noise * sharpness * roundness * transparency * overlap)
    scale = pixel_scale if unit == "arcsec" else None
    return WeightBreakdown(
        weight, noise, sharpness, overlap, roundness, transparency, unit, frame_fwhm, scale
    )


def quality_weight(
    metrics: FrameMetrics,
    reference: FrameMetrics,
    *,
    coverage: float = 1.0,
    pixel_scale: float | None = None,
    reference_scale: float | None = None,
) -> float:
    """Multiply bounded noise, FWHM, roundness, transparency and coverage factors.

    Noise uses the inverse variance ratio, FWHM the inverse width ratio, and
    roundness the minor-to-major axis ratio squared (floored at 0.1). Flux
    uses the direct ratio. Each relative factor is clamped to [0.1, 10] so
    a fully covered reference frame has unit weight. An unavailable reference
    metric is neutral. A missing frame metric with a valid reference gets 0.1.
    Coverage is a fraction clipped to [0, 1], with non-finite coverage treated as zero.

    When both frames have a pixel scale, FWHM is compared in arcseconds so a
    long focal length is not penalized next to a short refractor. Pixel FWHM
    is used only when pixel scale is unavailable.
    """
    return quality_weight_breakdown(
        metrics,
        reference,
        coverage=coverage,
        pixel_scale=pixel_scale,
        reference_scale=reference_scale,
    ).weight
