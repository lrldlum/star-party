"""Locally estimated elliptical Gaussian PSFs and damped restoration."""
import numpy as np
from scipy.ndimage import gaussian_filter, maximum_filter
from scipy.signal import fftconvolve

from research.synthetic_calibration.io import luminance


def stars(plane, positions=None, radius=7):
    """Return (y, x, covariance, flux) from background-subtracted isolated peaks."""
    if positions is None:
        residual = plane-gaussian_filter(plane, 4)
        sigma = 1.4826*np.median(np.abs(residual-np.median(residual)))
        peaks = (residual == maximum_filter(residual, size=2*radius+1))
        positions = np.argwhere(peaks & (residual > max(8*sigma, 1e-10)))
    y, x = np.mgrid[-radius:radius+1, -radius:radius+1]
    coords = np.stack((y, x), axis=-1)
    r = np.hypot(y, x)
    results = []
    for cy, cx in positions:
        if not (radius <= cy < plane.shape[0]-radius and radius <= cx < plane.shape[1]-radius):
            continue
        patch = plane[cy-radius:cy+radius+1, cx-radius:cx+radius+1]
        sky = np.median(patch[r >= radius-1])
        noise = 1.4826*np.median(np.abs(patch[r >= radius-1]-sky))
        signal = np.where(r < radius-1, np.maximum(patch-sky-2*noise, 0), 0)
        flux = signal.sum()
        if flux <= 0 or np.count_nonzero(patch == patch.max()) > 1:
            continue
        centroid = np.einsum("ij,ijk->k", signal, coords)/flux
        delta = coords-centroid
        cov = np.einsum("ij,ijk,ijl->kl", signal, delta, delta)/flux
        eigen = np.linalg.eigvalsh(cov)
        if np.linalg.norm(centroid) <= 2 and eigen[0] >= 0.3 and eigen[-1] < 18:
            results.append((cy, cx, cov, flux))
    return results


def psf(covariance):
    extent = max(2, int(np.ceil(4*np.sqrt(np.linalg.eigvalsh(covariance)[-1]))))
    grid = np.moveaxis(np.mgrid[-extent:extent+1, -extent:extent+1], 0, -1)
    kernel = np.exp(-0.5*np.einsum("...i,ij,...j->...", grid,
                                   np.linalg.inv(covariance), grid))
    return kernel/kernel.sum()


def restore(plane, covariance, iterations=8, device="cpu"):
    """Damped RL with reflected boundaries and bounded multiplicative updates."""
    if device == "cuda":
        import cupy as xp
        from cupyx.scipy.signal import fftconvolve as convolution
    elif device == "cpu":
        xp, convolution = np, fftconvolve
    else:
        raise ValueError("Device must be cpu or cuda")
    kernel = xp.asarray(psf(covariance))
    margin = kernel.shape[0]//2
    floor = min(0, float(np.min(plane)))
    observed = xp.pad(xp.asarray(plane-floor), margin, mode="reflect")
    estimate = observed.copy()
    epsilon = max(float(np.max(plane-floor))*1e-9, 1e-12)
    for _ in range(iterations):
        blurred = convolution(estimate, kernel, mode="same")
        ratio = observed/xp.maximum(blurred, epsilon)
        update = convolution(ratio, kernel[::-1, ::-1], mode="same")
        estimate *= xp.clip(1+0.7*(update-1), 0.65, 1.45)
    result = estimate[margin:-margin, margin:-margin]+floor
    return xp.asnumpy(result) if device == "cuda" else result


def deconvolve(image, *, correct_only=False, sharpen_stars=0.25, adjust_star_halos=0,
               sharpen_nonstellar=0.1, psf_diameter=None, per_channel=False,
               tile=128, device="cpu"):
    image = np.asarray(image, dtype=float)
    if (tile < 24 or not 0 <= sharpen_stars <= 1 or not 0 <= sharpen_nonstellar <= 1
            or not -0.5 <= adjust_star_halos <= 0.5):
        raise ValueError("Invalid tile size or sharpening controls")
    if psf_diameter is not None and (not np.isfinite(psf_diameter) or not 0.5 <= psf_diameter <= 20):
        raise ValueError("Manual PSF FWHM diameter must be 0.5–20 pixels")
    plane = luminance(image)
    valid = np.isfinite(plane)
    if not valid.any():
        raise ValueError("Deconvolution needs finite pixels")
    plane = np.where(valid, plane, np.median(plane[valid]))
    result = np.zeros_like(image)
    weights = np.zeros_like(plane)
    detections = stars(plane)
    yy, xx = np.ogrid[:plane.shape[0], :plane.shape[1]]
    star_weights = np.zeros_like(plane)
    for y, x, cov, _ in detections:
        r = max(3, int(np.ceil(4*np.sqrt(np.linalg.eigvalsh(cov)[-1]))))
        ys, xs = slice(max(0, y-r), y+r+1), slice(max(0, x-r), x+r+1)
        distance = (yy[ys]-y)**2+(xx[:, xs]-x)**2
        star_weights[ys, xs] = np.maximum(star_weights[ys, xs], np.exp(-3*distance/r**2))
    if not detections and psf_diameter is None:
        return image.copy()
    global_cov = np.median([s[2] for s in detections], axis=0) if detections else np.eye(2)
    h, w = plane.shape
    pad = max(16, int(np.ceil(4*(psf_diameter or 0)/2.355)))
    for y0 in range(0, h, tile):
        for x0 in range(0, w, tile):
            y1, x1 = min(y0+tile, h), min(x0+tile, w)
            ys, xs = slice(max(y0-pad, 0), min(y1+pad, h)), slice(max(x0-pad, 0), min(x1+pad, w))
            local = [cov for y, x, cov, _ in detections if y0 <= y < y1 and x0 <= x < x1]
            cov = np.median(local, axis=0) if local else global_cov
            eigen, axes = np.linalg.eigh(cov)
            eigen = np.maximum(eigen, 0.3)
            if psf_diameter is not None:
                eigen *= (psf_diameter/2.355)**2 / np.sqrt(np.prod(eigen))
            cov = (axes*eigen) @ axes.T
            shape_cov = (axes*np.maximum(eigen-eigen[0]+0.12, 0.12)) @ axes.T
            blend = star_weights[ys, xs]
            window = np.minimum(np.clip(1+(yy[ys]-y0)/pad, 0, 1),
                                np.clip(1+(y1-1-yy[ys])/pad, 0, 1))
            window = window * np.minimum(np.clip(1+(xx[:, xs]-x0)/pad, 0, 1),
                                         np.clip(1+(x1-1-xx[:, xs])/pad, 0, 1))
            patch = image[ys, xs]
            channels = np.moveaxis(patch, -1, 0) if image.ndim == 3 and per_channel else [plane[ys, xs]]
            changes = []
            for channel in channels:
                filled = np.where(np.isfinite(channel), channel, np.nanmedian(channel))
                change = blend*(restore(filled, shape_cov, device=device)-filled)
                if not correct_only:
                    sharp = restore(filled, cov, device=device)-filled
                    change = change + (sharpen_stars*blend+sharpen_nonstellar*(1-blend))*sharp
                    halo = gaussian_filter(filled-gaussian_filter(filled, 1), 2)
                    change += adjust_star_halos*blend*(1-blend)*halo
                changes.append(change)
            delta = np.stack(changes, axis=-1) if len(changes) > 1 else changes[0]
            if image.ndim == 3:
                if delta.ndim == 2:
                    delta = delta[..., None]
                result[ys, xs] += window[..., None]*delta
            else:
                result[ys, xs] += window*delta
            weights[ys, xs] += window
    return image + result/(weights[..., None] if image.ndim == 3 else weights)
