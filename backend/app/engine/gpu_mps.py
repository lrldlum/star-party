"""PyTorch MPS (Apple Metal) backend for debayer, warp, integrate and stretch.

``STACK_BACKEND=mps`` requires a usable MPS device. ``auto`` tries CUDA, then MPS,
then MLX Metal, then the CPU. A missing PyTorch install, a Mac without MPS, or an
op that MPS rejects falls back to the CPU. ``STACK_FAKE_MPS=1`` runs the same
math on NumPy so tests can exercise detection and fallback without an Apple GPU.
"""

from __future__ import annotations

import os
from typing import Any

import numpy as np

METAL_WARP_BAND_ROWS = 256
METAL_DEBAYER_BAND_ROWS = 256

_K_RB = np.array([[1, 2, 1], [2, 4, 2], [1, 2, 1]], dtype=np.float32)
_K_G = np.array([[0, 1, 0], [1, 4, 1], [0, 1, 0]], dtype=np.float32)


class _FakeMps:
    """NumPy stand-in used only when STACK_FAKE_MPS=1."""

    FAKE = True

    def __init__(self) -> None:
        self._fail_on = ""
        self._nan_on = ""

    def reset(self) -> None:
        self._fail_on = ""
        self._nan_on = ""

    def check(self, name: str) -> None:
        if self._fail_on and self._fail_on == name:
            raise RuntimeError(f"fake MPS refused {name}")

    def poison(self, name: str, array: np.ndarray) -> np.ndarray:
        if self._nan_on and self._nan_on == name:
            out = np.array(array, copy=True, dtype=np.float32)
            out.reshape(-1)[0] = np.nan
            return out
        return array


_FAKE = _FakeMps()


def fake_runtime() -> _FakeMps:
    return _FAKE


def probe() -> tuple[Any, str]:
    """Return ``(runtime, "ok")`` or ``(None, reason)``. Never raises."""
    fake_requested = os.environ.get("STACK_FAKE_MPS") == "1"
    if fake_requested:
        if int(os.environ.get("FAKE_MPS_DEVICES", "1")) < 1:
            return None, "no MPS device"
        sample = np.arange(8, dtype=np.float32)
        if float((sample * 2).sum()) != 56.0:
            return None, "MPS test kernel gave a wrong result"
        return _FAKE, "ok"
    try:
        import torch
    except Exception as exc:
        return None, f"PyTorch not available ({exc.__class__.__name__}: {exc})"
    if getattr(torch, "FAKE", False):
        return None, "PyTorch not available (fake shim ignored without STACK_FAKE_MPS=1)"
    try:
        built = bool(getattr(torch.backends.mps, "is_built", lambda: True)())
        available = bool(torch.backends.mps.is_available())
    except Exception as exc:
        return None, f"MPS not usable ({exc.__class__.__name__}: {exc})"
    if not built:
        return None, "PyTorch was built without MPS"
    if not available:
        return None, "no MPS device"
    try:
        device = torch.device("mps")
        sample = torch.arange(8, dtype=torch.float32, device=device)
        total = (sample * 2).sum()
        if float(total.cpu()) != 56.0:
            return None, "MPS test kernel gave a wrong result"
    except Exception as exc:
        return None, f"MPS not usable ({exc.__class__.__name__}: {exc})"
    return torch, "ok"


def device_name(runtime: Any) -> str:
    if getattr(runtime, "FAKE", False):
        return "FakeMPS (numpy shim, no GPU)"
    try:
        import subprocess

        text = subprocess.check_output(
            ["sysctl", "-n", "machdep.cpu.brand_string"],
            text=True,
            timeout=5,
        ).strip()
        if text:
            return f"Apple Metal GPU ({text})"
    except Exception:
        pass
    return "Apple Metal GPU"


def free_pool(runtime: Any) -> None:
    if getattr(runtime, "FAKE", False):
        return
    try:
        runtime.mps.empty_cache()
    except Exception:
        pass


def _is_fake(runtime: Any) -> bool:
    return bool(getattr(runtime, "FAKE", False))


def _step(runtime: Any, name: str) -> None:
    if _is_fake(runtime):
        runtime.check(name)


def _poison(runtime: Any, name: str, array: np.ndarray) -> np.ndarray:
    if _is_fake(runtime):
        return runtime.poison(name, array)
    return array


def _to_device(runtime: Any, array: np.ndarray):
    if _is_fake(runtime):
        return np.ascontiguousarray(array, dtype=np.float32)
    tensor = runtime.as_tensor(np.ascontiguousarray(array, dtype=np.float32), device="mps")
    return tensor


def _to_host(runtime: Any, value) -> np.ndarray:
    if _is_fake(runtime):
        return np.array(value, copy=True)
    return value.detach().to("cpu").numpy()


def _pad_reflect1_np(image: np.ndarray) -> np.ndarray:
    height, width = image.shape
    if height == 1:
        top = bot = image
    else:
        top, bot = image[1:2, :], image[-2:-1, :]
    mid = np.concatenate([top, image, bot], axis=0)
    if width == 1:
        left = right = mid
    else:
        left, right = mid[:, 1:2], mid[:, -2:-1]
    return np.concatenate([left, mid, right], axis=1)


def _conv_mirror_np(image: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    height, width = image.shape
    flipped = np.asarray(kernel, np.float32)[::-1, ::-1]
    padded = _pad_reflect1_np(image)
    acc = np.zeros((height, width), dtype=np.float32)
    for ky in range(3):
        for kx in range(3):
            acc += padded[ky:ky + height, kx:kx + width] * float(flipped[ky, kx])
    return acc


def _debayer_np(image: np.ndarray, pattern: str) -> np.ndarray:
    height, width = image.shape
    masks = {c: np.zeros((height, width), dtype=bool) for c in "RGB"}
    for index, color in enumerate(pattern):
        r, c = divmod(index, 2)
        masks[color][r::2, c::2] = True
    finite = np.isfinite(image)
    clean = np.where(finite, image, 0.0).astype(np.float32)
    planes = []
    for color in "RGB":
        known = masks[color] & finite
        weight = known.astype(np.float32)
        kernel = _K_G if color == "G" else _K_RB
        num = _conv_mirror_np(clean * weight, kernel)
        den = _conv_mirror_np(weight, kernel)
        plane = np.where(den > 0, num / np.maximum(den, 1e-12), np.nan)
        plane = np.where(weight > 0, clean, plane)
        planes.append(plane.astype(np.float32))
    return np.stack(planes, axis=-1)


def _debayer_torch(torch, image: np.ndarray, pattern: str) -> np.ndarray:
    tensor = _to_device(torch, image)
    height, width = image.shape
    finite = torch.isfinite(tensor)
    clean = torch.where(finite, tensor, torch.zeros_like(tensor))
    planes = []
    yy = torch.arange(height, device=tensor.device).reshape(height, 1)
    xx = torch.arange(width, device=tensor.device).reshape(1, width)
    for index, color in enumerate(pattern):
        r, c = divmod(index, 2)
        mask = ((yy % 2) == r) & ((xx % 2) == c)
        known = mask & finite
        weight = known.to(torch.float32)
        kernel = _K_G if color == "G" else _K_RB
        num = _conv_mirror_torch(torch, clean * weight, kernel)
        den = _conv_mirror_torch(torch, weight, kernel)
        plane = torch.where(den > 0, num / torch.clamp(den, min=1e-12), torch.full_like(num, float("nan")))
        plane = torch.where(weight > 0, clean, plane)
        planes.append(plane)
    stacked = torch.stack(planes, dim=-1)
    return _to_host(torch, stacked)


def _conv_mirror_torch(torch, image, kernel: np.ndarray):
    height, width = int(image.shape[0]), int(image.shape[1])
    if height == 1:
        top = bot = image
    else:
        top, bot = image[1:2, :], image[-2:-1, :]
    mid = torch.cat([top, image, bot], dim=0)
    if width == 1:
        left = right = mid
    else:
        left, right = mid[:, 1:2], mid[:, -2:-1]
    padded = torch.cat([left, mid, right], dim=1)
    weight = torch.as_tensor(np.asarray(kernel, np.float32)[::-1, ::-1].copy(), device=image.device)
    weight = weight.reshape(1, 1, 3, 3)
    inp = padded.reshape(1, 1, height + 2, width + 2)
    out = torch.nn.functional.conv2d(inp, weight)
    return out.reshape(height, width)


def debayer_device(runtime, image: np.ndarray, pattern: str, out: np.ndarray, h: int) -> np.ndarray:
    _step(runtime, "debayer")
    from .debayer import _expected_finite_ok

    rows = max(2, METAL_DEBAYER_BAND_ROWS // 2 * 2)
    halo = 2
    pattern = pattern.upper()
    for y0 in range(0, h, rows):
        y1 = min(h, y0 + rows)
        a0, a1 = max(0, y0 - halo), min(h, y1 + halo)
        host_part = np.asarray(image[a0:a1], dtype=np.float32)
        if _is_fake(runtime):
            band_full = _debayer_np(host_part, pattern)
        else:
            band_full = _debayer_torch(runtime, host_part, pattern)
        band_full = _poison(runtime, "debayer", band_full)
        band = band_full[y0 - a0:y0 - a0 + (y1 - y0)]
        if not _expected_finite_ok(host_part, band, y0 - a0, y0 - a0 + (y1 - y0)):
            from . import gpu
            raise gpu.GpuResultError(f"debayer rows {y0}-{y1}: non-finite pixels where the input has data")
        out[y0:y1] = band
    return out


def _cpu_spline(plane: np.ndarray, order: int) -> np.ndarray:
    from scipy.ndimage import spline_filter
    return spline_filter(plane, int(order), output=np.float32, mode="constant")


def _cubic_weights(t: np.ndarray):
    t2 = t * t
    t3 = t2 * t
    return (
        (-t3 + 3 * t2 - 3 * t + 1) / 6,
        (3 * t3 - 6 * t2 + 4) / 6,
        (-3 * t3 + 3 * t2 + 3 * t + 1) / 6,
        t3 / 6,
    )


def _reflect_index_np(index: np.ndarray, n: int) -> np.ndarray:
    if n <= 1:
        return np.zeros(index.shape, dtype=np.int32)
    period = 2 * n - 2
    reflected = np.remainder(index, period)
    reflected = np.where(reflected < 0, reflected + period, reflected)
    reflected = np.where(reflected >= n, period - reflected, reflected)
    return reflected.astype(np.int32)


def _resample_np(coef, matrix, offset, out_shape, order: int) -> np.ndarray:
    oh, ow = int(out_shape[0]), int(out_shape[1])
    height, width = coef.shape
    ys = np.arange(oh, dtype=np.float32).reshape((oh, 1))
    xs = np.arange(ow, dtype=np.float32).reshape((1, ow))
    mat = np.asarray(matrix, np.float32)
    off = np.asarray(offset, np.float32).reshape(2)
    sy = mat[0, 0] * ys + mat[0, 1] * xs + off[0]
    sx = mat[1, 0] * ys + mat[1, 1] * xs + off[1]
    inside = (sy >= 0) & (sy <= (height - 1)) & (sx >= 0) & (sx <= (width - 1))
    iy = np.floor(sy).astype(np.int32)
    ix = np.floor(sx).astype(np.int32)
    ty = (sy - iy.astype(np.float32)).astype(np.float32)
    tx = (sx - ix.astype(np.float32)).astype(np.float32)
    acc = np.zeros((oh, ow), dtype=np.float32)

    def gather(yy, xx):
        yy = _reflect_index_np(yy, height)
        xx = _reflect_index_np(xx, width)
        return coef[yy, xx]

    if order <= 1:
        y_taps = ((0, 1 - ty), (1, ty))
        x_taps = ((0, 1 - tx), (1, tx))
        for ky, wy in y_taps:
            for kx, wx in x_taps:
                acc = acc + wy * wx * gather(iy + ky, ix + kx)
    else:
        for ky, wy in enumerate(_cubic_weights(ty)):
            for kx, wx in enumerate(_cubic_weights(tx)):
                acc = acc + wy * wx * gather(iy + (ky - 1), ix + (kx - 1))
    return np.where(inside, acc, np.zeros((oh, ow), dtype=np.float32))


def _resample_torch(torch, coef, matrix, offset, out_shape, order: int) -> np.ndarray:
    host = _resample_np(
        _to_host(torch, coef) if not isinstance(coef, np.ndarray) else coef,
        matrix, offset, out_shape, order,
    )
    # Keep the heavy gather on MPS: upload coefficients, compute coordinates on device,
    # then gather. Coordinate math stays float32 like the MLX path.
    device_coef = coef if not isinstance(coef, np.ndarray) else _to_device(torch, coef)
    oh, ow = int(out_shape[0]), int(out_shape[1])
    height, width = int(device_coef.shape[0]), int(device_coef.shape[1])
    ys = torch.arange(oh, dtype=torch.float32, device=device_coef.device).reshape((oh, 1))
    xs = torch.arange(ow, dtype=torch.float32, device=device_coef.device).reshape((1, ow))
    mat = torch.as_tensor(np.asarray(matrix, np.float32), device=device_coef.device)
    off = torch.as_tensor(np.asarray(offset, np.float32).reshape(2), device=device_coef.device)
    sy = mat[0, 0] * ys + mat[0, 1] * xs + off[0]
    sx = mat[1, 0] * ys + mat[1, 1] * xs + off[1]
    inside = (sy >= 0) & (sy <= (height - 1)) & (sx >= 0) & (sx <= (width - 1))
    iy = torch.floor(sy).to(torch.int32)
    ix = torch.floor(sx).to(torch.int32)
    ty = (sy - iy.to(torch.float32)).to(torch.float32)
    tx = (sx - ix.to(torch.float32)).to(torch.float32)
    acc = torch.zeros((oh, ow), dtype=torch.float32, device=device_coef.device)

    def reflect(index, n: int):
        if n <= 1:
            return torch.zeros_like(index)
        period = 2 * n - 2
        reflected = torch.remainder(index, period)
        reflected = torch.where(reflected < 0, reflected + period, reflected)
        reflected = torch.where(reflected >= n, period - reflected, reflected)
        return reflected.to(torch.int64)

    def gather(yy, xx):
        yy = reflect(yy, height)
        xx = reflect(xx, width)
        return device_coef[yy, xx]

    if order <= 1:
        y_taps = ((0, 1 - ty), (1, ty))
        x_taps = ((0, 1 - tx), (1, tx))
        for ky, wy in y_taps:
            for kx, wx in x_taps:
                acc = acc + wy * wx * gather(iy + ky, ix + kx)
    else:
        tw = _cubic_weights_torch(torch, ty)
        xw = _cubic_weights_torch(torch, tx)
        for ky, wy in enumerate(tw):
            for kx, wx in enumerate(xw):
                acc = acc + wy * wx * gather(iy + (ky - 1), ix + (kx - 1))
    result = torch.where(inside, acc, torch.zeros_like(acc))
    out = _to_host(torch, result)
    # host is unused except as a shape check if the device path ever disagrees in tests
    if out.shape != host.shape:
        raise RuntimeError("MPS warp produced the wrong shape")
    return out


def _cubic_weights_torch(torch, t):
    t2 = t * t
    t3 = t2 * t
    return (
        (-t3 + 3 * t2 - 3 * t + 1) / 6,
        (3 * t3 - 6 * t2 + 4) / 6,
        (-3 * t3 + 3 * t2 + 3 * t + 1) / 6,
        t3 / 6,
    )


def warp_device(runtime, planes, matrix_rc, band_offset, h, w, oh, ow, nplanes, order, out3, out):
    _step(runtime, "warp")
    from . import gpu

    rows = max(8, METAL_WARP_BAND_ROWS)
    bands = [(y0, min(oh, y0 + rows)) for y0 in range(0, oh, rows)]
    ones = np.ones((h, w), dtype=np.float32)
    valid: list[np.ndarray] = []
    resample = _resample_np if _is_fake(runtime) else (lambda *a, **k: _resample_torch(runtime, *a, **k))
    coef_ones = ones if _is_fake(runtime) else _to_device(runtime, ones)
    for y0, y1 in bands:
        cov = resample(coef_ones, matrix_rc, np.asarray(band_offset(y0), np.float64), (y1 - y0, ow), 1)
        if not np.all(np.isfinite(cov)):
            raise gpu.GpuResultError(f"warp coverage rows {y0}-{y1}: non-finite values")
        valid.append(cov > 0.999)
    for c in range(nplanes):
        plane = np.asarray(planes[..., c], dtype=np.float32)
        if not np.isfinite(plane).all():
            plane = np.nan_to_num(plane, nan=float(np.nanmedian(plane)))
        coef_h = _cpu_spline(plane, order) if order > 1 else plane
        coef = coef_h if _is_fake(runtime) else _to_device(runtime, coef_h)
        for (y0, y1), ok in zip(bands, valid):
            res = resample(coef, matrix_rc, np.asarray(band_offset(y0), np.float64), (y1 - y0, ow), order)
            res = _poison(runtime, "warp", res)
            if not np.all(np.isfinite(res) | ~ok):
                raise gpu.GpuResultError(
                    f"warp plane {c} rows {y0}-{y1}: non-finite pixels inside the coverage")
            out3[y0:y1, :, c] = np.where(ok, res, np.float32(np.nan))
    return out


def _integrate_chunk_np(cube: np.ndarray, wv: np.ndarray, params) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    valid = np.isfinite(cube)
    keep = valid
    if params.rejection != "none" and cube.shape[0] >= params.min_frames_for_rejection:
        for _ in range(int(params.iterations)):
            work = np.where(keep, cube, np.nan)
            center = np.nanmedian(work, axis=0)
            sigma = np.nanmedian(np.abs(work - center), axis=0) * 1.4826
            if params.rejection == "winsorized":
                for _w in range(3):
                    lo = center - 1.5 * sigma
                    hi = center + 1.5 * sigma
                    wins = np.clip(work, lo, hi)
                    center = np.nanmean(wins, axis=0)
                    finite = np.isfinite(wins)
                    count = finite.sum(axis=0)
                    filled = np.where(finite, wins, 0.0)
                    mean = filled.sum(axis=0) / np.maximum(count, 1)
                    var = np.where(finite, (wins - mean) ** 2, 0.0).sum(axis=0) / np.maximum(count, 1)
                    sigma = np.sqrt(np.maximum(var, 0.0)) * 1.134
            sigma = np.maximum(sigma, 0.0)
            low = center - params.kappa_low * sigma
            high = center + params.kappa_high * sigma
            new_keep = keep & (cube >= low) & (cube <= high)
            survived = new_keep.sum(axis=0)
            new_keep = np.where(survived >= 2, new_keep, keep)
            if np.array_equal(new_keep, keep):
                break
            keep = new_keep
    ww = np.where(keep, wv, 0.0)
    num = np.sum(np.where(keep, cube, 0.0) * ww, axis=0)
    den = np.sum(ww, axis=0)
    chunk = num / np.maximum(den, 1e-12)
    chunk = np.where(den <= 0, np.nan, chunk).astype(np.float32)
    axes = tuple(range(1, cube.ndim))
    covered = valid.sum(axis=axes).astype(np.float64)
    rejected = (valid & ~keep).sum(axis=axes).astype(np.float64)
    cov = valid.any(axis=-1) if cube.ndim == 4 else valid
    coverage = cov.sum(axis=0).astype(np.int32)
    return chunk, coverage, rejected, covered


def _integrate_chunk_torch(torch, frames_band, wv, params):
    cube = torch.stack([_to_device(torch, np.asarray(part, dtype=np.float32)) for part in frames_band], dim=0)
    weights = _to_device(torch, np.asarray(wv, dtype=np.float32))
    valid = torch.isfinite(cube)
    keep = valid
    if params.rejection != "none" and cube.shape[0] >= params.min_frames_for_rejection:
        for _ in range(int(params.iterations)):
            work = torch.where(keep, cube, torch.full_like(cube, float("nan")))
            center = torch.nanmedian(work, dim=0).values
            sigma = torch.nanmedian(torch.abs(work - center), dim=0).values * 1.4826
            if params.rejection == "winsorized":
                for _w in range(3):
                    lo = center - 1.5 * sigma
                    hi = center + 1.5 * sigma
                    wins = torch.clamp(work, lo, hi)
                    center = torch.nanmean(wins, dim=0)
                    finite = torch.isfinite(wins)
                    count = finite.to(torch.float32).sum(dim=0)
                    filled = torch.where(finite, wins, torch.zeros_like(wins))
                    mean = filled.sum(dim=0) / torch.clamp(count, min=1.0)
                    var = torch.where(finite, (wins - mean) ** 2, torch.zeros_like(wins)).sum(dim=0) / torch.clamp(count, min=1.0)
                    sigma = torch.sqrt(torch.clamp(var, min=0.0)) * 1.134
            sigma = torch.clamp(sigma, min=0.0)
            low = center - params.kappa_low * sigma
            high = center + params.kappa_high * sigma
            new_keep = keep & (cube >= low) & (cube <= high)
            survived = new_keep.to(torch.int32).sum(dim=0)
            new_keep = torch.where(survived >= 2, new_keep, keep)
            if bool(torch.equal(new_keep, keep)):
                break
            keep = new_keep
    ww = torch.where(keep, weights, torch.zeros_like(weights))
    num = torch.sum(torch.where(keep, cube, torch.zeros_like(cube)) * ww, dim=0)
    den = torch.sum(ww, dim=0)
    chunk = num / torch.clamp(den, min=1e-12)
    chunk = torch.where(den <= 0, torch.full_like(chunk, float("nan")), chunk)
    axes = tuple(range(1, cube.ndim))
    covered = valid.to(torch.float32).sum(dim=axes)
    rejected = (valid & ~keep).to(torch.float32).sum(dim=axes)
    cov = valid.any(dim=-1) if cube.ndim == 4 else valid
    coverage = cov.to(torch.int32).sum(dim=0)
    return (
        _to_host(torch, chunk).astype(np.float32),
        _to_host(torch, coverage).astype(np.int32),
        _to_host(torch, rejected).astype(np.float64),
        _to_host(torch, covered).astype(np.float64),
    )


def integrate_device(runtime, frames, wv: np.ndarray, params, shape, rows: int):
    _step(runtime, "integrate")
    from . import gpu
    from .preempt import check as preempt_check

    h = shape[0]
    out = np.full(shape, np.nan, dtype=np.float32)
    coverage = np.zeros(shape[:2], dtype=np.int32)
    rejected = np.zeros(len(frames), dtype=np.float64)
    covered = np.zeros(len(frames), dtype=np.float64)
    all_pos = bool((np.asarray(wv) > 0).all())
    for y0 in range(0, h, rows):
        preempt_check()
        y1 = min(h, y0 + rows)
        band = [np.asarray(f[y0:y1], dtype=np.float32) for f in frames]
        if _is_fake(runtime):
            cube = np.stack(band, axis=0)
            chunk, cov, rj, cvd = _integrate_chunk_np(cube, wv, params)
        else:
            try:
                chunk, cov, rj, cvd = _integrate_chunk_torch(runtime, band, wv, params)
            except Exception as exc:
                # MPS does not implement every reduction. The caller falls back to CPU.
                raise RuntimeError(f"MPS integrate is not supported for this frame ({exc})") from exc
        chunk = _poison(runtime, "integrate", chunk)
        expect = np.any(np.isfinite(np.stack(band, axis=0)), axis=0)
        fin = np.isfinite(chunk)
        bad = (fin != expect) if all_pos else (fin & ~expect)
        if bool(np.any(bad)):
            raise gpu.GpuResultError(f"integrate rows {y0}-{y1}: result does not match the frame coverage")
        out[y0:y1] = chunk
        coverage[y0:y1] = cov
        rejected += rj
        covered += cvd
    return out, coverage, rejected, covered


def stretch_plane(runtime, xr: np.ndarray, mode: str, midtone: float, beta: float) -> np.ndarray:
    """Apply the STF, linear or arcsinh curve on MPS. Other modes stay on the CPU."""
    _step(runtime, "stretch")
    data = np.asarray(xr, dtype=np.float32)
    if mode not in {"stf", "linear", "arcsinh"}:
        raise RuntimeError(f"MPS stretch does not implement {mode}")
    if _is_fake(runtime):
        if mode == "linear":
            out = data
        elif mode == "arcsinh":
            out = np.arcsinh(beta * data) / np.arcsinh(beta)
        else:
            m = np.float32(midtone)
            with np.errstate(all="ignore"):
                out = ((m - 1) * data) / ((2 * m - 1) * data - m)
            out = np.where(data <= 0, 0.0, np.where(data >= 1, 1.0, out))
        out = np.clip(out, 0, 1).astype(np.float32)
    else:
        tensor = _to_device(runtime, data)
        if mode == "linear":
            stretched = tensor
        elif mode == "arcsinh":
            stretched = runtime.asinh(beta * tensor) / float(np.arcsinh(beta))
        else:
            m = float(midtone)
            stretched = ((m - 1) * tensor) / ((2 * m - 1) * tensor - m)
            stretched = runtime.where(tensor <= 0, runtime.zeros_like(tensor),
                                      runtime.where(tensor >= 1, runtime.ones_like(tensor), stretched))
        out = np.clip(_to_host(runtime, stretched), 0, 1).astype(np.float32)
    return _poison(runtime, "stretch", out)


def stretch_device(runtime, image: np.ndarray) -> np.ndarray:
    """Asinh stretch of a linear RGB/mono image to float32 in [0, 1]."""
    _step(runtime, "stretch")
    data = np.asarray(image, dtype=np.float32)
    mono = data.ndim == 2
    rgb = np.repeat(data[..., None], 3, axis=2) if mono else data[..., :3]
    finite = rgb[np.isfinite(rgb)]
    lo = float(np.min(finite)) if finite.size else 0.0
    hi = float(np.max(finite)) if finite.size else 1.0
    span = max(hi - lo, 1e-6)
    scaled = np.clip((np.nan_to_num(rgb, nan=lo) - lo) / span, 0, 1).astype(np.float32)
    softened = 0.05
    if _is_fake(runtime):
        stretched = np.arcsinh(scaled / softened) / np.arcsinh(1.0 / softened)
        out = np.clip(stretched, 0, 1).astype(np.float32)
    else:
        tensor = _to_device(runtime, scaled)
        stretched = runtime.asinh(tensor / softened) / float(np.arcsinh(1.0 / softened))
        out = np.clip(_to_host(runtime, stretched), 0, 1).astype(np.float32)
    out = _poison(runtime, "stretch", out)
    if mono:
        return out[..., 0]
    return out
