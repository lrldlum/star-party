"""Metal stacker backend (MLX) for debayer, warp and integrate.

Framework: MLX (``mlx==0.32.5``), not PyTorch MPS. ``torch.nn.functional.grid_sample`` bicubic is
Catmull-Rom, and on a 256-row band of an 800x1200 frame that differed from SciPy's cubic B-spline by
max |diff| / range = 9.98e-2 and mean |diff| / range = 1.70e-3. The resample below is the cubic
B-spline SciPy uses (``affine_transform(..., order=3, prefilter=False, mode='constant')``). In float64
it matched SciPy exactly on the spike images (max abs diff 0). In float32, which is all Metal can do,
the same band was max/range 1.50e-5 and mean/range 6.94e-7.

Spline prefilter stays on the CPU. ``scipy.ndimage.spline_filter(..., output=float32, mode='constant')``
is what the CPU warp already stores, and it matched a per-axis float64 filter cast back to float32 with
max abs diff 0. A float32 causal+anticausal IIR on the GPU would spend that parity on the recursive
filter (Metal has no float64) for an op that is a scan, not a map. The device does the resample, the
coverage mask, the debayer convolution and the integrate reductions.

Ops this module asks of ``mlx.core`` (and of ``tests/fake_metal``): ``array``, ``zeros``, ``ones``,
``arange``, ``reshape``, ``stack``, ``concatenate``, ``floor``, ``abs``, ``sqrt``, ``isfinite``,
``isnan``, ``sort``, ``sum``, ``maximum``, ``where``, ``take``, ``take_along_axis``, ``remainder``,
``clip``, ``any``, ``all``, ``eval``, plus arithmetic and comparisons. Memory: ``get_active_memory``,
``get_peak_memory``, ``clear_cache`` (``mx.metal.*`` still accepted). Bands are 256 rows.

``STACK_FAKE_METAL=1`` imports the numpy shim instead of MLX. A real device is ``mx.metal.is_available()``.
"""

from __future__ import annotations

import os
from typing import Any

import numpy as np

from .preempt import check as preempt_check

METAL_WARP_BAND_ROWS = 256
METAL_DEBAYER_BAND_ROWS = 256

# Spike (numpy implementation of this resample vs scipy.ndimage, 800x1200 frame, 256-row band).
PARITY_FLOAT32_MAX_REL = 1.50e-5
PARITY_FLOAT32_MEAN_REL = 6.94e-7
CATMULL_ROM_MAX_REL = 9.98e-2
CATMULL_ROM_MEAN_REL = 1.70e-3

# Tests accept this much against the CPU path. The spike is tighter; the room is for a real
# Metal reduction order on integrate, which the shim (numpy) does not need.
TOL_MAX_REL = 1e-3
TOL_MEAN_REL = 1e-5


def recommended_max_concurrent_stacks(unified_memory_bytes: int | None = None) -> int:
    """How many stacks to run at once on unified memory.

    The alpha M1 has 16 GB. Warp keeps one float32 coefficient plane plus a 256-row band, but the
    frames themselves live in the same RAM the GPU uses, so the default at 16 GB is one stack.
    ``None`` (size unknown) stays at 1. Above 18 GiB, two.
    """
    if unified_memory_bytes is None:
        return 1
    if int(unified_memory_bytes) <= 18 * 1024 ** 3:
        return 1
    return 2


def probe() -> tuple[Any, str]:
    """Return ``(mlx.core module, "ok")`` or ``(None, reason)``.

    Does not raise. ``STACK_FAKE_METAL=1`` selects the numpy shim and refuses a real MLX module
    that happened to be importable ahead of it. Without that variable the shim is ignored, so a
    test path leak cannot silently turn a CPU run into the fake.
    """
    fake_requested = os.environ.get("STACK_FAKE_METAL") == "1"
    try:
        import mlx.core as mx
    except Exception as exc:
        return None, f"MLX not available ({exc.__class__.__name__}: {exc})"
    if fake_requested:
        if not getattr(mx, "FAKE", False):
            return None, "MLX not available (STACK_FAKE_METAL=1 but mlx.core is not the fake shim)"
        if int(os.environ.get("FAKE_METAL_DEVICES", "1")) < 1:
            return None, "no Metal device"
    else:
        if getattr(mx, "FAKE", False):
            return None, "MLX not available (fake shim ignored without STACK_FAKE_METAL=1)"
        try:
            if not bool(mx.metal.is_available()):
                return None, "no Metal device"
        except Exception as exc:
            return None, f"Metal not usable ({exc.__class__.__name__}: {exc})"
    try:
        sample = mx.arange(8, dtype=mx.float32)
        total = mx.sum(sample * 2)
        _eval(mx, total)
        if float(total) != 56.0:
            return None, "Metal test kernel gave a wrong result"
    except Exception as exc:
        return None, f"Metal not usable ({exc.__class__.__name__}: {exc})"
    return mx, "ok"


def device_name(mx) -> str:
    """GPU name for the startup log. The fake shim reports itself as a shim."""
    if getattr(mx, "FAKE", False):
        return "FakeMetal (numpy shim, no GPU)"
    for source in (mx, getattr(mx, "metal", None)):
        fn = getattr(source, "device_info", None) if source is not None else None
        if fn is None:
            continue
        try:
            info = fn()
        except Exception:
            continue
        if isinstance(info, dict):
            name = info.get("device_name") or info.get("architecture")
            if name:
                return str(name)
    return "Metal"


def memory_bytes(mx) -> dict[str, int | None]:
    """Active, peak and cache bytes, or None when the runtime does not report them."""
    if getattr(mx, "FAKE", False):
        return {"active": int(mx.get_active_memory()), "peak": int(mx.get_peak_memory()), "cache": 0}

    def _grab(name: str) -> int | None:
        for source in (mx, getattr(mx, "metal", None)):
            fn = getattr(source, name, None) if source is not None else None
            if fn is None:
                continue
            try:
                return int(fn())
            except Exception:
                continue
        return None

    return {"active": _grab("get_active_memory"), "peak": _grab("get_peak_memory"),
            "cache": _grab("get_cache_memory")}


def free_pool(mx) -> None:
    """Release MLX's cache. The shim drops its peak marker back to the bytes still alive."""
    for source in (mx, getattr(mx, "metal", None)):
        fn = getattr(source, "clear_cache", None) if source is not None else None
        if fn is None:
            continue
        try:
            fn()
        except Exception:
            pass


def is_oom(exc: BaseException) -> bool:
    from . import gpu
    return gpu.is_oom(exc)


def debayer_device(mx, image: np.ndarray, pattern: str, out: np.ndarray, h: int) -> np.ndarray:
    """Demosaic ``image`` into ``out`` in even 256-row bands with a 2-row halo. Float32."""
    _step(mx, "debayer")
    from .debayer import _K_G, _K_RB, _expected_finite_ok

    rows = max(2, METAL_DEBAYER_BAND_ROWS // 2 * 2)
    halo = 2
    pattern = pattern.upper()
    for y0 in range(0, h, rows):
        y1 = min(h, y0 + rows)
        a0, a1 = max(0, y0 - halo), min(h, y1 + halo)
        host_part = np.asarray(image[a0:a1], dtype=np.float32)
        part = mx.array(np.ascontiguousarray(host_part), dtype=mx.float32)
        res = _debayer_whole(mx, part, pattern, _K_G, _K_RB)
        res = _poison(mx, "debayer", res)
        band = _host(mx, res[y0 - a0:y0 - a0 + (y1 - y0)])
        del part, res
        if not _expected_finite_ok(host_part, band, y0 - a0, y0 - a0 + (y1 - y0)):
            from . import gpu
            raise gpu.GpuResultError(f"debayer rows {y0}-{y1}: non-finite pixels where the input has data")
        out[y0:y1] = band
    return out


def warp_device(mx, planes, matrix_rc, band_offset, h, w, oh, ow, nplanes, order, out3, out):
    """Warp one plane at a time. CPU spline prefilter, float32 cubic (or linear) resample in 256-row bands."""
    _step(mx, "warp")
    from . import gpu

    rows = max(8, METAL_WARP_BAND_ROWS)
    bands = [(y0, min(oh, y0 + rows)) for y0 in range(0, oh, rows)]
    ones = mx.ones((h, w), dtype=mx.float32)
    valid: list[np.ndarray] = []
    for y0, y1 in bands:
        cov = _resample(mx, ones, matrix_rc, np.asarray(band_offset(y0), np.float64), (y1 - y0, ow), order=1)
        cov_h = _host(mx, cov)
        del cov
        if not np.all(np.isfinite(cov_h)):
            raise gpu.GpuResultError(f"warp coverage rows {y0}-{y1}: non-finite values")
        valid.append(cov_h > 0.999)
    del ones
    for c in range(nplanes):
        plane = np.asarray(planes[..., c], dtype=np.float32)
        if not np.isfinite(plane).all():
            plane = np.nan_to_num(plane, nan=float(np.nanmedian(plane)))
        coef_h = _cpu_spline(plane, order) if order > 1 else plane
        coef = mx.array(np.ascontiguousarray(coef_h), dtype=mx.float32)
        del coef_h, plane
        for (y0, y1), ok in zip(bands, valid):
            res = _resample(mx, coef, matrix_rc, np.asarray(band_offset(y0), np.float64),
                            (y1 - y0, ow), order=order)
            res = _poison(mx, "warp", res)
            res_h = _host(mx, res)
            del res
            if not np.all(np.isfinite(res_h) | ~ok):
                raise gpu.GpuResultError(
                    f"warp plane {c} rows {y0}-{y1}: non-finite pixels inside the coverage")
            out3[y0:y1, :, c] = np.where(ok, res_h, np.float32(np.nan))
        del coef
    return out


def integrate_device(mx, frames, wv: np.ndarray, params, shape, rows: int):
    """Row-chunk integrate. Same chunk size as the CPU path so the per-chunk noise floor matches.

    Returns ``(image, coverage, rejected_counts, covered_counts)`` like the CUDA helper.
    """
    _step(mx, "integrate")
    from . import gpu

    h = shape[0]
    out = np.full(shape, np.nan, dtype=np.float32)
    coverage = np.zeros(shape[:2], dtype=np.int32)
    rejected = np.zeros(len(frames), dtype=np.float64)
    covered = np.zeros(len(frames), dtype=np.float64)
    all_pos = bool((np.asarray(wv) > 0).all())
    dwv = mx.array(np.ascontiguousarray(wv.astype(np.float32)), dtype=mx.float32)
    for y0 in range(0, h, rows):
        preempt_check()
        y1 = min(h, y0 + rows)
        parts = [mx.array(np.ascontiguousarray(np.asarray(f[y0:y1], dtype=np.float32)), dtype=mx.float32)
                 for f in frames]
        cube = mx.stack(parts, axis=0)
        del parts
        valid = mx.isfinite(cube)
        keep = _clip(mx, cube, params, gpu)
        axes = tuple(range(1, cube.ndim))
        covered += np.asarray(_host(mx, mx.sum(valid.astype(mx.int32), axis=axes)), dtype=np.float64)
        rejected += np.asarray(_host(mx, mx.sum((valid & ~keep).astype(mx.int32), axis=axes)), dtype=np.float64)
        ww = mx.where(keep, dwv, mx.array(0.0, dtype=mx.float32))
        num = mx.sum(mx.where(keep, cube, mx.array(0.0, dtype=mx.float32)) * ww, axis=0)
        den = mx.sum(ww, axis=0)
        chunk = num / mx.maximum(den, mx.array(1e-12, dtype=mx.float32))
        chunk = mx.where(den <= 0, mx.array(np.nan, dtype=mx.float32), chunk)
        chunk = _poison(mx, "integrate", chunk)
        expect = mx.any(valid, axis=0)
        fin = mx.isfinite(chunk)
        bad = (fin != expect) if all_pos else (fin & ~expect)
        if bool(mx.any(bad)):
            raise gpu.GpuResultError(f"integrate rows {y0}-{y1}: result does not match the frame coverage")
        out[y0:y1] = _host(mx, chunk)
        cov = mx.any(valid, axis=-1) if cube.ndim == 4 else valid
        coverage[y0:y1] = np.asarray(_host(mx, mx.sum(cov.astype(mx.int32), axis=0)), dtype=np.int32)
        del cube, valid, keep, ww, num, den, chunk, cov, expect, fin, bad
    return out, coverage, rejected, covered


# ---------------------------------------------------------------------------------------------------------------
# resample: cubic B-spline on prefiltered coefficients, SciPy mode='constant'
# (coordinate inside [0, n-1] uses reflect taps; a coordinate outside that interval is cval 0)
# ---------------------------------------------------------------------------------------------------------------
def _cpu_spline(plane: np.ndarray, order: int) -> np.ndarray:
    from scipy.ndimage import spline_filter
    return spline_filter(plane, int(order), output=np.float32, mode="constant")


def _cubic_weights(t):
    t2 = t * t
    t3 = t2 * t
    return (
        (-t3 + 3 * t2 - 3 * t + 1) / 6,
        (3 * t3 - 6 * t2 + 4) / 6,
        (-3 * t3 + 3 * t2 + 3 * t + 1) / 6,
        t3 / 6,
    )


def _reflect_index(mx, index, n: int):
    """SciPy reflect (edge not repeated), the tap extension ``mode='constant'`` uses inside the array."""
    if n <= 1:
        return mx.zeros(index.shape, dtype=mx.int32)
    period = 2 * n - 2
    reflected = mx.remainder(index, period)
    reflected = mx.where(reflected < 0, reflected + period, reflected)
    reflected = mx.where(reflected >= n, period - reflected, reflected)
    return reflected.astype(mx.int32)


def _gather(mx, coef, yy, xx):
    height, width = coef.shape
    yy = _reflect_index(mx, yy, int(height))
    xx = _reflect_index(mx, xx, int(width))
    flat = mx.reshape(coef, (-1,))
    index = yy * int(width) + xx
    sampled = mx.take(flat, mx.reshape(index, (-1,)), axis=0)
    return mx.reshape(sampled, yy.shape)


def _resample(mx, coef, matrix, offset, out_shape: tuple[int, int], order: int):
    oh, ow = int(out_shape[0]), int(out_shape[1])
    height, width = coef.shape
    ys = mx.arange(oh, dtype=mx.float32).reshape((oh, 1))
    xs = mx.arange(ow, dtype=mx.float32).reshape((1, ow))
    mat = mx.array(np.asarray(matrix, np.float32))
    off = mx.array(np.asarray(offset, np.float32).reshape(2))
    sy = mat[0, 0] * ys + mat[0, 1] * xs + off[0]
    sx = mat[1, 0] * ys + mat[1, 1] * xs + off[1]
    inside = (sy >= 0) & (sy <= (height - 1)) & (sx >= 0) & (sx <= (width - 1))
    iy = mx.floor(sy).astype(mx.int32)
    ix = mx.floor(sx).astype(mx.int32)
    ty = (sy - iy.astype(mx.float32)).astype(mx.float32)
    tx = (sx - ix.astype(mx.float32)).astype(mx.float32)
    acc = mx.zeros((oh, ow), dtype=mx.float32)
    if order <= 1:
        y_taps = ((0, 1 - ty), (1, ty))
        x_taps = ((0, 1 - tx), (1, tx))
        for ky, wy in y_taps:
            for kx, wx in x_taps:
                acc = acc + wy * wx * _gather(mx, coef, iy + ky, ix + kx)
    else:
        for ky, wy in enumerate(_cubic_weights(ty)):
            for kx, wx in enumerate(_cubic_weights(tx)):
                acc = acc + wy * wx * _gather(mx, coef, iy + (ky - 1), ix + (kx - 1))
    return mx.where(inside, acc, mx.zeros((oh, ow), dtype=mx.float32))


def _pad_reflect1(mx, image):
    """One-pixel SciPy ``mirror`` pad (numpy ``reflect``): the edge pixel is not repeated."""
    height, width = image.shape
    if int(height) == 1:
        top = bot = image
    else:
        top, bot = image[1:2, :], image[-2:-1, :]
    mid = mx.concatenate([top, image, bot], axis=0)
    if int(width) == 1:
        left = right = mid
    else:
        left, right = mid[:, 1:2], mid[:, -2:-1]
    return mx.concatenate([left, mid, right], axis=1)


def _conv_mirror(mx, image, kernel: np.ndarray):
    height, width = image.shape
    flipped = np.asarray(kernel, np.float32)[::-1, ::-1]
    padded = _pad_reflect1(mx, image)
    acc = mx.zeros((int(height), int(width)), dtype=mx.float32)
    for ky in range(3):
        for kx in range(3):
            patch = padded[ky:ky + int(height), kx:kx + int(width)]
            acc = acc + patch * float(flipped[ky, kx])
    return acc


def _debayer_whole(mx, image, pattern: str, k_g: np.ndarray, k_rb: np.ndarray):
    height, width = image.shape
    masks = {c: mx.zeros((int(height), int(width)), dtype=mx.bool_) for c in "RGB"}
    for index, color in enumerate(pattern):
        r, c = divmod(index, 2)
        masks[color][r::2, c::2] = True
    finite = mx.isfinite(image)
    clean = mx.where(finite, image, mx.array(0.0, dtype=mx.float32))
    zero = mx.array(0.0, dtype=mx.float32)
    one = mx.array(1.0, dtype=mx.float32)
    nan = mx.array(np.nan, dtype=mx.float32)
    tiny = mx.array(1e-12, dtype=mx.float32)
    planes = []
    for color in "RGB":
        known = masks[color] & finite
        weight = mx.where(known, one, zero)
        kernel = k_g if color == "G" else k_rb
        num = _conv_mirror(mx, clean * weight, kernel)
        den = _conv_mirror(mx, weight, kernel)
        plane = mx.where(den > 0, num / mx.maximum(den, tiny), nan)
        plane = mx.where(weight > 0, clean, plane)
        planes.append(plane.astype(mx.float32))
    return mx.stack(planes, axis=-1)


# ---------------------------------------------------------------------------------------------------------------
# integrate reductions (float32). NaNs become +inf before the sort so they land after every finite sample
# on both numpy and MLX (MLX sorts NaN last, but a float32 +inf is enough and does not depend on that).
# ---------------------------------------------------------------------------------------------------------------
def _expand0(mx, a):
    return mx.reshape(a, (1,) + tuple(int(s) for s in a.shape))


def _nanstd(mx, a, axis: int = 0, ddof: int = 0):
    finite = mx.isfinite(a)
    count = mx.sum(finite.astype(mx.float32), axis=axis)
    filled = mx.where(finite, a, mx.array(0.0, dtype=mx.float32))
    mean = mx.sum(filled, axis=axis) / mx.maximum(count, mx.array(1.0, dtype=mx.float32))
    delta = mx.where(finite, (a - _expand0(mx, mean)) ** 2, mx.array(0.0, dtype=mx.float32))
    denom = mx.maximum(count - float(ddof), mx.array(1.0, dtype=mx.float32))
    sd = mx.sqrt(mx.maximum(mx.sum(delta, axis=axis) / denom, mx.array(0.0, dtype=mx.float32)))
    return mx.where(count > ddof, sd, mx.array(np.nan, dtype=mx.float32))


def _nanmean(mx, a, axis: int = 0):
    finite = mx.isfinite(a)
    count = mx.sum(finite.astype(mx.float32), axis=axis)
    filled = mx.where(finite, a, mx.array(0.0, dtype=mx.float32))
    mean = mx.sum(filled, axis=axis) / mx.maximum(count, mx.array(1.0, dtype=mx.float32))
    return mx.where(count > 0, mean, mx.array(np.nan, dtype=mx.float32))


def _nanmedian0(mx, a):
    work = mx.where(mx.isnan(a), mx.array(np.inf, dtype=mx.float32), a.astype(mx.float32))
    ordered = mx.sort(work, axis=0)
    count = mx.sum(mx.isfinite(a).astype(mx.int32), axis=0)
    lo = mx.maximum((count - 1) // 2, 0).astype(mx.int32)
    hi = mx.maximum(count // 2, 0).astype(mx.int32)
    vlo = mx.take_along_axis(ordered, _expand0(mx, lo), axis=0)[0]
    vhi = mx.take_along_axis(ordered, _expand0(mx, hi), axis=0)[0]
    out = (vlo + vhi) / mx.array(2.0, dtype=mx.float32)
    return mx.where(count > 0, out, mx.array(np.nan, dtype=mx.float32))


def _noise_floor(mx, cube, gpu):
    sd = _nanstd(mx, cube, axis=0, ddof=1)
    count = mx.sum(mx.isfinite(cube).astype(mx.int32), axis=0)
    if bool(mx.any((count >= 2) & ~mx.isfinite(sd))):
        raise gpu.GpuResultError("integrate: non-finite per-pixel spread (noise floor) where samples exist")
    if sd.ndim == 3:
        flat = mx.reshape(sd, (-1, int(sd.shape[-1])))
        floor = _nanmedian0(mx, flat)
        return mx.where(mx.isfinite(floor), floor, mx.array(0.0, dtype=mx.float32))
    flat = mx.reshape(sd, (-1, 1))
    floor = _nanmedian0(mx, flat)
    value = float(np.asarray(_host(mx, floor)).reshape(-1)[0])
    return value if np.isfinite(value) else 0.0


def _check_stats(mx, keep, center, sigma, floor, gpu) -> None:
    count = mx.sum(keep.astype(mx.int32), axis=0)
    bad = ((count >= 1) & ~mx.isfinite(center)) | ((count >= 2) & ~mx.isfinite(sigma))
    floor_ok = np.all(np.isfinite(np.asarray(_host(mx, floor)))) if not isinstance(floor, (float, int)) else np.isfinite(floor)
    if bool(mx.any(bad)) or not bool(floor_ok):
        raise gpu.GpuResultError(
            "integrate: non-finite rejection statistics (center/sigma/noise floor) where samples exist")


def _clip(mx, cube, params, gpu):
    valid = mx.isfinite(cube)
    if params.rejection == "none" or cube.shape[0] < params.min_frames_for_rejection:
        return valid
    floor = _noise_floor(mx, cube, gpu) if cube.shape[0] >= 2 else 0.0
    keep = valid
    for _ in range(int(params.iterations)):
        work = mx.where(keep, cube, mx.array(np.nan, dtype=mx.float32))
        center = _nanmedian0(mx, work)
        sigma = _nanmedian0(mx, mx.abs(work - _expand0(mx, center))) * 1.4826
        if params.rejection == "winsorized":
            for _w in range(3):
                lo = center - 1.5 * sigma
                hi = center + 1.5 * sigma
                wins = mx.clip(work, _expand0(mx, lo), _expand0(mx, hi))
                center = _nanmean(mx, wins, axis=0)
                sigma = _nanstd(mx, wins, axis=0, ddof=0) * 1.134
        _check_stats(mx, keep, center, sigma, floor, gpu)
        sigma = mx.maximum(sigma, floor)
        sigma = mx.where(mx.isfinite(sigma), sigma, mx.array(np.inf, dtype=mx.float32))
        low = _expand0(mx, center - params.kappa_low * sigma)
        high = _expand0(mx, center + params.kappa_high * sigma)
        new_keep = keep & (cube >= low) & (cube <= high)
        survived = mx.sum(new_keep.astype(mx.int32), axis=0)
        new_keep = mx.where(_expand0(mx, survived) >= 2, new_keep, keep)
        if bool(mx.all(new_keep == keep)):
            break
        keep = new_keep
    return keep


def _step(mx, name: str) -> None:
    check = getattr(mx, "_check", None)
    if check is not None:
        check(name)


def _poison(mx, name: str, array):
    poison = getattr(mx, "_poison", None)
    if poison is None:
        return array
    return poison(name, array)


def _eval(mx, *arrays) -> None:
    ev = getattr(mx, "eval", None)
    if ev is not None:
        ev(*arrays)


def _host(mx, array) -> np.ndarray:
    if getattr(mx, "FAKE", False):
        data = array._a if hasattr(array, "_a") else array
        return np.array(data, copy=True)
    _eval(mx, array)
    return np.array(array)
