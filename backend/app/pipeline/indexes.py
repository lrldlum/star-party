"""Build the tiny astrometry.net index that matches the synthetic demo field."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from astropy.table import Table

from .catalog import demo_stars

# -P 2 ~ 12 arcmin quads, -P 4 ~ 24 arcmin, -P 6 ~ 1 degree.
SCALES = (2, 4, 6)


def ensure_indexes(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / "demo-catalog.fits"
    stars = demo_stars()
    if not marker.exists() or not any(directory.glob("index-*.fits")):
        table = Table()
        table["RA"] = np.array([s[0] for s in stars], dtype=np.float64)
        table["Dec"] = np.array([s[1] for s in stars], dtype=np.float64)
        table["MAG"] = np.array([s[2] for s in stars], dtype=np.float32)
        table.write(marker, overwrite=True)
        built = 0
        for scale in SCALES:
            destination = directory / f"index-10{scale:02d}.fits"
            command = [
                "build-astrometry-index",
                "-i",
                str(marker),
                "-o",
                str(destination),
                "-P",
                str(scale),
                "-S",
                "MAG",
                "-E",
                "-M",
                "-I",
                str(1000 + scale),
            ]
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode == 0 and destination.exists():
                built += 1
        if built == 0:
            raise RuntimeError("build-astrometry-index failed for every scale")
    config = directory / "astrometry.cfg"
    config.write_text(
        "\n".join(
            [
                "cpulimit 40",
                "inparallel",
                f"add_path {directory}",
                "autoindex",
                "",
            ]
        )
    )
    return config
