#!/usr/bin/env python3
"""Star Party CUDA benchmark: CPU vs GPU stack times, and how many stacks one GPU runs at once.

    python benchmark.py                      # real-size ASI2600MC frames (6248x4176 16-bit RGGB FITS), 30 per stack
    python benchmark.py --frames 10 --concurrency 1,2   # quicker
    python benchmark.py --help

What one "stack" is (the same engine code the server runs, vendored in starparty_engine/):
    load FITS -> debayer -> detect stars -> match to the reference (triangle asterisms) -> warp (bicubic spline)
    -> normalize -> winsorized sigma-clip integration
Debayer, warp and integration run on the GPU in the CUDA runs (STACK_BACKEND=cuda); star detection, matching and
normalization stay on the CPU in both, as on the server. Each stack runs in its own process, like a server worker.

Everything is written under one temporary folder that is deleted at the end, also on an error or Ctrl-C. Only
results.json and summary.txt are kept (in --out). No network access.
"""

from __future__ import annotations

import argparse
import atexit
import json
import math
import multiprocessing as mp
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent

# ---- engine import: vendored package (the Windows zip) or the repo's backend/app/engine -------------------------
_fake = os.environ.get("STARPARTY_FAKE_CUPY_PATH")
if _fake:
    sys.path.insert(0, _fake)


def _import_engine():
    if (HERE / "starparty_engine").is_dir():
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        from starparty_engine import align, debayer, fitsio, gpu, integrate, stars  # noqa: F401
        return align, debayer, fitsio, gpu, integrate, stars, "vendored starparty_engine"
    backend = HERE.parent.parent  # backend/tools/cuda_bench -> backend
    sys.path.insert(0, str(backend))
    from app.engine import align, debayer, fitsio, gpu, integrate, stars  # noqa: F401
    return align, debayer, fitsio, gpu, integrate, stars, f"repo {backend / 'app' / 'engine'}"


ASI2600MC = (6248, 4176)  # width, height: ZWO ASI2600MC Pro, 16-bit, RGGB (docs/ASIAIR_STORAGE_SETUP.md)

# Parity tolerance (GPU final stack vs CPU final stack, and per-frame alignment transforms)
TOL = {
    "transform_max_px": 0.05,  # max difference of where the frame corners land, pixels
    "psnr_min_db": 60.0,  # PSNR over the CPU stack's data range
    "max_abs_rel": 0.01,  # max |GPU - CPU| / range
    "close_rel": 1e-4,  # a pixel is "close" when |diff| <= close_rel * range ...
    "close_fraction_min": 0.999,  # ... and at least this fraction of pixels must be close
    "nan_mask_agree_min": 0.9999,  # covered/uncovered pixels must agree
}


# =================================================================================================================
# synthetic ASIAIR frames
# =================================================================================================================
def make_frames(folder: Path, n: int, width: int, height: int, seed: int = 7, log=print) -> list[Path]:
    """n dithered 16-bit RGGB light frames with ASIAIR Plus header cards, like an ASI2600MC on a 600 mm Newtonian."""
    import numpy as np
    from astropy.io import fits

    rng = np.random.default_rng(seed)
    n_stars = max(150, int(1500 * width * height / (6248 * 4176)))
    sx = rng.uniform(-0.1, 1.1, n_stars) * width
    sy = rng.uniform(-0.1, 1.1, n_stars) * height
    flux = np.minimum(3000.0 * (rng.pareto(1.3, n_stars) + 1.0) ** 1.6, 3e6).astype(np.float32)
    col = np.clip(np.column_stack([1 + rng.normal(0, .25, n_stars), np.ones(n_stars), 1 - rng.normal(0, .25, n_stars)]),
                  0.4, 1.8)
    resp = np.array([0.72, 1.0, 0.62])
    sigma = 2.2  # px (FWHM ~5.2 px)
    rad = 9
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    cfa = np.empty((height, width), dtype=np.int8)  # 0=R 1=G 2=B, RGGB
    cfa[0::2, 0::2] = 0
    cfa[0::2, 1::2] = 1
    cfa[1::2, 0::2] = 1
    cfa[1::2, 1::2] = 2
    cx, cy = (width - 1) / 2, (height - 1) / 2
    r2 = ((xx - cx) ** 2 + (yy - cy) ** 2) / (cx ** 2 + cy ** 2)
    sky_rgb = np.array([700.0, 760.0, 420.0], dtype=np.float32)
    base = (sky_rgb[cfa] * (1.0 - 0.25 * r2) + 40.0 * (xx / width)).astype(np.float32)
    del r2
    gauss = None
    paths = []
    for i in range(n):
        t0 = time.time()
        dx, dy = rng.uniform(-12, 12, 2)
        th = np.radians(rng.uniform(-0.05, 0.05))
        px = cx + np.cos(th) * (sx - cx) - np.sin(th) * (sy - cy) + dx
        py = cy + np.sin(th) * (sx - cx) + np.cos(th) * (sy - cy) + dy
        img = base.copy()
        for x0, y0, f, c in zip(px, py, flux, col):
            if x0 < -rad or y0 < -rad or x0 >= width + rad or y0 >= height + rad:
                continue
            xa, xb = max(0, int(x0) - rad), min(width, int(x0) + rad + 1)
            ya, yb = max(0, int(y0) - rad), min(height, int(y0) + rad + 1)
            if xa >= xb or ya >= yb:
                continue
            gauss = np.exp(-((xx[ya:yb, xa:xb] - x0) ** 2 + (yy[ya:yb, xa:xb] - y0) ** 2) / (2 * sigma ** 2))
            gain = (f / (2 * np.pi * sigma ** 2)) * (resp * c).astype(np.float32)
            img[ya:yb, xa:xb] += gauss * gain[cfa[ya:yb, xa:xb]]
        if i == n // 2 and n >= 3:  # one satellite trail for the rejection to remove
            y_line = rng.uniform(0.3, 0.7) * height
            slope = rng.uniform(-0.2, 0.2)
            for x in range(0, width):
                y = int(y_line + slope * (x - cx))
                if 1 <= y < height - 1:
                    img[y - 1:y + 2, x] += 6000.0
        noise = rng.standard_normal(img.shape, dtype=np.float32)
        noise *= np.sqrt(np.maximum(img, 1.0) + 9.0)
        img += noise
        del noise
        img += 500.0  # bias
        hot = rng.integers(0, img.size, max(10, img.size // 20000))
        img.flat[hot] = 65000.0
        u16 = np.clip(np.round(img), 0, 65535).astype(np.uint16)
        del img
        hdr = fits.Header()
        for k, v in (("EXPTIME", 120.0), ("EXPOSURE", 120.0), ("DATE-OBS", f"2026-11-14T02:{i // 60 % 60:02d}:{i % 60:02d}.000"),
                     ("IMAGETYP", "Light"), ("XBINNING", 1), ("YBINNING", 1), ("GAIN", 100), ("OFFSET", 50),
                     ("XPIXSZ", 3.76), ("YPIXSZ", 3.76), ("CCD-TEMP", -10.0), ("SET-TEMP", -10.0),
                     ("INSTRUME", "ZWO ASI2600MC Pro"), ("TELESCOP", "600mm Newtonian"), ("FOCALLEN", 600.0),
                     ("BAYERPAT", "RGGB"), ("XBAYROFF", 0), ("YBAYROFF", 0), ("OBJECT", "M42")):
            hdr[k] = v
        p = folder / f"Light_M42_120.0s_Bin1_2600MC_gain100_{i:04d}.fit"
        fits.PrimaryHDU(u16, header=hdr).writeto(p, overwrite=True)
        paths.append(p)
        log(f"  frame {i + 1}/{n} ({time.time() - t0:.1f} s)")
    return paths


# =================================================================================================================
# one stack (runs in its own process)
# =================================================================================================================
class _GpuSampler(threading.Thread):
    """Polls the CuPy memory pool: peak bytes held by this process's stack (allocations + pool cache)."""

    def __init__(self, cp):
        super().__init__(daemon=True)
        self.cp, self.peak, self.peak_used, self.stop = cp, 0, 0, threading.Event()

    def sample(self):
        pool = self.cp.get_default_memory_pool()
        self.peak = max(self.peak, int(pool.total_bytes()))
        self.peak_used = max(self.peak_used, int(pool.used_bytes()))

    def run(self):
        while not self.stop.wait(0.02):
            try:
                self.sample()
            except Exception:
                return


def _corners(m, w, h):
    import numpy as np
    pts = np.array([[0, 0], [w - 1, 0], [0, h - 1], [w - 1, h - 1]], float)
    return pts @ np.asarray(m)[:, :2].T + np.asarray(m)[:, 2]


def run_stack(job: dict) -> dict:
    """One full stack. job: backend, frames, work, save_final, label. Returns timings, memory and transforms."""
    os.environ["STACK_BACKEND"] = job["backend"]
    os.environ["STACK_GPU_STRICT"] = "1" if job["backend"] == "cuda" else "0"
    import numpy as np
    align, debayer, fitsio, gpu, integrate, stars, _src = _import_engine()
    gpu.reset()
    res = {"label": job["label"], "backend": job["backend"], "ok": False, "oom": False, "error": None,
           "times": {}, "frames": len(job["frames"]), "pid": os.getpid()}
    cp = None
    sampler = None
    if job["backend"] == "cuda":
        mods = gpu.get_cupy()
        if mods is None:
            res["error"] = f"CUDA backend not available: {gpu.reason()}"
            return res
        cp = mods[0]
        sampler = _GpuSampler(cp)
        sampler.start()
    work = Path(job["work"])
    work.mkdir(parents=True, exist_ok=True)
    T = {k: 0.0 for k in ("load", "debayer", "stars_align", "warp", "normalize", "integrate")}

    def tick(key, t0):
        if cp is not None:
            cp.cuda.Device().synchronize()
            sampler.sample()
        T[key] += time.perf_counter() - t0

    t_all = time.perf_counter()
    try:
        ref_xy = ref_shape = ref_loc = ref_scale = None
        aligned_paths, weights, transforms = [], [], []
        for i, path in enumerate(job["frames"]):
            t0 = time.perf_counter()
            data, _hdr, info = fitsio.load_fits(path)
            tick("load", t0)
            t0 = time.perf_counter()
            rgb = debayer.debayer(data, info.bayerpat or "RGGB")
            tick("debayer", t0)
            del data
            t0 = time.perf_counter()
            st = stars.detect_stars(stars.luminance(rgb))
            if ref_xy is None:
                ref_xy, ref_shape = st.xy(), rgb.shape[:2]
                tr = align.Transform.identity()
            else:
                tr = align.find_transform(st.xy(), ref_xy)
            transforms.append(tr.matrix.tolist())
            tick("stars_align", t0)
            t0 = time.perf_counter()
            ap = work / f"aligned_{i:04d}.f32"
            mm = np.lib.format.open_memmap(ap, mode="w+", dtype=np.float32, shape=(ref_shape[0], ref_shape[1], 3))
            if i == 0:
                mm[...] = rgb
            else:
                align.warp(rgb, tr, ref_shape, out=mm)
            tick("warp", t0)
            del rgb
            t0 = time.perf_counter()
            stats = integrate.robust_stats_banded(mm)
            if ref_loc is None:
                ref_loc, ref_scale = stats
            norm = integrate.compute_normalization(mm, ref_loc, ref_scale, stats=stats)
            for y0 in range(0, mm.shape[0], 256):
                mm[y0:y0 + 256] = norm.apply(mm[y0:y0 + 256])
            mm.flush()
            weights.append(1.0 / max(norm.noise, 1e-9) ** 2)
            del mm
            aligned_paths.append(ap)
            tick("normalize", t0)
        t0 = time.perf_counter()
        frames = [np.load(p, mmap_mode="r") for p in aligned_paths]
        result = integrate.integrate(frames, weights, integrate.IntegrationParams())
        tick("integrate", t0)
        del frames
        if job.get("save_final"):
            np.save(job["save_final"], result.image)
        res["transforms"] = transforms
        res["rejected_mean"] = float(np.mean(result.rejected_fraction))
        res["gpu_fallbacks"] = gpu.stats().get("fallbacks", 0)
        res["ok"] = True
    except Exception as exc:  # report, never hang the parent
        res["error"] = f"{exc.__class__.__name__}: {exc}"
        res["oom"] = bool(gpu.is_oom(exc))
        if not res["oom"]:
            res["traceback"] = traceback.format_exc(limit=6)
    finally:
        res["times"] = {k: round(v, 3) for k, v in T.items()}
        res["total_s"] = round(time.perf_counter() - t_all, 3)
        if sampler is not None:
            sampler.stop.set()
            try:
                sampler.sample()
            except Exception:
                pass
            res["gpu_pool_peak_bytes"] = sampler.peak
            res["gpu_pool_peak_used_bytes"] = sampler.peak_used
            gpu.free_pool(cp)
        shutil.rmtree(work, ignore_errors=True)
    return res


def _worker(job, q, ready_q, start_evt):
    try:
        # import numpy / the engine / CuPy (and create the CUDA context) before the clock starts
        os.environ["STACK_BACKEND"] = job["backend"]
        import numpy  # noqa: F401
        _g = _import_engine()[3]
        _g.get_cupy()
        ready_q.put(os.getpid())
        start_evt.wait()
        q.put(run_stack(job))
    except BaseException as exc:  # noqa: BLE001
        q.put({"label": job["label"], "backend": job["backend"], "ok": False, "oom": False,
               "error": f"worker crashed: {exc.__class__.__name__}: {exc}"})


# =================================================================================================================
# GPU / system info
# =================================================================================================================
def nvidia_smi(query: str) -> list[list[str]] | None:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, f"--query-gpu={query}", "--format=csv,noheader,nounits"], capture_output=True,
                             text=True, timeout=10)
        if out.returncode != 0:
            return None
        return [[c.strip() for c in line.split(",")] for line in out.stdout.strip().splitlines() if line.strip()]
    except Exception:
        return None


class SmiSampler(threading.Thread):
    """Peak whole-GPU memory.used (MiB) from nvidia-smi while a run is going (includes CUDA contexts)."""

    def __init__(self, gpu_index=0):
        super().__init__(daemon=True)
        self.idx, self.peak, self.stop, self.ok = gpu_index, None, threading.Event(), shutil.which("nvidia-smi")

    def run(self):
        while self.ok and not self.stop.wait(0.5):
            rows = nvidia_smi("memory.used")
            if rows and len(rows) > self.idx:
                try:
                    v = float(rows[self.idx][0])
                    self.peak = v if self.peak is None else max(self.peak, v)
                except ValueError:
                    pass


def system_ram_bytes() -> int | None:
    try:
        if sys.platform == "win32":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("tpf", ctypes.c_ulonglong), ("apf", ctypes.c_ulonglong),
                            ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
            m = MS()
            m.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return int(m.total)
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except Exception:
        return None


def gpu_info_child() -> dict:
    """GPU facts, probed in a child process so the parent never holds a CUDA context (it would skew memory)."""
    ctx = mp.get_context("spawn")
    with ctx.Pool(1) as pool:
        return pool.apply(gpu_info)


def gpu_info() -> dict:
    os.environ.setdefault("STACK_BACKEND", "auto")
    align, debayer, fitsio, gpu, integrate, stars, src = _import_engine()
    info = {"engine": src}
    mods = gpu.get_cupy()
    info["cuda_available"] = mods is not None
    info["cuda_reason"] = gpu.reason()
    if mods is not None:
        cp = mods[0]
        info["cupy_version"] = getattr(cp, "__version__", "?")
        info["cupy_fake_shim"] = bool(getattr(cp, "FAKE", False))
        info["device"] = gpu.device_name(cp)
        try:
            free, total = cp.cuda.runtime.memGetInfo()
            info["device_total_bytes"], info["device_free_bytes_at_start"] = int(total), int(free)
        except Exception:
            pass
    rows = nvidia_smi("name,driver_version,memory.total,memory.used")
    if rows:
        info["nvidia_smi"] = [dict(zip(("name", "driver", "memory_total_mib", "memory_used_mib"), r)) for r in rows]
    return info


# =================================================================================================================
# runs
# =================================================================================================================
def run_level(backend, k, frames, tmp, args, save_final=None, log=print) -> dict:
    """k identical stacks at once, each in its own process; returns wall time, throughput and memory."""
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    ready_q = ctx.Queue()
    start = ctx.Event()
    base_used = None
    if backend == "cuda":  # idle GPU memory before the workers create their CUDA contexts
        rows = nvidia_smi("memory.used")
        base_used = float(rows[args.gpu_index][0]) if rows and len(rows) > args.gpu_index else None
    procs = []
    for j in range(k):
        job = {"backend": backend, "frames": [str(p) for p in frames], "work": str(tmp / f"work_{backend}_{k}_{j}"),
               "label": f"{backend} x{k} #{j + 1}", "save_final": save_final if j == 0 else None}
        p = ctx.Process(target=_worker, args=(job, q, ready_q, start), daemon=True)
        p.start()
        procs.append(p)
    ready, t_ready = 0, time.time()
    while ready < k and time.time() - t_ready < 300:
        try:
            ready_q.get(timeout=2)
            ready += 1
        except Exception:
            if all(not p.is_alive() for p in procs):
                break
    smi = SmiSampler(args.gpu_index) if backend == "cuda" else None
    if smi is not None:
        smi.start()
    t0 = time.perf_counter()
    start.set()
    results = []
    deadline = time.time() + args.timeout_min * 60
    try:
        _collect(q, procs, results, k, deadline)
    finally:
        wall = time.perf_counter() - t0
        for p in procs:
            p.join(timeout=10)
            if p.is_alive():
                p.terminate()
                p.join(timeout=5)
        if smi is not None:
            smi.stop.set()
            smi.join(timeout=2)
        for j in range(k):
            shutil.rmtree(tmp / f"work_{backend}_{k}_{j}", ignore_errors=True)
    ok = [r for r in results if r.get("ok")]
    level = {"backend": backend, "concurrency": k, "frames_per_stack": len(frames), "wall_s": round(wall, 2),
             "ok": len(ok) == k, "oom": any(r.get("oom") for r in results), "stacks": results}
    return _finish_level(level, ok, results, backend, smi, base_used, k, wall, log)


def _collect(q, procs, results, k, deadline):
    while len(results) < k:
        try:
            results.append(q.get(timeout=5))
        except Exception:
            if time.time() > deadline:
                results.append({"label": "timeout", "ok": False, "oom": False, "error": "timed out"})
                break
            dead = [p for p in procs if not p.is_alive() and p.exitcode not in (0, None)]
            if len(dead) + len(results) >= k and q.empty():
                for p in dead[: k - len(results)]:
                    results.append({"label": f"pid {p.pid}", "ok": False, "oom": False,
                                    "error": f"worker exited with code {p.exitcode}"})


def _finish_level(level, ok, results, backend, smi, base_used, k, wall, log):
    if ok:
        n_frames = sum(r["frames"] for r in ok)
        level["throughput_frames_per_min"] = round(n_frames / wall * 60, 2)
        level["throughput_stacks_per_hour"] = round(len(ok) / wall * 3600, 2)
        level["mean_stack_s"] = round(sum(r["total_s"] for r in ok) / len(ok), 2)
    if backend == "cuda":
        peaks = [r.get("gpu_pool_peak_bytes", 0) for r in results]
        level["gpu_pool_peak_per_stack_bytes"] = max(peaks) if peaks else 0
        level["gpu_pool_peak_sum_bytes"] = sum(peaks)
        if smi is not None and smi.peak is not None:
            level["nvidia_smi_peak_used_mib"] = smi.peak
            level["nvidia_smi_baseline_used_mib"] = base_used
            if base_used is not None:
                level["nvidia_smi_peak_added_mib"] = round(smi.peak - base_used, 1)
    errs = [r.get("error") for r in results if r.get("error")]
    if errs:
        level["errors"] = errs
    log(f"  {backend} x{k}: wall {wall:.1f} s, ok {len(ok)}/{k}" + (" (GPU out of memory)" if level["oom"] else "")
        + (f", errors: {errs[0]}" if errs and not level["oom"] else ""))
    return level


def parity(cpu_final: Path, gpu_final: Path, cpu_level: dict, gpu_level: dict, shape) -> dict:
    import numpy as np
    a = np.load(cpu_final, mmap_mode="r")
    b = np.load(gpu_final, mmap_mode="r")
    h, w = shape
    out = {"tolerance": TOL}
    fa, fb = np.isfinite(a), np.isfinite(b)
    out["nan_mask_agree"] = float((fa == fb).mean())
    both = fa & fb
    av, bv = np.asarray(a[both], np.float64), np.asarray(b[both], np.float64)
    rng = float(np.max(av) - np.min(av)) or 1.0
    d = np.abs(av - bv)
    rmse = float(np.sqrt(np.mean(d ** 2)))
    out["range"] = rng
    out["max_abs_diff"] = float(d.max())
    out["max_abs_rel"] = float(d.max() / rng)
    out["rmse"] = rmse
    out["psnr_db"] = float("inf") if rmse == 0 else float(20 * math.log10(rng / rmse))
    out["close_fraction"] = float((d <= TOL["close_rel"] * rng).mean())
    ta = cpu_level["stacks"][0].get("transforms") or []
    tb = gpu_level["stacks"][0].get("transforms") or []
    tdiff = [float(np.max(np.hypot(*(_corners(x, w, h) - _corners(y, w, h)).T))) for x, y in zip(ta, tb)]
    out["transform_max_px"] = max(tdiff) if tdiff else None
    out["pass"] = bool(out["nan_mask_agree"] >= TOL["nan_mask_agree_min"] and out["psnr_db"] >= TOL["psnr_min_db"]
                       and out["max_abs_rel"] <= TOL["max_abs_rel"]
                       and out["close_fraction"] >= TOL["close_fraction_min"]
                       and (out["transform_max_px"] is None or out["transform_max_px"] <= TOL["transform_max_px"])
                       and len(ta) == len(tb))
    return out


def _gb(b):
    return f"{b / 1024 ** 3:.2f} GB" if b is not None else "n/a"


def summary_text(R: dict) -> str:
    L = []
    g = R["gpu"]
    L.append("Star Party CUDA benchmark")
    L.append("=" * 60)
    L.append(f"Run at        {R['started']}  ({R['elapsed_min']:.1f} min total)")
    size = " (ASI2600MC full size)" if (R["width"], R["height"]) == ASI2600MC else " (reduced size, not ASI2600MC)"
    L.append(f"Frames        {R['frames']} x {R['width']}x{R['height']} 16-bit RGGB FITS per stack{size}")
    L.append(f"Machine       {R['system']['platform']}, {R['system']['cpus']} CPU threads, RAM {_gb(R['system']['ram_bytes'])}")
    if g.get("cuda_available"):
        L.append(f"GPU           {g.get('device')} ({_gb(g.get('device_total_bytes'))}), CuPy {g.get('cupy_version')}"
                 + ("  [FAKE numpy shim: no real GPU, timings mean nothing]" if g.get("cupy_fake_shim") else ""))
    else:
        L.append(f"GPU           not used: {g.get('cuda_reason')}")
    if g.get("nvidia_smi"):
        s = g["nvidia_smi"][0]
        L.append(f"nvidia-smi    {s.get('name')}, driver {s.get('driver')}, {s.get('memory_total_mib')} MiB")
    L.append("")
    L.append("Stack times (wall clock; all stacks in a level start together)")
    L.append(f"{'run':<12}{'frames':>7}{'wall s':>9}{'per stack s':>13}{'frames/min':>12}{'stacks/hour':>13}  notes")
    for lv in R["levels"]:
        note = "OK" if lv["ok"] else ("GPU OUT OF MEMORY" if lv["oom"] else "FAILED")
        if lv.get("skipped"):
            L.append(f"{lv['backend'] + ' x' + str(lv['concurrency']):<12}{'-':>7}{'-':>9}{'-':>13}{'-':>12}{'-':>13}  skipped: {lv['skipped']}")
            continue
        L.append(f"{lv['backend'] + ' x' + str(lv['concurrency']):<12}{lv.get('frames_per_stack', 0):>7}{lv['wall_s']:>9.1f}{lv.get('mean_stack_s', 0):>13.1f}"
                 f"{lv.get('throughput_frames_per_min', 0):>12.1f}{lv.get('throughput_stacks_per_hour', 0):>13.2f}  {note}")
    single = {lv["backend"]: lv for lv in R["levels"] if lv["concurrency"] == 1 and lv.get("ok")}
    if "cpu" in single and "cuda" in single:
        L.append("")
        L.append(f"GPU speed-up, one stack: {single['cpu']['wall_s'] / single['cuda']['wall_s']:.2f}x")
        tc = single["cpu"]["stacks"][0]["times"]
        tg = single["cuda"]["stacks"][0]["times"]
        L.append("  phase           CPU s     GPU s")
        for k in tc:
            L.append(f"  {k:<14}{tc[k]:>7.1f}{tg[k]:>10.1f}")
    L.append("")
    L.append("GPU memory")
    for lv in R["levels"]:
        if lv["backend"] != "cuda" or lv.get("skipped"):
            continue
        smi = (f", nvidia-smi peak {lv['nvidia_smi_peak_used_mib']:.0f} MiB (+{lv.get('nvidia_smi_peak_added_mib', 0):.0f} MiB over idle,"
               " includes ~0.3-0.5 GB CUDA context per process)") if lv.get("nvidia_smi_peak_used_mib") is not None else ""
        L.append(f"  x{lv['concurrency']}: CuPy pool peak per stack {_gb(lv.get('gpu_pool_peak_per_stack_bytes'))},"
                 f" all stacks {_gb(lv.get('gpu_pool_peak_sum_bytes'))}{smi}")
    L.append(f"  Max concurrent GPU stacks that finished: {R.get('max_gpu_concurrency_ok')}"
             + ("  (stopped at the first out-of-memory)" if R.get("gpu_oom_at") else ""))
    if R.get("estimate_3060"):
        e = R["estimate_3060"]
        L.append(f"  ESTIMATE for an RTX 3060 12 GB by memory alone: about {e['stacks_by_memory']} stacks at once"
                 f" ({_gb(e['per_stack_bytes'])} per stack incl. context); speed will cap it lower, see throughput.")
    L.append("")
    p = R.get("parity")
    if p:
        L.append(f"Parity GPU vs CPU: {'PASS' if p['pass'] else 'FAIL'}")
        L.append(f"  PSNR {p['psnr_db']:.1f} dB (need >= {TOL['psnr_min_db']}), max |diff| {p['max_abs_rel']:.2e} of range"
                 f" (need <= {TOL['max_abs_rel']}), close pixels {p['close_fraction'] * 100:.3f}%,"
                 f" alignment max {p['transform_max_px'] if p['transform_max_px'] is not None else 'n/a'} px"
                 f" (need <= {TOL['transform_max_px']})")
    else:
        L.append("Parity GPU vs CPU: not checked (needs both a CPU and a GPU single stack)")
    if R.get("notes"):
        L.append("")
        L.extend(f"Note: {n}" for n in R["notes"])
    L.append("")
    L.append("Temporary data deleted: " + ("yes" if R.get("temp_deleted") else "NO, see " + str(R.get("temp_dir"))))
    return "\n".join(L) + "\n"


def free_bytes(path: Path) -> int:
    return shutil.disk_usage(path).free


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--frames", type=int, default=30, help="frames per stack (default 30)")
    ap.add_argument("--width", type=int, default=ASI2600MC[0])
    ap.add_argument("--height", type=int, default=ASI2600MC[1])
    ap.add_argument("--concurrency", default="1,2,4,6", help="GPU concurrent stacks to try (default 1,2,4,6)")
    ap.add_argument("--cpu-concurrency", default="1,2", help="CPU concurrent stacks (default 1,2; '' to skip CPU)")
    ap.add_argument("--skip-cpu", action="store_true", help="GPU only (no CPU timing or parity check)")
    ap.add_argument("--out", default=str(HERE / "results"), help="folder for results.json and summary.txt")
    ap.add_argument("--temp-dir", default=None, help="where the temporary frames go (default: system temp)")
    ap.add_argument("--gpu-index", type=int, default=0)
    ap.add_argument("--timeout-min", type=float, default=90.0, help="give up on one level after this long")
    ap.add_argument("--fake-cupy", action="store_true", help="(testing without a GPU) use the numpy CuPy shim")
    ap.add_argument("--check", action="store_true", help="only check that CUDA works (used by setup), then exit")
    args = ap.parse_args(argv)

    if args.fake_cupy:
        shim = HERE.parent.parent / "tests" / "fake_cupy"
        if not shim.is_dir():
            print("--fake-cupy: tests/fake_cupy not found (only in the repo)", file=sys.stderr)
            return 2
        os.environ["STARPARTY_FAKE_CUPY_PATH"] = str(shim)
        sys.path.insert(0, str(shim))
    if args.gpu_index:
        os.environ["CUDA_VISIBLE_DEVICES"] = str(args.gpu_index)  # workers see it as device 0; nvidia-smi keeps index
    if args.check:
        info = gpu_info()
        if info["cuda_available"]:
            print(f"CUDA OK: {info.get('device')} ({_gb(info.get('device_total_bytes'))}), CuPy {info.get('cupy_version')}")
            return 0
        print(f"CUDA NOT usable, the benchmark will run on the CPU only: {info['cuda_reason']}")
        return 1
    gpu_levels = [int(x) for x in args.concurrency.split(",") if x.strip()]
    cpu_levels = [] if args.skip_cpu else [int(x) for x in args.cpu_concurrency.split(",") if x.strip()]

    out_dir = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="starparty-cuda-bench-", dir=args.temp_dir))

    def cleanup():
        for p in mp.active_children():  # Ctrl-C / error: stop workers first (Windows keeps open files locked)
            p.terminate()
        for _ in range(10):
            shutil.rmtree(tmp, ignore_errors=True)
            if not tmp.exists():
                return
            time.sleep(1.0)

    atexit.register(cleanup)
    signal.signal(signal.SIGTERM, lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    log_f = open(out_dir / "log.txt", "w", encoding="utf-8")

    def log(msg):
        print(msg, flush=True)
        log_f.write(msg + "\n")
        log_f.flush()

    t_start = time.time()
    R = {"started": datetime.now().isoformat(timespec="seconds"), "frames": args.frames, "width": args.width,
         "height": args.height, "levels": [], "notes": [], "temp_dir": str(tmp),
         "system": {"platform": f"{platform.system()} {platform.release()} / Python {platform.python_version()}",
                    "cpus": os.cpu_count(), "ram_bytes": system_ram_bytes()}}
    rc = 0
    try:
        R["gpu"] = gpu_info_child()
        log(f"Engine: {R['gpu']['engine']}")
        log("GPU: " + (f"{R['gpu'].get('device')}" if R["gpu"]["cuda_available"] else f"not available ({R['gpu']['cuda_reason']})"))
        frame_bytes = args.width * args.height * 2
        aligned_bytes = args.width * args.height * 3 * 4
        need = args.frames * frame_bytes * 1.1
        if free_bytes(tmp) < need + aligned_bytes * args.frames * 1.05 + 2 * aligned_bytes + 1024 ** 3:
            raise SystemExit(f"not enough free disk in {tmp}: one stack needs about "
                             f"{(need + aligned_bytes * args.frames * 1.05) / 1e9:.1f} GB plus 1 GB spare"
                             " (use --temp-dir on a bigger drive, or fewer --frames)")
        log(f"Making {args.frames} synthetic {args.width}x{args.height} ASIAIR frames in {tmp} ...")
        (tmp / "lights").mkdir()
        frames = make_frames(tmp / "lights", args.frames, args.width, args.height, log=log)
        if os.environ.get("STARPARTY_BENCH_TEST_FAIL") == "after_frames":  # test hook: cleanup on an error
            raise RuntimeError("test failure after the frames were written")

        def frames_for(k):
            """Frames per stack that fit on disk for k stacks at once (each keeps its aligned float32 frames)."""
            budget = free_bytes(tmp) - 2 * aligned_bytes - 1024 ** 3
            n = min(args.frames, int(budget // (k * aligned_bytes * 1.05)))
            return n if n >= min(3, args.frames) else 0

        finals = {}
        levels = {}
        def disk_note(backend, k, n):
            if n < args.frames:
                R["notes"].append(f"{backend} x{k}: only {n} frames per stack fit on the temp drive "
                                  f"(need ~{k * aligned_bytes * args.frames / 1e9:.0f} GB for {args.frames}); "
                                  "compare frames/min, or rerun with --temp-dir on a bigger drive")

        for k in cpu_levels:
            n = frames_for(k)
            if not n:
                R["levels"].append({"backend": "cpu", "concurrency": k, "ok": False, "oom": False,
                                    "skipped": "not enough free disk for the aligned frames"})
                continue
            disk_note("cpu", k, n)
            log(f"CPU: {k} stack(s) at once, {n} frames each ...")
            fin = tmp / "final_cpu.npy" if k == 1 else None
            lv = run_level("cpu", k, frames[:n], tmp, args, save_final=fin, log=log)
            R["levels"].append(lv)
            levels[("cpu", k)] = lv
            if fin and lv["ok"]:
                finals["cpu"] = fin
        R["max_gpu_concurrency_ok"] = 0
        if R["gpu"]["cuda_available"]:
            log("GPU: warm-up (compiles CUDA kernels once; cached for later runs) ...")
            (tmp / "warm").mkdir()
            warm = make_frames(tmp / "warm", 3, 512, 384, seed=3, log=lambda m: None)
            wl = run_level("cuda", 1, warm, tmp, args, log=log)
            R["warmup"] = {"wall_s": wl["wall_s"], "ok": wl["ok"], "errors": wl.get("errors")}
            shutil.rmtree(tmp / "warm", ignore_errors=True)
            for k in gpu_levels:
                n = frames_for(k)
                if k == 1 and "cpu" in finals:
                    n = levels[("cpu", 1)]["frames_per_stack"]  # same frames as the CPU stack, for the parity check
                if not n:
                    R["levels"].append({"backend": "cuda", "concurrency": k, "ok": False, "oom": False,
                                        "skipped": "not enough free disk for the aligned frames"})
                    R["notes"].append(f"GPU x{k} skipped: not enough free disk in the temp folder; try --temp-dir")
                    continue
                disk_note("GPU", k, n)
                log(f"GPU: {k} stack(s) at once, {n} frames each ...")
                fin = tmp / "final_gpu.npy" if k == 1 else None
                lv = run_level("cuda", k, frames[:n], tmp, args, save_final=fin, log=log)
                R["levels"].append(lv)
                levels[("cuda", k)] = lv
                if fin and lv["ok"]:
                    finals["cuda"] = fin
                if lv["ok"]:
                    R["max_gpu_concurrency_ok"] = k
                if lv["oom"]:
                    R["gpu_oom_at"] = k
                    log(f"GPU ran out of memory at {k} stacks; stopping here (max that finished: "
                        f"{R['max_gpu_concurrency_ok']}).")
                    break
                if not lv["ok"]:
                    R["notes"].append(f"GPU x{k} failed: {lv.get('errors')}")
                    break
        else:
            R["notes"].append("No usable CUDA GPU, so only CPU times were measured: " + R["gpu"]["cuda_reason"])
        if "cpu" in finals and "cuda" in finals:
            R["parity"] = parity(finals["cpu"], finals["cuda"], levels[("cpu", 1)], levels[("cuda", 1)],
                                 (args.height, args.width))
            log(f"Parity: {'PASS' if R['parity']['pass'] else 'FAIL'} (PSNR {R['parity']['psnr_db']:.1f} dB)")
        # memory estimate for a 12 GB RTX 3060 (labelled as an estimate)
        g1 = levels.get(("cuda", 1))
        if g1 and g1["ok"]:
            per = g1.get("gpu_pool_peak_per_stack_bytes", 0)
            ctx_b = 0.45 * 1024 ** 3
            if g1.get("nvidia_smi_peak_added_mib"):
                per_smi = g1["nvidia_smi_peak_added_mib"] * 1024 ** 2
                per_total = max(per_smi, per + ctx_b)
            else:
                per_total = per + ctx_b
            usable = 12 * 1024 ** 3 - 0.6 * 1024 ** 3  # driver / display reserve
            R["estimate_3060"] = {"per_stack_bytes": int(per_total), "stacks_by_memory": int(usable // max(per_total, 1)),
                                  "note": "ESTIMATE from this run's per-stack peak; not measured on a 3060"}
    except KeyboardInterrupt:
        R["notes"].append("Stopped with Ctrl-C")
        rc = 130
    except SystemExit as exc:
        R["notes"].append(str(exc))
        log(str(exc))
        rc = 2
    except Exception as exc:
        R["notes"].append(f"benchmark error: {exc.__class__.__name__}: {exc}")
        log(traceback.format_exc())
        rc = 1
    finally:
        cleanup()
        R["temp_deleted"] = not tmp.exists()
        R["elapsed_min"] = (time.time() - t_start) / 60
        R.setdefault("gpu", {})
        (out_dir / "results.json").write_text(json.dumps(R, indent=2, default=str), encoding="utf-8")
        text = summary_text(R)
        (out_dir / "summary.txt").write_text(text, encoding="utf-8")
        log("")
        log(text)
        log(f"Saved: {out_dir / 'summary.txt'} and results.json")
        log_f.close()
    if rc == 0 and R.get("parity") and not R["parity"]["pass"]:
        rc = 3
    return rc


if __name__ == "__main__":
    mp.freeze_support()
    sys.exit(main())
