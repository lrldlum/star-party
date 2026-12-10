"""Detector-coordinate calibration estimators. All inputs are linear ADU."""
import warnings

import numpy as np


def normalize(response):
    response = np.asarray(response, dtype=float)
    level = np.nanmedian(np.where(response > 0, response, np.nan), axis=(0, 1))
    if np.any(~np.isfinite(level)):
        raise ValueError("Flat needs positive finite response in every channel")
    return np.where(response > 0, response / level, np.nan)


def radius(shape, center=None):
    h, w = shape[:2]
    y, x = np.ogrid[:h, :w]
    cx, cy = center if center is not None else ((w - 1) / 2, (h - 1) / 2)
    return np.hypot(x - cx, y - cy) / (max(h, w) / 2)


def optical_flat(shape, method="cos4", coefficients=(-0.2, 0.02), scale=0.42,
                 center=None, motes=()):
    """Motes are (x, y, radius_px, width_px, fractional_depth)."""
    r = radius(shape, center)
    if method == "cos4":
        result = (1 + (scale * r)**2)**-2
    elif method == "polynomial":
        result = np.polynomial.polynomial.polyval(r**2, (1, *coefficients))
    else:
        raise ValueError(f"Unknown optical model {method}")
    y, x = np.ogrid[:shape[0], :shape[1]]
    for cx, cy, ring, width, depth in motes:
        if width <= 0 or not 0 <= depth < 1:
            raise ValueError("Invalid dust width or depth")
        result *= 1 - depth * np.exp(-0.5 * ((np.hypot(x-cx, y-cy)-ring)/width)**2)
    if len(shape) == 3:
        result = np.broadcast_to(result[..., None], shape)
    return normalize(result)


def fit_optical(response, method="polynomial", order=2, center=None):
    """Fit radial medians, with equal weight per occupied annulus."""
    response = normalize(response)
    if response.ndim == 3:
        response = np.nanmedian(response, axis=-1)
    r = radius(response.shape, center)
    bins = np.minimum((r/r.max()*32).astype(int), 31)
    points = [(np.median(r[mask]), np.median(response[mask]))
              for i in range(32) if (mask := (bins == i) & np.isfinite(response)).any()]
    radii, levels = np.asarray(points).T
    if method == "cos4":
        scores = []
        scales = np.linspace(0, 1.5, 151)
        for scale in scales:
            trial = (1+(scale*radii)**2)**-2
            scores.append(np.median(np.abs(levels - trial*np.median(levels/trial))))
        return optical_flat(response.shape, method, scale=scales[np.argmin(scores)],
                            center=center)
    coefficients = np.polynomial.polynomial.polyfit(radii**2, levels, order)
    return normalize(np.polynomial.polynomial.polyval(r**2, coefficients))


def dust_residual(response, radial):
    """Fractional residual and candidate mote mask after removal of radial falloff."""
    if np.ndim(response) == 3 and np.ndim(radial) == 2:
        radial = radial[..., None]
    residual = normalize(response) / radial - 1
    median = np.nanmedian(residual)
    sigma = 1.4826 * np.nanmedian(np.abs(residual-median))
    return residual, residual < median - max(4*sigma, 0.02)


def synth_flat(lights=None, *, shape=None, dark=0, mask=None, combine="median",
               sky_models=None, **optics):
    if lights is None:
        return optical_flat(shape, **optics)
    data = np.asarray(lights, dtype=float)
    if data.ndim not in (3, 4) or not len(data):
        raise ValueError("Provide a nonempty stack of same-shape detector lights")
    data = data - dark
    if sky_models is not None:
        sky_models = np.asarray(sky_models)
        data = np.divide(data, sky_models, out=np.full_like(data, np.nan),
                         where=sky_models > 0)
    if mask is not None:
        mask = np.asarray(mask, dtype=bool)
        if data.ndim == 4 and mask.ndim == 3:
            mask = mask[..., None]
        data = np.where(mask, np.nan, data)
    scaled = np.stack([normalize(frame) for frame in data])
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="All-NaN slice encountered")
        warnings.filterwarnings("ignore", message="Mean of empty slice")
        median = np.nanmedian(scaled, axis=0)
        if combine == "sigma":
            spread = 1.4826 * np.nanmedian(np.abs(scaled-median), axis=0)
            median = np.nanmean(np.where(np.abs(scaled-median) <= 3*spread,
                                         scaled, np.nan), axis=0)
        elif combine != "median":
            raise ValueError("combine must be median or sigma")
    if not np.isfinite(median).all():
        prior = fit_optical(median)
        if median.ndim == 3:
            prior = prior[..., None]
        median = np.where(np.isfinite(median), median, prior)
    return normalize(median)


def synth_bias(shape, *, library=None, overscan=None, offset=None,
               adu_per_offset=None, floor_frame=None):
    """Ordered estimates. Header OFFSET is a camera control, requiring conversion."""
    if library is not None:
        result = np.nanmedian(library, axis=0)
    elif overscan is not None:
        result = np.nanmedian(overscan, axis=1, keepdims=True)
    elif offset is not None and adu_per_offset is not None:
        result = offset * adu_per_offset
    elif floor_frame is not None:
        result = np.nanpercentile(floor_frame, 0.1, axis=(0, 1))
    else:
        raise ValueError("Bias needs a library, overscan, converted offset or floor estimate")
    return np.broadcast_to(result, shape).astype(float, copy=True)


def synth_dark(bias, exposure, *, rate=0, temperature=0, reference_temperature=0,
               doubling=6, glow=0, hot_rate=0):
    """Rate maps are ADU/s at reference temperature. Glow is an additive ADU template."""
    if exposure < 0 or doubling <= 0:
        raise ValueError("Invalid exposure or doubling temperature")
    factor = np.exp2((temperature-reference_temperature)/doubling)
    return np.asarray(bias, dtype=float) + exposure * factor * (
        np.asarray(rate) + hot_rate) + glow


def hot_pixel_rate(lights, exposure):
    """Persistent local positive outliers in unregistered, dithered exposures."""
    if exposure <= 0 or len(lights) < 3:
        raise ValueError("Hot pixel estimation needs three or more positive-exposure lights")
    data = np.asarray(lights, dtype=float)
    neighbors = np.stack([np.roll(data, shift, axis) for axis in (1, 2)
                          for shift in (-1, 1)])
    residual = np.nanmedian(data-np.nanmedian(neighbors, axis=0), axis=0)
    med = np.nanmedian(residual)
    spread = 1.4826*np.nanmedian(np.abs(residual-med))
    result = np.where(residual > med+max(8*spread, 1e-9), residual/exposure, 0)
    result[[0, -1]] = 0
    result[:, [0, -1]] = 0
    return result


def synth_dark_flat(bias, exposure, *, matched_dark=None, dark_exposure=None,
                    **sensor):
    if matched_dark is not None:
        if dark_exposure is None or dark_exposure <= 0 or exposure < 0:
            raise ValueError("Scaling requires valid dark and target exposures")
        rate = (np.asarray(matched_dark)-bias)/dark_exposure
        return synth_dark(bias, exposure, rate=rate)
    return synth_dark(bias, exposure, **sensor)


def calibrate(light, dark, flat, dark_flat):
    light = np.asarray(light, dtype=float)
    flat = np.asarray(flat, dtype=float)
    if light.ndim not in (2, 3) or flat.shape != light.shape:
        raise ValueError("Light and flat must share image and channel geometry")
    if any(np.ndim(item) and np.shape(item) != light.shape for item in (dark, dark_flat)):
        raise ValueError("Dark and dark flat must be scalars or match the light geometry")
    return (light-dark)/normalize(flat-dark_flat)
