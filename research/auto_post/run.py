"""Run an offline, non-mutating post-processing pass on a linear snapshot."""
import argparse
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image

from app.engine.stretch import StretchParams, apply_stretch
from research.background_extraction.model import auto_crop, extract
from research.deconvolution.model import deconvolve, stars
from research.synthetic_calibration.harness import write_report
from research.synthetic_calibration.io import comparison, luminance, read, report_directory, write
from research.synthetic_calibration.models import calibrate, synth_flat


def process(snapshot, *, coverage=None, raw=False, dark=None, flat=None, dark_flat=None,
            device="cpu"):
    timings = {}

    def measure(name, operation):
        start = perf_counter()
        result = operation()
        timings[name] = round(perf_counter()-start, 6)
        return result

    original = np.asarray(snapshot, dtype=float).copy()
    supplied = tuple(frame is not None for frame in (dark, flat, dark_flat))
    if any(supplied) and not raw:
        raise ValueError("Calibration inputs need an unregistered --raw detector snapshot")
    if raw and supplied[1] != supplied[2]:
        raise ValueError("Supply a flat with its matching measured or synthesized dark flat")
    for frame in (dark, flat, dark_flat):
        if frame is not None and frame.shape != original.shape:
            raise ValueError("Calibration masters must match the detector snapshot geometry")
    calibration = "skipped for registered or calibrated snapshot"
    if raw:
        calibration = {"dark": "supplied" if supplied[0] else "zero assumption",
                       "flat": "supplied pair" if supplied[1] else "cosine-fourth prior"}

    def calibrated():
        if not raw:
            return original.copy()
        response = flat if supplied[1] else synth_flat(shape=original.shape)
        result = calibrate(original, dark if supplied[0] else 0,
                           response, dark_flat if supplied[2] else 0)
        invalid = ~np.isfinite(luminance(original)) | (luminance(original) == 0)
        result[invalid] = np.nan
        return result

    linear = measure("calibration", calibrated)
    box = measure("auto_crop", lambda: auto_crop(linear, coverage))
    x0, y0, x1, y1 = box
    size = min(y1-y0, x1-x0)
    grid = min(12, max(3, size//20))
    sky, _, _ = measure("background_cpu", lambda: extract(linear, box=box, grid=grid))
    def restore_snapshot():
        counts = len(stars(luminance(sky)))
        return deconvolve(sky, correct_only=counts < 8, sharpen_stars=0.2,
                          sharpen_nonstellar=0.08, device=device)
    processed = measure(f"deconvolution_{device}", restore_snapshot)
    preview, _ = measure("existing_stretch_cpu", lambda: apply_stretch(
        processed, StretchParams(background_neutralization=False, color_calibration="none")))
    return processed, preview, {
        "crop": box, "calibration": calibration, "seconds": timings,
        "scope": {"deconvolution": device, "other_steps": "cpu"},
    }


def cuda_available():
    try:
        import cupy
        return cupy.cuda.runtime.getDeviceCount() > 0
    except (ImportError, RuntimeError):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--raw", action="store_true")
    for name in ("dark", "flat", "dark-flat", "coverage"):
        parser.add_argument(f"--{name}", type=Path)
    parser.add_argument("--device", choices=["cpu", "cuda", "both"], default="cpu")
    args = parser.parse_args()
    if args.device == "cuda" and not cuda_available():
        parser.error("CUDA requires CuPy and a working CUDA device")
    image, _ = read(args.snapshot)
    options = {key: read(path)[0] for key in ("dark", "flat", "dark_flat", "coverage")
               if (path := getattr(args, key)) is not None}
    devices = ["cpu", "cuda"] if args.device == "both" and cuda_available() else [
        "cpu" if args.device == "both" else args.device]
    report = {"runs": {}, "cuda_available": cuda_available()}
    report_directory(args.output)
    for device in devices:
        processed, preview, result = process(image, raw=args.raw, device=device, **options)
        output = args.output/device
        output.mkdir(exist_ok=True)
        write(output/"processed-linear.fits", processed)
        Image.fromarray(np.uint8(np.clip(preview, 0, 1)*255)).save(output/"preview.png")
        comparison(output/"before-after.png", [("Before", image), ("Auto Post", processed)])
        report["runs"][device] = result
    write_report(args.output/"timing.json", report)


if __name__ == "__main__":
    main()
