"""Fast bilinear CFA demosaic for RGGB/BGGR/GRBG/GBRG sensors."""

from __future__ import annotations

import numpy as np
from scipy.ndimage import convolve

from . import gpu
from .fitsio import BAYER_PATTERNS

_K_RB = np.array([[1, 2, 1], [2, 4, 2], [1, 2, 1]], dtype=np.float32)
_K_G = np.array([[0, 1, 0], [1, 4, 1], [0, 1, 0]], dtype=np.float32)


def cfa_masks(shape: tuple[int, int], pattern: str, xp=np) -> dict[str, np.ndarray]:
    pattern = pattern.upper()
    if pattern not in BAYER_PATTERNS:
        raise ValueError(f"unsupported Bayer pattern {pattern!r}")
    masks = {c: xp.zeros(shape, dtype=bool) for c in "RGB"}
    for index, color in enumerate(pattern):
        r, c = divmod(index, 2)
        masks[color][r::2, c::2] = True
    return masks


BAND_ROWS = 256  # even: every band starts on the same CFA phase
GPU_BAND_ROWS = 1024  # CUDA backend: bigger bands (fewer launches); still exact, the halo makes banding lossless


def _debayer_whole(image: np.ndarray, pattern: str, xp=np, conv=convolve) -> np.ndarray:
    """One band; ``xp``/``conv`` are numpy/scipy (CPU) or cupy/cupyx (CUDA backend, engine/gpu.py)."""
    masks = cfa_masks(image.shape, pattern, xp)
    finite = xp.isfinite(image)
    clean = xp.where(finite, image, 0.0).astype(np.float32)
    planes = []
    for color in "RGB":
        mask = (masks[color] & finite).astype(np.float32)
        kernel = _K_G if color == "G" else _K_RB
        if xp is not np:
            kernel = xp.asarray(kernel)
        num = conv(clean * mask, kernel, mode="mirror")
        den = conv(mask, kernel, mode="mirror")
        plane = xp.where(den > 0, num / xp.maximum(den, 1e-12), np.nan)
        # Keep measured samples exactly.
        plane = xp.where(mask > 0, clean, plane)
        planes.append(plane.astype(np.float32))
    return xp.stack(planes, axis=-1)


def _expected_finite_ok(host_part: np.ndarray, res: np.ndarray, r0: int, r1: int) -> bool:
    """CPU semantics: an output pixel can only be non-finite when its 3x3 input neighbourhood has a non-finite pixel
    (a finite sample is kept exactly; the others are interpolated from finite neighbours). QA 90334e1 P3-1."""
    fin = np.isfinite(res)
    if fin.all():
        return True
    bad_in = ~np.isfinite(host_part)
    if not bad_in.any():
        return False
    from scipy.ndimage import binary_dilation
    allowed = binary_dilation(bad_in, structure=np.ones((3, 3), bool))[r0:r1]
    return bool((fin | allowed[..., None]).all())


def _debayer_gpu(cp, cnd, image, pattern, out, h, halo=2):
    rows = max(2, GPU_BAND_ROWS // 2 * 2)
    for y0 in range(0, h, rows):
        y1 = min(h, y0 + rows)
        a0, a1 = max(0, y0 - halo), min(h, y1 + halo)
        host_part = np.asarray(image[a0:a1], dtype=np.float32)
        part = cp.asarray(host_part)
        res = _debayer_whole(part, pattern, cp, cnd.convolve)
        band = cp.asnumpy(res[y0 - a0:y0 - a0 + (y1 - y0)])
        del part, res
        if not _expected_finite_ok(host_part, band, y0 - a0, y0 - a0 + (y1 - y0)):
            raise gpu.GpuResultError(f"debayer rows {y0}-{y1}: non-finite pixels where the input has data")
        out[y0:y1] = band
    return out


def debayer(raw: np.ndarray, pattern: str, out: np.ndarray | None = None, band_rows: int | None = None) -> np.ndarray:
    """Demosaic a 2-D CFA frame into float32 (H, W, 3) RGB.

    Normalized convolution: each channel is the convolution of its known samples
    divided by the convolution of its sample mask, so edges are handled exactly
    and NaN (bad) pixels are filled from neighbours.

    Computed in even row bands with a 2-row halo (the kernels are 3x3), so the result is identical to one
    whole-frame pass while the temporaries are one band (QA 44e5528 P3-6: 26 MP took ~1.2 GB over the frame).
    ``out`` may be a preallocated (H, W, 3) float32 array or memory map.
    """
    image = np.asarray(raw)
    if image.ndim != 2:
        raise ValueError("debayer expects a 2-D CFA mosaic")
    pattern = pattern.upper()
    if pattern not in BAYER_PATTERNS:
        raise ValueError(f"unsupported Bayer pattern {pattern!r}")
    h, w = image.shape
    if out is None:
        out = np.empty((h, w, 3), dtype=np.float32)
    if band_rows is None:
        kind, _mods = gpu.accelerator()
        if kind == "cuda":
            return gpu.run("debayer", lambda cp, cnd: _debayer_gpu(cp, cnd, image, pattern, out, h),
                           lambda: _debayer_cpu(image, pattern, out, h, None))
        if kind == "mps":
            from . import gpu_mps
            return gpu.run("debayer", lambda torch, _nd: gpu_mps.debayer_device(torch, image, pattern, out, h),
                           lambda: _debayer_cpu(image, pattern, out, h, None))
        if kind == "metal":
            from . import gpu_metal
            return gpu.run("debayer", lambda mx, _nd: gpu_metal.debayer_device(mx, image, pattern, out, h),
                           lambda: _debayer_cpu(image, pattern, out, h, None))
    return _debayer_cpu(image, pattern, out, h, band_rows)


def _debayer_cpu(image, pattern, out, h, band_rows):
    rows = max(2, (band_rows or BAND_ROWS) // 2 * 2)
    halo = 2
    for y0 in range(0, h, rows):
        y1 = min(h, y0 + rows)
        a0, a1 = max(0, y0 - halo), min(h, y1 + halo)
        part = np.asarray(image[a0:a1], dtype=np.float32)
        res = _debayer_whole(part, pattern)
        out[y0:y1] = res[y0 - a0:y0 - a0 + (y1 - y0)]
    return out


def mosaic(rgb: np.ndarray, pattern: str) -> np.ndarray:
    """Inverse of debayer: sample an RGB image through a CFA (used by synthetic tests)."""
    height, width = rgb.shape[:2]
    masks = cfa_masks((height, width), pattern)
    out = np.zeros((height, width), dtype=np.float32)
    for index, color in enumerate("RGB"):
        out[masks[color]] = rgb[..., index][masks[color]]
    return out
