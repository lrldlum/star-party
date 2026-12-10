"""Independent background estimators based on standard interpolation methods."""
from typing import Protocol

import numpy as np
from scipy.interpolate import BSpline, RBFInterpolator
from scipy.ndimage import gaussian_filter
from scipy.spatial.distance import cdist

from research.synthetic_calibration.io import luminance, star_mask


class BackgroundModel(Protocol):
    def predict(self, image: np.ndarray, valid: np.ndarray) -> np.ndarray: ...


def auto_crop(image, coverage=None, threshold=0.9):
    """Largest all-valid rectangle, using a row histogram and monotone stack."""
    plane = luminance(image)
    if not 0 < threshold <= 1:
        raise ValueError("Coverage fraction must be in (0, 1]")
    valid = np.isfinite(plane) & (plane != 0)
    if coverage is not None:
        coverage = np.asarray(coverage)
        if coverage.shape != plane.shape or not np.isfinite(coverage).any():
            raise ValueError("Coverage must match the image and contain finite values")
        reference = np.nanmax(np.where(np.isfinite(coverage), coverage, np.nan))
        valid &= np.isfinite(coverage) & (coverage > 0) & (coverage >= threshold*reference)
    heights = np.zeros(plane.shape[1], dtype=int)
    best_area = 0
    box = None
    for y, row in enumerate(valid):
        heights = (heights+1)*row
        stack = []
        for x, height in enumerate(np.r_[heights, 0]):
            left = x
            while stack and stack[-1][1] > height:
                left, previous = stack.pop()
                if (area := (x-left)*previous) > best_area:
                    best_area = area
                    box = (left, y+1-int(previous), x, y+1)
            if height and (not stack or stack[-1][1] < height):
                stack.append((left, height))
    if box is None:
        raise ValueError("No covered pixels to crop")
    return box


def crop(image, box):
    x0, y0, x1, y1 = box
    h, w = image.shape[:2]
    if not all(isinstance(v, (int, np.integer)) for v in box):
        raise ValueError("Crop coordinates must be integers")
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        raise ValueError("Crop must be a nonempty box inside the image")
    return image[y0:y1, x0:x1]


def sample_grid(image, grid=10, exclude=None):
    """Return local sky medians and centroids of the contributing pixels."""
    if grid < 3:
        raise ValueError("Grid must have at least three cells per axis")
    plane = luminance(image)
    h, w = plane.shape
    mask = star_mask(image)
    if exclude is not None:
        if exclude.shape != plane.shape:
            raise ValueError("Mask must match the image")
        mask |= exclude.astype(bool)
    samples, positions, textures = [], [], []
    for rows in np.array_split(np.arange(h), min(grid, h)):
        for cols in np.array_split(np.arange(w), min(grid, w)):
            section = np.ix_(rows, cols)
            good = ~mask[section]
            if good.sum() < max(4, 0.35*good.size):
                continue
            yy, xx = np.nonzero(good)
            patch = plane[section]
            # Curvature rejects structured cells while retaining linear gradients.
            residual = patch - gaussian_filter(np.where(good, patch, np.median(patch[good])), 2)
            textures.append(np.percentile(np.abs(residual[good]), 75))
            positions.append([np.mean(cols[xx]), np.mean(rows[yy])])
            samples.append(np.median(image[section][good], axis=0))
    if len(samples) < 6:
        raise ValueError("Too few background samples")
    textures = np.asarray(textures)
    median = np.median(textures)
    keep = textures <= median + max(4*np.median(np.abs(textures-median)), 1e-12)
    if keep.sum() < 6:
        raise ValueError("Too few unstructured background samples")
    return np.asarray(positions)[keep], np.asarray(samples)[keep]


def surface(points, values, shape, method, smoothing):
    h, w = shape
    scale = np.array([max(w-1, 1), max(h-1, 1)])
    points = points/scale
    if np.linalg.matrix_rank(np.c_[np.ones(len(points)), points]) < 3:
        raise ValueError("Background samples must span the field")
    if method == "rbf":
        evaluate = RBFInterpolator(points, values, kernel="thin_plate_spline",
                                   smoothing=smoothing)
    elif method == "spline":
        # Use a compact tensor-product basis with a second-difference penalty.
        count = min(7, max(3, int(np.sqrt(len(points)))//2+1))
        knots = np.r_[0., 0., np.linspace(0, 1, count-1), 1., 1.]
        def basis(query):
            x, y = [BSpline.design_matrix(axis, knots, 2).toarray() for axis in query.T]
            return (y[:, :, None]*x[:, None, :]).reshape(len(query), count**2)

        difference = np.diff(np.eye(count), n=2, axis=0)
        penalty = np.vstack((np.kron(difference, np.eye(count)),
                             np.kron(np.eye(count), difference)))
        design = basis(points)
        # Anchor the linear part explicitly so it extrapolates through sparse edges.
        trend = np.linalg.lstsq(np.c_[np.ones(len(points)), points], values, rcond=None)[0]
        residual = values - trend[0] - points @ trend[1:]
        strength = np.sqrt(max(smoothing, 1e-6)*len(points))
        coeff = np.linalg.lstsq(np.vstack((design, strength*penalty)),
                               np.r_[residual, np.zeros(len(penalty))], rcond=None)[0]

        def evaluate(query):
            return trend[0] + query @ trend[1:] + basis(query) @ coeff
    elif method == "kriging":
        # Universal kriging with linear drift and a Gaussian covariance.
        cov = np.exp(-(cdist(points, points)/0.35)**2)
        drift = np.c_[np.ones(len(points)), points]
        system = np.block([[cov + np.eye(len(points))*(smoothing+1e-8), drift],
                           [drift.T, np.zeros((3, 3))]])
        weights = np.linalg.solve(system, np.r_[values, 0, 0, 0])
        def evaluate(query):
            kernel = np.exp(-(cdist(query, points)/0.35)**2)
            return kernel @ weights[:-3] + weights[-3] + query @ weights[-2:]
    else:
        raise ValueError(f"Unknown interpolation {method}")
    out = np.empty(h*w)
    for start in range(0, out.size, 8192):
        index = np.arange(start, min(start+8192, out.size))
        query = np.column_stack((index % w, index // w))/scale
        out[index] = evaluate(query)
    return out.reshape(shape)


def extract(image, *, method="rbf", correction="subtract", grid=10, smoothing=0.01,
            box=None, exclude=None, ai: BackgroundModel | None = None):
    image = np.asarray(image, dtype=float)
    if box is not None:
        image = crop(image, box)
        if exclude is not None:
            exclude = crop(exclude, box)
    if smoothing < 0:
        raise ValueError("Smoothing must be nonnegative")
    if ai is not None:
        valid = np.isfinite(luminance(image))
        if exclude is not None:
            valid &= ~exclude.astype(bool)
        model = np.asarray(ai.predict(image.copy(), valid))
        if model.shape != image.shape or not np.isfinite(model).all():
            raise ValueError("AI model must return a finite image-shaped background")
        points = np.empty((0, 2))
    else:
        points, values = sample_grid(image, grid, exclude)
        model = np.stack([surface(points, channel, image.shape[:2], method, smoothing)
                          for channel in values.reshape(len(points), -1).T], axis=-1)
        if image.ndim == 2:
            model = model[..., 0]
    baseline = np.median(model, axis=(0, 1))
    if correction == "subtract":
        result = image-model+baseline
    elif correction == "divide":
        if np.any(model <= 0):
            raise ValueError("Division requires a strictly positive background model")
        result = image/model*baseline
    else:
        raise ValueError(f"Unknown correction {correction}")
    return result, model, points
