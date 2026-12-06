#!/usr/bin/env python3
"""Stack a folder of lights and run the Live View post-process chain.

The stack is built in a temporary directory (the system temp dir, never next to
the lights) and that directory is deleted before the script returns, including
on failure. Lights are registered one file at a time. Synthetic calibration
reads each FITS in row strips, so a folder of 90 x 50 MB ASI2600MC frames is
never loaded as one cube.

Writes, in ``--out``:

* ``final_16bit.png`` and ``final.jpg`` — synthetic calibration (when
  ``--calibrate``) plus the full post-process chain
* ``control_16bit.png`` and ``control.jpg`` — the same lights, no calibration
  and no post-processing, only the current Live stretch
* ``report.json`` — frame count, dither status, autocal products, each post
  step's metrics, and timings

``--calibrate`` uses ``StackSession.build_autocal``: a synthetic pedestal, a
hot/cold map, and a CFA super-flat, all from the lights, after dither detection.
Amp glow is not removed. That needs real darks.

Windows, from the repo root, with the host's embedded Python 3.12. Set
``STACK_BACKEND=cuda`` when the RTX 2060 should do the per-pixel work::

    set STACK_BACKEND=cuda
    C:\\StarParty\\StarPartyHost-60bb9dd3cb5b\\python\\python.exe tools\\render_final.py D:\\IC342 --out D:\\IC342-out --calibrate --lights-glob Light_*.fit

No package beyond NumPy, SciPy, Astropy, and the engine already in that Python.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

try:
    import fcntl  # noqa: F401
except ModuleNotFoundError:
    from host._fcntl_shim import install_fcntl
    install_fcntl()

LIGHT_SUFFIXES = {".fit", ".fits", ".fts"}
SKIP_PREFIXES = ("dark", "flat", "bias", "master")


def light_paths(folder: Path, pattern: str | None = None) -> list[Path]:
    """Paths only. Pixel data stays on disk until one light is registered."""
    folder = Path(folder)
    if pattern:
        found = [path for path in folder.glob(pattern) if path.is_file()]
    else:
        found = [path for path in folder.iterdir() if path.is_file() and path.suffix.lower() in LIGHT_SUFFIXES]
    lights = []
    for path in sorted(found):
        if path.suffix.lower() not in LIGHT_SUFFIXES:
            continue
        if path.name.lower().startswith(SKIP_PREFIXES):
            continue
        lights.append(path)
    return lights


def _acceptance_settings() -> dict:
    from app.engine.postprocess.settings import defaults
    settings = defaults()
    settings["view"] = "processed"
    for step in settings["steps"].values():
        step["enabled"] = True
    settings["steps"]["stretch"]["saturation"] = 1.15
    settings["steps"]["deconv"]["strength"] = 0.6
    settings["steps"]["deconv"]["iterations"] = 6
    settings["steps"]["star_reduction"]["strength"] = 0.45
    settings["steps"]["noise"]["strength"] = 0.25
    return settings


def _products(synthetic: dict, dithering: bool) -> list[str]:
    used = []
    if synthetic.get("bias"):
        used.append("bias")
    if dithering:
        used.append("hot")
    if synthetic.get("flat"):
        used.append("flat")
    return used


def _stack(paths: list[Path], work: Path, *, calibrate: bool) -> tuple[object, dict]:
    """One session. The master is copied into memory and the session directory is removed."""
    import numpy as np

    from app.engine.session import StackSession

    root = work / ("calibrated" if calibrate else "control")
    session = StackSession.create(root, name="render-final")
    session.join("host", "Host", host=True)
    session.set_autocal("host", "default", True if calibrate else False)
    accepted = 0
    rejected = []
    ingest_started = time.perf_counter()
    for path in paths:
        rec = session.add_sub("host", path, rig="default", filename=path.name, integrate_now=False)
        if rec.get("status") == "accepted":
            accepted += 1
        elif not rec.get("duplicate"):
            rejected.append({"file": path.name, "reason": rec.get("reason")})
    ingest_s = round(time.perf_counter() - ingest_started, 3)
    if accepted < 1:
        raise SystemExit("no light was accepted: " + json.dumps(rejected[:8]))
    autocal_s = 0.0
    recal_s = 0.0
    integrate_s = 0.0
    dither = {"status": "unknown", "frames": accepted}
    synthetic = {}
    products: list[str] = []
    pedestal_adu = None
    if calibrate:
        started = time.perf_counter()
        built = session.build_autocal("host", "default")
        autocal_s = round(time.perf_counter() - started, 3)
        dither = built.get("dither") or dither
        synthetic = built.get("synthetic") or {}
        products = _products(synthetic, dither.get("status") == "dithering")
        started = time.perf_counter()
        applied = session.recalibrate("host", "default", integrate_now=True)
        recal_s = round(time.perf_counter() - started, 3)
        if applied.get("synthetic_with"):
            products = list(applied["synthetic_with"])
        slot = ((session.m.get("autocal") or {}).get("host") or {}).get("default") or {}
        pedestal_adu = slot.get("pedestal_adu")
    else:
        started = time.perf_counter()
        session.integrate()
        integrate_s = round(time.perf_counter() - started, 3)
    image = np.array(session.linear_master(), dtype=np.float32, copy=True)
    stats = {
        "accepted": accepted,
        "rejected": rejected,
        "dither": dither,
        "synthetic": synthetic,
        "products": products,
        "pedestal_adu": pedestal_adu,
        "timings": {
            "ingest_s": ingest_s,
            "autocal_s": autocal_s,
            "recalibrate_s": recal_s,
            "integrate_s": integrate_s,
        },
    }
    del session
    shutil.rmtree(root, ignore_errors=True)
    return image, stats


def _step_rows(report: dict) -> list[dict]:
    rows = []
    for step in report.get("steps") or []:
        rows.append({
            "name": step.get("name"),
            "seconds": step.get("seconds"),
            "metrics": step.get("detail") or {},
            "error": step.get("error"),
        })
    return rows


def render(folder: Path, out: Path, *, calibrate: bool = False, settings: dict | None = None,
           lights_glob: str | None = None) -> dict:
    from app.engine.outputs import write_jpeg, write_png16
    from app.engine.postprocess.runner import run_chain
    from app.engine.stretch import live_autostretch

    folder = Path(folder)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    paths = light_paths(folder, lights_glob)
    if not paths:
        raise SystemExit(f"no lights in {folder}" + (f" matching {lights_glob}" if lights_glob else ""))
    cfg = settings if settings is not None else _acceptance_settings()
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="render-final-") as tmp:
        work = Path(tmp)
        if calibrate:
            final_linear, cal_stats = _stack(paths, work, calibrate=True)
        else:
            final_linear, cal_stats = _stack(paths, work, calibrate=False)
            cal_stats["products"] = []
            cal_stats["dither"] = {"status": "not_requested"}
        post_started = time.perf_counter()
        processed, chain = run_chain(
            final_linear, cfg,
            context={"root": str(work), "cache_dir": str(work / "gaia"), "solve": bool(calibrate), "network": False},
        )
        post_s = round(time.perf_counter() - post_started, 3)
        del final_linear
        control_started = time.perf_counter()
        control_linear, _control = _stack(paths, work, calibrate=False)
        control_s = round(time.perf_counter() - control_started, 3)
        control, _live = live_autostretch(control_linear, flatten=False)
        del control_linear
        write_started = time.perf_counter()
        write_png16(out / "final_16bit.png", processed)
        write_jpeg(out / "final.jpg", processed, quality=92)
        write_png16(out / "control_16bit.png", control)
        write_jpeg(out / "control.jpg", control, quality=92)
        write_s = round(time.perf_counter() - write_started, 3)
    summary = {
        "frames": len(paths),
        "accepted": cal_stats["accepted"],
        "rejected": cal_stats["rejected"],
        "dither": cal_stats["dither"],
        "autocal": {
            "requested": bool(calibrate),
            "products": cal_stats["products"],
            "pedestal_adu": cal_stats.get("pedestal_adu"),
            "hot_pixels": (cal_stats["synthetic"] or {}).get("hot_pixels"),
            "flat_mode": (cal_stats["synthetic"] or {}).get("flat_mode"),
            "warning": (cal_stats["synthetic"] or {}).get("warning"),
            "bias": bool((cal_stats["synthetic"] or {}).get("bias")),
            "flat": bool((cal_stats["synthetic"] or {}).get("flat")),
        },
        "postprocess": {
            "seconds": chain.get("seconds"),
            "backend": chain.get("backend"),
            "steps": _step_rows(chain),
        },
        "timings": {
            **cal_stats["timings"],
            "postprocess_s": post_s,
            "control_s": control_s,
            "write_s": write_s,
            "total_s": round(time.perf_counter() - started, 3),
        },
        "outputs": {
            "final_png": str(out / "final_16bit.png"),
            "final_jpeg": str(out / "final.jpg"),
            "control_png": str(out / "control_16bit.png"),
            "control_jpeg": str(out / "control.jpg"),
            "report": str(out / "report.json"),
        },
    }
    (out / "report.json").write_text(json.dumps(summary, indent=2, default=str) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stack lights and render the post-process chain.")
    parser.add_argument("folder", type=Path, help="Folder of light FITS files")
    parser.add_argument("--out", type=Path, required=True, help="Where to write the PNG, JPEG, control, and report.json")
    parser.add_argument("--calibrate", action="store_true",
                        help="Synthetic bias, hot map, and CFA super-flat from these lights")
    parser.add_argument("--lights-glob", default=None,
                        help="Glob under the folder, for example Light_*.fit. Default: every light FITS file.")
    parser.add_argument("--settings", type=Path, help="JSON post-process settings. Default turns every step on.")
    args = parser.parse_args(argv)
    settings = None
    if args.settings is not None:
        from app.engine.postprocess.settings import normalize
        settings = normalize(json.loads(args.settings.read_text(encoding="utf-8")))
    summary = render(args.folder, args.out, calibrate=args.calibrate, settings=settings, lights_glob=args.lights_glob)
    print(json.dumps({
        "frames": summary["frames"],
        "accepted": summary["accepted"],
        "dither": summary["dither"],
        "autocal": summary["autocal"],
        "timings": summary["timings"],
        "outputs": summary["outputs"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
