"""Build a common celestial grid for a set of party images."""

from __future__ import annotations

import math
import subprocess
import tempfile
from collections.abc import Iterable
from pathlib import Path

import numpy as np
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy.wcs import WCS, WcsError
from astropy.wcs.utils import proj_plane_pixel_scales


class PartyWCSError(ValueError):
    """A member could not be located on the party grid."""


def _celestial_wcs(header: fits.Header) -> WCS | None:
    if not all(key in header for key in ("CRPIX1", "CRPIX2", "CRVAL1", "CRVAL2")):
        return None
    if "CDELT1" not in header and not any(
        key in header for key in ("CD1_1", "CD1_2")
    ):
        return None
    try:
        wcs = WCS(header).celestial
        scales = proj_plane_pixel_scales(wcs)
        if wcs.pixel_n_dim == 2 and np.all(np.isfinite(scales) & (scales > 0)):
            return wcs
    except (WcsError, ValueError):
        pass
    return None


def solve_field(
    path: str | Path, *, timeout: float = 60, config: str | Path | None = None
) -> WCS | None:
    """Run local astrometry.net and return its celestial WCS, or None on failure."""
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("solve-field timeout must be finite and positive")

    with tempfile.TemporaryDirectory(prefix="party-solve-") as directory:
        solution = Path(directory) / "solution.wcs"
        command = [
            "solve-field", "--no-plots", "--dir", directory, "--out", "solution",
            "--new-fits", "none", "--wcs", str(solution),
            "--cpulimit", str(math.ceil(timeout)),
        ]
        if config is not None:
            command.extend(["--config", str(Path(config).resolve())])
        command.append(str(Path(path).resolve()))
        try:
            subprocess.run(
                command, cwd=directory, timeout=timeout, check=True,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            return _celestial_wcs(fits.getheader(solution))
        except (OSError, subprocess.SubprocessError, ValueError, fits.verify.VerifyError):
            return None


def _footprint(wcs: WCS, width: int, height: int) -> SkyCoord:
    # Sample outer pixel edges, including curved edges from SIP and other distortions.
    x = np.arange(width + 1, dtype=float) - 0.5
    y = np.arange(height + 1, dtype=float) - 0.5
    return wcs.pixel_to_world(
        np.concatenate((x[:-1], np.full(height, x[-1]), x[:0:-1], np.full(height, x[0]))),
        np.concatenate((np.full(width, y[0]), y[:-1], np.full(width, y[-1]), y[:0:-1])),
    ).icrs


def build_party_wcs(
    members: Iterable[fits.Header | str | Path],
    *,
    timeout: float = 60,
    config: str | Path | None = None,
    coarsest: bool = False,
) -> tuple[WCS, tuple[int, int]]:
    """Return a north-up ICRS TAN WCS and its (height, width) array shape.

    Members are primary FITS images or their headers. Headers must include
    image dimensions and a celestial WCS. FITS paths without a usable WCS are
    passed to solve-field. A member failure raises PartyWCSError. Set
    coarsest for a wide grid at the largest native pixel scale.
    """
    fields = []
    for index, member in enumerate(members, start=1):
        try:
            header = member if isinstance(member, fits.Header) else fits.getheader(member, 0)
        except (OSError, ValueError, fits.verify.VerifyError) as exc:
            raise PartyWCSError(f"Cannot read FITS header for member {index}") from exc
        width, height = header.get("NAXIS1", 0), header.get("NAXIS2", 0)
        if not all(isinstance(size, int) and size > 0 for size in (width, height)):
            raise PartyWCSError(f"Missing or invalid FITS dimensions for member {index}")

        wcs = _celestial_wcs(header)
        if wcs is None and not isinstance(member, fits.Header):
            wcs = solve_field(member, timeout=timeout, config=config)
        if wcs is None:
            raise PartyWCSError(f"No usable celestial WCS for member {index}")

        fields.append((wcs, (height, width)))

    grid, outlines, margins = _project_footprints(fields, coarse=coarsest)
    return grid, _fit_union(grid, outlines, margins)


def _project_footprints(
    fields: Iterable[tuple[WCS, tuple[int, int]]], *, coarse: bool = False,
) -> tuple[WCS, list[np.ndarray], np.ndarray]:
    """Project ordered member outlines into a north-up grid with pixel origin at CRVAL."""
    footprints = []
    centers = []
    scales = []
    margins = []
    for index, (wcs, (height, width)) in enumerate(fields, start=1):
        try:
            footprint = _footprint(wcs, width, height)
            center = wcs.pixel_to_world((width - 1) / 2, (height - 1) / 2).icrs
        except (WcsError, ValueError) as exc:
            raise PartyWCSError(f"Invalid celestial footprint for member {index}") from exc
        if not np.isfinite(footprint.cartesian.xyz.value).all() or not np.isfinite(
            center.cartesian.xyz.value
        ).all():
            raise PartyWCSError(f"Invalid celestial footprint for member {index}")
        curved_edges = wcs.has_distortion or not all(
            axis.endswith("-TAN") for axis in wcs.wcs.ctype
        )
        footprints.append(footprint)
        centers.append(center.cartesian.xyz.value)
        scales.append(float(min(proj_plane_pixel_scales(wcs))))
        # Allow for extrema between samples along curved edges in the union.
        margins.append(0.5 if curved_edges else 0)

    if not footprints:
        raise PartyWCSError("At least one party member is required")

    # Cartesian averaging keeps the reference point continuous across RA=0.
    direction = np.mean(centers, axis=0)
    if np.linalg.norm(direction) < 1e-12:
        raise PartyWCSError("Member footprints do not fit a single TAN projection")
    reference = SkyCoord(*direction, representation_type="cartesian", frame="icrs").spherical
    scale = max(scales) if coarse else min(scales)
    grid = WCS(naxis=2)
    grid.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    grid.wcs.radesys = "ICRS"
    grid.wcs.crval = [reference.lon.deg, reference.lat.deg]
    grid.wcs.crpix = [1, 1]
    grid.wcs.cdelt = [-scale, scale]

    outlines = []
    for footprint in footprints:
        pixels = np.asarray(grid.world_to_pixel(footprint)).T
        if not np.isfinite(pixels).all():
            raise PartyWCSError("Member footprints do not fit a single TAN projection")
        outlines.append(pixels)
    return grid, outlines, np.asarray(margins)


def _fit_union(grid: WCS, outlines: list[np.ndarray], margins: np.ndarray) -> tuple[int, int]:
    lower = np.min(np.asarray([outline.min(axis=0) for outline in outlines]) - margins[:, None], axis=0)
    upper = np.max(np.asarray([outline.max(axis=0) for outline in outlines]) + margins[:, None], axis=0)
    return _fit_bounds(grid, lower, upper)


def _fit_bounds(grid: WCS, lower: np.ndarray, upper: np.ndarray) -> tuple[int, int]:
    width, height = (max(1, math.ceil(span)) for span in upper - lower)
    grid.wcs.crpix = 0.5 - lower
    grid.array_shape = (height, width)
    return grid.array_shape
