"""Tiled reductions on CuPy when a CUDA device answers, otherwise NumPy.

The live stack's ``STACK_BACKEND`` is not read and not changed. Memory stays
on one row tile: 20 frames of a 6248-wide ASI2600 row-strip is tens of MB,
not the multi-gigabyte cube.
"""

from __future__ import annotations

import os
import warnings

import numpy as np

# ASI2600MC Pro mosaic. Used only to document the tile budget, not allocated here.
ASI2600_SHAPE = (4176, 6248)
DEFAULT_TILE_ROWS = 32


def tile_nbytes(n_frames: int, width: int, tile_rows: int = DEFAULT_TILE_ROWS, dtype_bytes: int = 4) -> int:
    return int(n_frames) * int(tile_rows) * int(width) * int(dtype_bytes)


def cube_nbytes(n_frames: int, height: int, width: int, dtype_bytes: int = 4) -> int:
    return int(n_frames) * int(height) * int(width) * int(dtype_bytes)


def active_backend() -> tuple[object, str]:
    """``(array_module, "cuda"|"cpu")``. A failed probe or a GPU error uses NumPy."""
    mode = os.environ.get("SYNTHETIC_FLAT_GPU", "auto").strip().lower()
    if mode in {"0", "cpu", "off", "false", "no"}:
        return np, "cpu"
    try:
        import cupy as cp
    except Exception:
        return np, "cpu"
    try:
        if int(cp.cuda.runtime.getDeviceCount()) < 1:
            return np, "cpu"
        probe = cp.arange(8, dtype=cp.float32)
        if float((probe * 2).sum()) != 56.0:
            return np, "cpu"
    except Exception:
        return np, "cpu"
    return cp, "cuda"


def as_numpy(array, xp) -> np.ndarray:
    if xp is np:
        return np.asarray(array)
    return np.asarray(xp.asnumpy(array))


def _nanmedian(stack: np.ndarray) -> np.ndarray:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        return np.nanmedian(stack, axis=0)


def nanmedian_frames(stack: np.ndarray, xp=None) -> tuple[np.ndarray, bool]:
    """Median over axis 0. Returns ``(median, fell_back_to_cpu)``."""
    if xp is None or xp is np:
        return _nanmedian(stack), False
    try:
        moved = xp.asarray(stack)
        med = xp.nanmedian(moved, axis=0)
        return as_numpy(med, xp), False
    except Exception:
        return _nanmedian(stack), True


def robust_median_tile(stack: np.ndarray, xp=None, clip: float = 2.5) -> tuple[np.ndarray, np.ndarray, bool]:
    """Sigma-clipped median over frames. ``stack`` is ``(n, rows, cols)`` with NaNs."""
    med, fell = nanmedian_frames(stack, xp)
    # Stars and nebulosity only add light, so the scatter below the median
    # is the blank-sky scale. High samples are rejected more tightly than low ones.
    low = np.where(stack <= med, np.abs(stack - med), np.nan)
    with np.errstate(invalid="ignore"):
        mad = 1.4826 * _nanmedian(low)
    mad = np.maximum(mad, 1e-6)
    clipped = np.where((stack <= med + clip * mad) & (stack >= med - 6.0 * mad), stack, np.nan)
    # A second median on the clipped tile. CPU is fine: the tile is small.
    # GPU was already used for the first pass; the clip is a NumPy view.
    out = _nanmedian(clipped)
    counts = np.sum(np.isfinite(clipped), axis=0).astype(np.int32)
    return out.astype(np.float32), counts, fell


def _nanpercentile(stack: np.ndarray, q: float) -> np.ndarray:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        return np.nanpercentile(stack, q, axis=0)


def tiled_percentile(frames: list[np.ndarray], q: float = 25.0, tile_rows: int = DEFAULT_TILE_ROWS, xp=None) -> tuple[np.ndarray, np.ndarray, int]:
    """Low percentile across frames. Intermittent positive sources fall above it; dust does not."""
    if not frames:
        raise ValueError("no frames")
    h, w = frames[0].shape
    out = np.empty((h, w), dtype=np.float32)
    counts = np.zeros((h, w), dtype=np.int32)
    fallbacks = 0
    step = max(1, int(tile_rows))
    for y0 in range(0, h, step):
        y1 = min(h, y0 + step)
        stack = np.stack([np.asarray(frame[y0:y1], dtype=np.float32) for frame in frames], axis=0)
        if xp is not None and xp is not np:
            try:
                moved = xp.asarray(stack)
                out[y0:y1] = as_numpy(xp.nanpercentile(moved, q, axis=0), xp).astype(np.float32)
            except Exception:
                out[y0:y1] = _nanpercentile(stack, q).astype(np.float32)
                fallbacks += 1
        else:
            out[y0:y1] = _nanpercentile(stack, q).astype(np.float32)
        counts[y0:y1] = np.sum(np.isfinite(stack), axis=0)
    return out, counts, fallbacks


def tiled_robust_median(frames: list[np.ndarray], tile_rows: int = DEFAULT_TILE_ROWS, xp=None) -> tuple[np.ndarray, np.ndarray, int]:
    """Median across frames without stacking the full cube. Returns image, counts, GPU fallbacks."""
    if not frames:
        raise ValueError("no frames")
    h, w = frames[0].shape
    out = np.empty((h, w), dtype=np.float32)
    counts = np.zeros((h, w), dtype=np.int32)
    fallbacks = 0
    step = max(1, int(tile_rows))
    for y0 in range(0, h, step):
        y1 = min(h, y0 + step)
        stack = np.stack([np.asarray(frame[y0:y1], dtype=np.float32) for frame in frames], axis=0)
        med, cnt, fell = robust_median_tile(stack, xp)
        out[y0:y1] = med
        counts[y0:y1] = cnt
        fallbacks += int(fell)
    return out, counts, fallbacks
