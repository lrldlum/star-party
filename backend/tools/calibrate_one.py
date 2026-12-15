"""Compare a single FITS light before and after standard manual calibration."""
import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from astropy.io import fits
from fastapi import UploadFile
from PIL import Image

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.engine.calibration import CalibrationSet
from app.manual_calibration import apply_selections, metadata, save_selection

FORMULA = "(light - dark, or bias if no dark) / normalized(flat - dark flat, or bias if no dark flat)"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--light", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    kinds = ("dark", "bias", "flat", "darkflat")
    for kind in kinds:
        parser.add_argument("--" + kind, type=Path)
    args = parser.parse_args(argv)
    data, header = fits.getdata(args.light, header=True)
    light = np.asarray(data, dtype=np.float32)
    if light.ndim != 2:
        parser.error("Expected a mono or Bayer FITS light")
    meta = metadata(header)
    cal = CalibrationSet(manual=True)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for kind in kinds:
            path = getattr(args, kind)
            if path:
                with path.open("rb") as stream:
                    save_selection(root, kind, meta.get("filter") or "", "local", True,
                                   [UploadFile(stream, filename=path.name)])
        _, applied, warnings = apply_selections(cal, root, meta)
    print(FORMULA, "(no flat means divide by 1)")
    print("Applied", ", ".join(sorted(applied)) or "none")
    for warning in warnings:
        print(warning, file=sys.stderr)
    calibrated = cal.apply(light)
    pair = np.hstack((light, calibrated))
    low, high = np.nanpercentile(pair, [0.1, 99.99])
    scaled = np.clip((pair - low) / max(high - low, 1e-6), 0, 1)
    pixels = 255 * np.arcsinh(5 * scaled) / np.arcsinh(5)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    preview = Image.fromarray(pixels.astype(np.uint8))
    preview.thumbnail((3000, 1800), Image.Resampling.LANCZOS)
    preview.save(args.out_dir / "before_after.png")
    return calibrated


if __name__ == "__main__":
    main()
