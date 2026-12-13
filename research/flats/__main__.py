"""Compare a normalized synthetic flat to a real master flat.

    python -m research.flats reference.npy synthetic.npy --pattern RGGB --star-mask stars.npy

Both files are 2-D float images already normalized to about 1. The report is
JSON on stdout. This command does not build a synthetic flat.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from astropy.io import fits

from .compare import compare_flats


def _read(path: str) -> np.ndarray:
    file = Path(path)
    if file.suffix.lower() == ".npy":
        return np.asarray(np.load(file), np.float32)
    with fits.open(file, memmap=False) as hdul:
        return np.asarray(hdul[0].data, np.float32)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare a synthetic flat to a real normalized master flat.")
    parser.add_argument("reference", help="Real dark-flat-calibrated master flat (.npy or FITS)")
    parser.add_argument("synthetic", help="Normalized synthetic flat (.npy or FITS)")
    parser.add_argument("--pattern", default=None, help="Bayer pattern, for example RGGB")
    parser.add_argument("--mono", action="store_true", help="Treat the frames as one plane")
    parser.add_argument("--star-mask", default=None, help="Boolean .npy mask of star pixels on the synthetic flat")
    parser.add_argument("--output", default=None, help="Also write the JSON report to this path")
    args = parser.parse_args(argv)
    mask = None if args.star_mask is None else np.load(args.star_mask).astype(bool)
    report = compare_flats(
        _read(args.synthetic), _read(args.reference),
        bayer=not args.mono, pattern=args.pattern, star_mask=mask,
    )
    text = json.dumps(report.to_dict(), indent=2)
    print(text)
    if args.output:
        Path(args.output).write_text(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
