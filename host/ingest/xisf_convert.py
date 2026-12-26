"""Turn an XISF light into a FITS file the stacking engine already reads."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from astropy.io import fits


def xisf_to_fits(src: Path, dest: Path) -> Path:
    from xisf import XISF

    reader = XISF(str(src))
    images = reader.get_images_metadata()
    if len(images) != 1:
        raise ValueError(f"{src.name}: expected one sensor image in the XISF file.")
    image = images[0]
    width, height, channels = image["geometry"]
    if channels != 1:
        raise ValueError(f"{src.name}: expected a single-channel sensor image.")
    data = np.asarray(reader.read_image(0)).reshape(height, width)
    header = fits.Header()
    for key in ("INSTRUME", "GAIN", "OFFSET", "XBINNING", "YBINNING", "BAYERPAT", "EXPTIME",
                "EXPOSURE", "CCD-TEMP", "SET-TEMP", "FILTER", "DATE-OBS", "IMAGETYP", "OBJECT"):
        values = image.get("FITSKeywords", {}).get(key, [])
        if values:
            header[key] = values[0]["value"].strip().strip("'").strip()
    header.setdefault("IMAGETYP", "LIGHT")
    dest.parent.mkdir(parents=True, exist_ok=True)
    fits.PrimaryHDU(data=data, header=header).writeto(dest, overwrite=True)
    return dest
