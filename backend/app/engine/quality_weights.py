"""CPU frame measurements and reference-relative stack weights."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .stars import assess, detect_stars, luminance

_MIN_FACTOR = 0.1
_MAX_FACTOR = 10.0


@dataclass(frozen=True)
class FrameMetrics:
    """Background RMS and median stellar shape and flux in input pixel units."""

    noise: float
    fwhm_px: float | None
    eccentricity: float | None
    star_flux: float | None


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


def quality_weight(metrics: FrameMetrics, reference: FrameMetrics, *, coverage: float = 1.0) -> float:
    """Multiply bounded noise, FWHM, roundness, transparency and coverage factors.

    Noise uses the inverse variance ratio, FWHM the inverse width ratio, and
    roundness the minor-to-major axis ratio squared (floored at 0.1). Flux
    uses the direct ratio. Each relative factor is clamped to [0.1, 10] so
    a fully covered reference frame has unit weight. An unavailable reference
    metric is neutral. A missing frame metric with a valid reference gets 0.1.
    Coverage is a fraction clipped to [0, 1], with non-finite coverage treated as zero.
    """
    if not math.isfinite(coverage) or coverage <= 0:
        return 0.0

    noise = _noise_factor(metrics.noise, reference.noise)
    fwhm = _relative_factor(metrics.fwhm_px, reference.fwhm_px, inverse=True)
    roundness = _relative_factor(
        _roundness(metrics.eccentricity), _roundness(reference.eccentricity)
    )
    transparency = _relative_factor(metrics.star_flux, reference.star_flux)
    return max(math.ulp(0.0), noise * fwhm * roundness * transparency * min(1.0, coverage))
