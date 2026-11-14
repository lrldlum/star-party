"""Plate-solve with astrometry.net, using header scale and position as hints."""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS
from astropy.wcs.utils import proj_plane_pixel_scales


@dataclass
class Solution:
    wcs: WCS
    ra: float
    dec: float
    pixscale: float
    rotation: float
    wcs_text: str
    solver: str


def _geometry(wcs: WCS, shape: tuple[int, int]) -> tuple[float, float, float, float]:
    height, width = shape
    ra, dec = wcs.pixel_to_world_values((width - 1) / 2.0, (height - 1) / 2.0)
    scale = float(np.mean(proj_plane_pixel_scales(wcs)) * 3600.0)
    matrix = np.array(wcs.pixel_scale_matrix, dtype=float)
    # +Y points this many degrees east of north in the TAN plane.
    rotation = float(np.degrees(np.arctan2(matrix[0, 1], matrix[1, 1])))
    return float(ra), float(dec), scale, rotation


def wcs_from_text(text: str) -> WCS:
    if "\n" in text[:400]:
        header = fits.Header.fromstring(text, sep="\n")
    else:
        header = fits.Header.fromstring(text)
    return WCS(header)


def header_solution(header: fits.Header, shape: tuple[int, int]) -> Solution | None:
    """Use a WCS already written into the file, if it is complete."""
    if "CRVAL1" not in header or "CRVAL2" not in header:
        return None
    if "CD1_1" not in header and "CDELT1" not in header:
        return None
    try:
        wcs = WCS(header)
        if not wcs.has_celestial:
            return None
        ra, dec, scale, rotation = _geometry(wcs, shape)
    except Exception:
        return None
    if not np.isfinite([ra, dec, scale, rotation]).all() or scale <= 0:
        return None
    return Solution(
        wcs=wcs,
        ra=ra,
        dec=dec,
        pixscale=scale,
        rotation=rotation,
        wcs_text=wcs.to_header().tostring(sep="\n"),
        solver="header",
    )


def _luminance_fits(path: Path, luminance: np.ndarray) -> None:
    peak = float(np.percentile(luminance, 99.8))
    scaled = np.clip(luminance / max(peak, 1.0) * 50000.0, 0, 65535).astype(np.uint16)
    fits.writeto(path, scaled, overwrite=True)


def solve_luminance(
    luminance: np.ndarray,
    *,
    config: Path,
    ra_hint: float | None,
    dec_hint: float | None,
    scale_hint: float | None,
    work_dir: Path | None = None,
) -> Solution | None:
    """Run solve-field. Returns None when the field does not solve."""
    height, width = luminance.shape
    own_dir = work_dir is None
    directory = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="solve-"))
    directory.mkdir(parents=True, exist_ok=True)
    fits_path = directory / "solve.fits"
    wcs_path = directory / "solve.wcs"
    solved_path = directory / "solve.solved"
    _luminance_fits(fits_path, luminance)
    command = [
        "solve-field",
        "--no-plots",
        "--overwrite",
        "--no-remove-lines",
        "--scale-units",
        "arcsecperpix",
        "--config",
        str(config),
        "--dir",
        str(directory),
        "--new-fits",
        "none",
        "--corr",
        "none",
        "--rdls",
        "none",
        "--match",
        "none",
        "--index",
        "none",
        "--wcs",
        str(wcs_path),
        "--solved",
        str(solved_path),
        "--cpulimit",
        "35",
    ]
    if max(height, width) > 1800:
        command.extend(["--downsample", "2"])
    if scale_hint and scale_hint > 0:
        command.extend(
            ["--scale-low", f"{scale_hint * 0.65:.4f}", "--scale-high", f"{scale_hint * 1.45:.4f}"]
        )
    else:
        command.extend(["--scale-low", "0.4", "--scale-high", "30"])
    if ra_hint is not None and dec_hint is not None:
        command.extend(["--ra", f"{ra_hint:.6f}", "--dec", f"{dec_hint:.6f}", "--radius", "2.0"])
    command.append(str(fits_path))
    subprocess.run(command, capture_output=True, text=True)
    if not solved_path.exists() or not wcs_path.exists():
        return None
    text = wcs_path.read_text(encoding="latin1", errors="replace")
    wcs = wcs_from_text(text)
    ra, dec, scale, rotation = _geometry(wcs, (height, width))
    if own_dir:
        for child in directory.iterdir():
            if child.name not in {"solve.wcs"}:
                try:
                    child.unlink()
                except OSError:
                    pass
    return Solution(
        wcs=wcs,
        ra=ra,
        dec=dec,
        pixscale=scale,
        rotation=rotation,
        wcs_text=text,
        solver="astrometry.net",
    )
