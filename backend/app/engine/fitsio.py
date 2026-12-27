"""Read FITS lights and calibration frames, including ASIAIR / ZWO header cards."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from astropy.io import fits

_IMAGETYP = {
    "light": "light", "light frame": "light", "lights": "light",
    "dark": "dark", "dark frame": "dark", "darks": "dark",
    "flat": "flat", "flat field": "flat", "flat frame": "flat", "flats": "flat",
    "bias": "bias", "bias frame": "bias", "offset": "bias", "zero": "bias",
    "darkflat": "darkflat", "dark flat": "darkflat", "flatdark": "darkflat", "flat dark": "darkflat",
}

BAYER_PATTERNS = ("RGGB", "BGGR", "GRBG", "GBRG")


def _num(header, *keys, default=None):
    for key in keys:
        if key in header:
            try:
                value = float(header[key])
            except (TypeError, ValueError):
                continue
            if np.isfinite(value):
                return value
    return default


def _text(header, *keys, default=None):
    for key in keys:
        if key in header and header[key] not in (None, ""):
            return str(header[key]).strip()
    return default


def _sexagesimal(value: str, hours: bool) -> float | None:
    parts = value.replace(":", " ").replace("h", " ").replace("m", " ").replace("s", " ")
    parts = parts.replace("d", " ").replace("'", " ").replace('"', " ").split()
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    if not nums:
        return None
    sign = -1.0 if value.strip().startswith("-") else 1.0
    nums[0] = abs(nums[0])
    total = nums[0] + (nums[1] if len(nums) > 1 else 0) / 60 + (nums[2] if len(nums) > 2 else 0) / 3600
    total *= sign
    return total * 15.0 if hours else total


def shift_pattern(pattern: str, xoff: int, yoff: int) -> str:
    """Bayer pattern seen from a (xoff, yoff) offset into the mosaic."""
    grid = [[pattern[0], pattern[1]], [pattern[2], pattern[3]]]
    xo, yo = int(xoff) % 2, int(yoff) % 2
    return "".join(grid[(r + yo) % 2][(c + xo) % 2] for r in range(2) for c in range(2))


@dataclass
class SubHeader:
    imagetyp: str = "light"
    exptime: float = 0.0
    gain: float | None = None
    offset: float | None = None
    ccd_temp: float | None = None
    set_temp: float | None = None
    bayerpat: str | None = None
    instrument: str | None = None
    telescope: str | None = None
    filter_name: str | None = None
    object_name: str | None = None
    date_obs: str | None = None
    ra: float | None = None
    dec: float | None = None
    focallen: float | None = None
    xpixsz: float | None = None
    binning: int = 1
    width: int = 0
    height: int = 0
    pixscale: float | None = None  # arcsec / px
    roworder: str | None = None
    wcs: dict | None = None  # plate solve in the header: {"crval1", "crval2", "cd": [[..],[..]]}

    def to_dict(self) -> dict:
        return asdict(self)


def _seestar_instrument(header) -> str | None:
    """Use TELESCOP / CREATOR only when they name a Seestar. Other CREATOR cards are software."""
    from .seestar import model_from_text

    for key in ("TELESCOP", "CREATOR"):
        model = model_from_text(_text(header, key))
        if model and model != "Seestar":
            return model
    return None


def describe(header: fits.Header, shape: tuple[int, ...] | None = None) -> SubHeader:
    raw_type = (_text(header, "IMAGETYP", "FRAME", "FRAMETYP", default="light") or "light").lower()
    imagetyp = _IMAGETYP.get(raw_type, _IMAGETYP.get(raw_type.split()[0], "light") if raw_type else "light")
    bayer = _text(header, "BAYERPAT", "CFA-PAT", "COLORTYP")
    if bayer:
        bayer = bayer.upper().replace(" ", "")
        if bayer not in BAYER_PATTERNS:
            bayer = None
    if bayer:
        xoff = int(_num(header, "XBAYROFF", "BAYOFFX", default=0) or 0)
        yoff = int(_num(header, "YBAYROFF", "BAYOFFY", default=0) or 0)
        if xoff or yoff:
            bayer = shift_pattern(bayer, xoff, yoff)
    ra = _num(header, "RA", "CRVAL1" if header.get("CTYPE1", "").startswith("RA") else "__none__")
    dec = _num(header, "DEC", "CRVAL2" if header.get("CTYPE2", "").startswith("DEC") else "__none__")
    if ra is None and _text(header, "OBJCTRA"):
        ra = _sexagesimal(_text(header, "OBJCTRA"), hours=True)
    if dec is None and _text(header, "OBJCTDEC"):
        dec = _sexagesimal(_text(header, "OBJCTDEC"), hours=False)
    focallen = _num(header, "FOCALLEN")
    xpixsz = _num(header, "XPIXSZ", "PIXSIZE1", "PIXSIZE")
    binning = int(_num(header, "XBINNING", "BINNING", default=1) or 1)
    pixscale = None
    if focallen and xpixsz:
        # XPIXSZ in ASIAIR / NINA already includes binning; be tolerant of both.
        pixscale = 206.265 * xpixsz / focallen
    height = width = 0
    if shape is not None and len(shape) >= 2:
        height, width = int(shape[-2]), int(shape[-1])
    else:
        width = int(_num(header, "NAXIS1", default=0) or 0)
        height = int(_num(header, "NAXIS2", default=0) or 0)
    info = SubHeader(
        imagetyp=imagetyp,
        exptime=float(_num(header, "EXPTIME", "EXPOSURE", "EXPOSURETIME", default=0.0) or 0.0),
        gain=_num(header, "GAIN", "EGAIN"),
        offset=_num(header, "OFFSET", "BLKLEVEL"),
        ccd_temp=_num(header, "CCD-TEMP", "CCD_TEMP", "SENSOR-TEMP"),
        set_temp=_num(header, "SET-TEMP", "SET_TEMP"),
        bayerpat=bayer,
        instrument=_text(header, "INSTRUME", "CAMERA") or _seestar_instrument(header),
        telescope=_text(header, "TELESCOP"),
        filter_name=_text(header, "FILTER"),
        object_name=_text(header, "OBJECT"),
        date_obs=_text(header, "DATE-OBS", "DATE-LOC"),
        ra=ra,
        dec=dec,
        focallen=focallen,
        xpixsz=xpixsz,
        binning=binning,
        width=width,
        height=height,
        pixscale=pixscale,
        roworder=_text(header, "ROWORDER"),
        wcs=_wcs(header),
    )
    from .seestar import fill_header

    return fill_header(info, header)


def _wcs(header: fits.Header) -> dict | None:
    """CRVAL + CD (or CDELT + CROTA2) when the sub was plate-solved (ASIAIR solve, NINA, astrometry.net)."""
    if not (str(header.get("CTYPE1", "")).startswith("RA") and str(header.get("CTYPE2", "")).startswith("DEC")):
        return None
    try:
        c1, c2 = float(header["CRVAL1"]), float(header["CRVAL2"])
        if "CD1_1" in header:
            cd = [[float(header["CD1_1"]), float(header.get("CD1_2", 0.0))],
                  [float(header.get("CD2_1", 0.0)), float(header["CD2_2"])]]
        elif "CDELT1" in header:
            import math

            d1, d2 = float(header["CDELT1"]), float(header["CDELT2"])
            t = math.radians(float(header.get("CROTA2", 0.0)))
            cd = [[d1 * math.cos(t), -d2 * math.sin(t)], [d1 * math.sin(t), d2 * math.cos(t)]]
        else:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return {"crval1": c1, "crval2": c2, "cd": cd}


def read_header(path: str | Path) -> SubHeader:
    """Parse the header only (no pixel read; safe with BZERO-scaled 16-bit files)."""
    with open(path, "rb") as handle:
        magic = handle.read(16)
    if magic.startswith(b"XISF0100") or magic[:4] in (b"II*\x00", b"MM\x00*"):
        from .frameio import read_frame_header
        return read_frame_header(path)
    with fits.open(path, memmap=False, lazy_load_hdus=True) as hdul:
        for hdu in hdul:
            h = hdu.header
            naxis = int(h.get("NAXIS", 0) or 0)
            if naxis >= 2:
                shape = tuple(int(h[f"NAXIS{i}"]) for i in range(naxis, 0, -1))
                if naxis == 3 and shape[0] in (3, 4):
                    shape = shape[1:]
                info = describe(h, shape[-2:])
                from .seestar import fill_header

                return fill_header(info, h, path)
        info = describe(hdul[0].header)
        from .seestar import fill_header

        return fill_header(info, hdul[0].header, path)


def load_fits(path: str | Path) -> tuple[np.ndarray, fits.Header, SubHeader]:
    """Return (float32 image, raw header, parsed header).

    2-D data is a CFA mosaic or mono frame. 3-D (3, H, W) data is RGB and is
    returned as (H, W, 3). XISF and 16-bit TIFF lights are decoded here too so
    spool copies renamed to ``.fits`` still stack.
    """
    with open(path, "rb") as handle:
        magic = handle.read(16)
    if magic.startswith(b"XISF0100") or magic[:4] in (b"II*\x00", b"MM\x00*"):
        from .frameio import load_frame
        return load_frame(path)
    with fits.open(path, memmap=False) as hdul:
        for hdu in hdul:
            data = getattr(hdu, "data", None)
            if data is not None and getattr(data, "ndim", 0) >= 2:
                image = np.asarray(data, dtype=np.float32)
                header = hdu.header.copy()
                break
        else:
            raise ValueError(f"{Path(path).name}: FITS file has no image data")
    if image.ndim == 3:
        if image.shape[0] in (3, 4) and image.shape[-1] not in (3, 4):
            image = np.moveaxis(image[:3], 0, -1)
        elif image.shape[0] == 1:
            image = image[0]
    info = describe(header, image.shape[:2] if image.ndim == 3 else image.shape)
    from .seestar import fill_header

    fill_header(info, header, path)
    if info.height == 0 and image.ndim >= 2:
        info.height, info.width = image.shape[:2]
    if image.ndim == 3:
        info.height, info.width = image.shape[:2]
    return image, header, info


def truncation_problem(head: bytes, total: int, name: str = "file") -> str | None:
    """A FITS upload shorter than its own primary header promises (a partial copy from the phone)? Returns the reason,
    or None when it is whole or not parseable as FITS here (left to the normal loader)."""
    B = 2880
    if total <= 0 or not head.startswith(b"SIMPLE  ="):
        return None
    cards: dict[str, str] = {}
    hdr_len = 0
    for off in range(0, len(head) - 79, 80):
        card = head[off:off + 80].decode("ascii", "replace")
        key = card[:8].strip()
        if key == "END":
            hdr_len = ((off + 80 + B - 1) // B) * B
            break
        if card[8:10] == "= ":
            cards[key] = card[10:].split("/")[0].strip()
    if not hdr_len:
        return None if len(head) < 36 * B else f"{name}: no END card in the FITS header"
    try:
        bitpix = abs(int(cards.get("BITPIX", "0")))
        naxis = int(cards.get("NAXIS", "0"))
        n = 1 if naxis else 0
        for i in range(1, naxis + 1):
            n *= int(cards.get(f"NAXIS{i}", "0"))
    except ValueError:
        return None
    data = n * bitpix // 8
    expected = hdr_len + ((data + B - 1) // B) * B
    if total < hdr_len + data:
        return (f"{name} is truncated: {total / 1e6:.1f} of {expected / 1e6:.1f} MB arrived (size from its FITS header). "
                "Partial copy; re-copy it from the ASIAIR")
    return None
