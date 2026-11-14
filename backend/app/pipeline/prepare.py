"""Turn one FITS light into a scored, plate-solved frame."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS

from .debayer import debayer
from .hints import describe_header, is_light_frame
from .indexes import ensure_indexes
from .platesolve import header_solution, solve_luminance
from .quality import score_luminance, weight_for


@dataclass
class Prepared:
    status: str
    reason: str | None
    flags: list[str] = field(default_factory=list)
    rgb: np.ndarray | None = None
    wcs: WCS | None = None
    ra: float | None = None
    dec: float | None = None
    pixscale: float | None = None
    rotation: float | None = None
    solved_by: str | None = None
    wcs_text: str | None = None
    weight: float = 0.0
    star_count: int = 0
    fwhm_px: float = 0.0
    fwhm_arcsec: float = 0.0
    eccentricity: float = 0.0
    background: float = 0.0
    rms: float = 0.0
    snr: float = 0.0
    exptime: float = 0.0
    is_mono: bool = False
    info: dict = field(default_factory=dict)
    downweight_note: str | None = None

    @property
    def shape(self) -> tuple[int, int]:
        if self.rgb is None:
            return (0, 0)
        return self.rgb.shape[:2]


def _load_image(path: Path) -> tuple[np.ndarray, fits.Header]:
    with fits.open(path) as hdul:
        for hdu in hdul:
            if hdu.data is not None and getattr(hdu.data, "ndim", 0) >= 2:
                data = np.array(hdu.data, dtype=np.float32)
                return data, hdu.header
    raise ValueError("FITS file has no image")


def prepare_fits(path: Path, index_dir: Path) -> Prepared:
    data, header = _load_image(path)
    info = describe_header(header)
    prepared = Prepared(status="failed", reason=None, exptime=float(info["exptime"]), info=info, is_mono=not bool(info["bayerpat"]))
    light, why = is_light_frame(header)
    if not light:
        prepared.status = "rejected"
        prepared.reason = why
        prepared.flags = ["calibration"]
        return prepared
    if data.ndim == 3 and data.shape[0] in (3, 4) and data.shape[-1] not in (3, 4):
        data = np.moveaxis(data[:3], 0, -1)
    if data.ndim == 3:
        rgb = data[:, :, :3].astype(np.float32)
        prepared.is_mono = False
    elif info["bayerpat"]:
        try:
            rgb = debayer(data, info["bayerpat"])
        except ValueError as exc:
            prepared.status = "failed"
            prepared.reason = str(exc)
            return prepared
        prepared.is_mono = False
    else:
        # Mono or filtered data. Stacked as luminance. Filter-aware combination is future work.
        rgb = np.repeat(data[:, :, None], 3, axis=2)
        prepared.is_mono = True
        prepared.flags.append("mono")
    prepared.rgb = rgb
    luminance = rgb.mean(axis=2).astype(np.float32)
    quality = score_luminance(luminance)
    prepared.star_count = quality.star_count
    prepared.fwhm_px = quality.fwhm_px
    prepared.eccentricity = quality.eccentricity
    prepared.background = quality.background
    prepared.rms = quality.rms
    prepared.snr = quality.snr
    prepared.flags.extend(flag for flag in quality.flags if flag not in prepared.flags)
    config = ensure_indexes(index_dir)
    solution = None
    if info["has_wcs"]:
        solution = header_solution(header, luminance.shape)
    if solution is None:
        solution = solve_luminance(
            luminance,
            config=config,
            ra_hint=info["ra"],
            dec_hint=info["dec"],
            scale_hint=info["pixscale"],
        )
    if solution is None:
        prepared.status = "failed"
        prepared.reason = "plate solve failed"
        return prepared
    prepared.wcs = solution.wcs
    prepared.ra = solution.ra
    prepared.dec = solution.dec
    prepared.pixscale = solution.pixscale
    prepared.rotation = solution.rotation
    prepared.solved_by = solution.solver
    prepared.wcs_text = solution.wcs_text
    prepared.fwhm_arcsec = quality.fwhm_px * solution.pixscale
    if quality.status != "accepted":
        prepared.status = "rejected"
        prepared.reason = quality.reason
        prepared.weight = 0.0
        return prepared
    prepared.status = "accepted"
    prepared.weight = weight_for(quality, prepared.exptime, solution.pixscale)
    return prepared
