"""Spatial background flattening for individual Star Party frames."""

from __future__ import annotations

import numpy as np


def subtract_spatial_background(
    frame: np.ndarray, *, star_mask: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Return a flattened frame and the zero-mean surface subtracted from it.

    Fit a quadratic independently for each mono or channel-last color plane.
    Iterative sigma clipping excludes stellar pixels from the fit. An optional
    shared (H, W) mask excludes additional pixels where True, for example known
    stars and their wings. Non-finite pixels are excluded from the fit and kept
    in the corrected frame. An underdetermined fit leaves the plane unchanged.

    The model describes spatial variation around the fitted mean sky level.
    Subtraction preserves that level, keeps negative values, and does not
    modify the input. Each call fits only the supplied frame.
    """
    frame = np.asarray(frame)
    if frame.ndim not in (2, 3) or not frame.size:
        raise ValueError("expected a non-empty (H, W) or (H, W, C) frame")

    height, width = frame.shape[:2]
    if star_mask is not None:
        star_mask = np.asarray(star_mask, dtype=bool)
        if star_mask.shape != (height, width):
            raise ValueError("star_mask must match the frame's spatial shape")

    planes = frame.reshape(height, width, -1)
    model = np.zeros(planes.shape, dtype=np.result_type(frame.dtype, np.float32))
    x = np.linspace(-1, 1, width)
    y = np.linspace(-1, 1, height)
    x -= x.mean()
    y -= y.mean()

    # Keep the least-squares problem bounded for large sensor frames.
    rows = np.linspace(0, height - 1, min(height, 512), dtype=int)
    cols = np.linspace(0, width - 1, min(width, 512), dtype=int)
    sample = np.ix_(rows, cols)
    # Center all nonconstant terms on the full frame to preserve the fitted
    # sky level. Omit terms that cannot be measured on short axes.
    x_terms = [np.ones(width)]
    y_terms = [np.ones(height)]
    for axis, terms in ((x, x_terms), (y, y_terms)):
        if axis.size > 1:
            terms.append(axis)
        if axis.size > 2:
            terms.append(axis**2 - np.mean(axis**2))
    terms = [
        (x_term, y_term)
        for i, x_term in enumerate(x_terms)
        for j, y_term in enumerate(y_terms)
        if i + j <= 2
    ]
    design = np.column_stack([
        (y_term[rows, None] * x_term[None, cols]).ravel()
        for x_term, y_term in terms
    ])
    masked = star_mask[sample].ravel() if star_mask is not None else np.zeros(rows.size * cols.size, dtype=bool)

    for channel in range(planes.shape[2]):
        values = planes[:, :, channel][sample].ravel().astype(np.float64)
        keep = np.isfinite(values) & ~masked
        coeffs = _fit_clipped(design, values, keep)
        if coeffs is not None:
            for coeff, (x_term, y_term) in zip(coeffs[1:], terms[1:]):
                model[:, :, channel] += coeff * y_term[:, None] * x_term[None, :]

    model = model.reshape(frame.shape)
    return frame - model, model


def _fit_clipped(
    design: np.ndarray, values: np.ndarray, keep: np.ndarray
) -> np.ndarray | None:
    design = design[keep]
    values = values[keep]
    if values.size < design.shape[1]:
        return None
    # Center the input before fitting to make constant frames exact and keep
    # the clipping threshold independent of the sky pedestal.
    values -= np.median(values)
    best = None
    for iteration in range(6):
        coeffs, _, rank, _ = np.linalg.lstsq(design, values, rcond=None)
        if rank < design.shape[1]:
            break
        best = coeffs
        if iteration == 5:
            break
        residual = values - design @ coeffs
        residual -= np.median(residual)
        distance = np.abs(residual)
        # The roundoff floor also permits clipping stars in noiseless frames.
        floor = np.finfo(values.dtype).eps * max(1.0, float(np.max(np.abs(values)))) * 64
        threshold = max(3.5 * 1.4826 * np.median(distance), floor)
        keep = distance <= threshold
        if keep.all() or np.count_nonzero(keep) < design.shape[1]:
            break
        design = design[keep]
        values = values[keep]
    return best
