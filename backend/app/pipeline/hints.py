"""Read the FITS header hints ASIAIR and similar controllers actually write."""

from __future__ import annotations

import re
from typing import Any

from astropy.io import fits


def _num(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _sexagesimal_to_deg(text: str, hours: bool) -> float | None:
    raw = text.strip().upper().replace("H", " ").replace("M", " ").replace("S", " ")
    raw = raw.replace("D", " ").replace("'", " ").replace('"', " ")
    raw = raw.replace(":", " ")
    sign = -1 if raw.startswith("-") else 1
    raw = raw.lstrip("+-")
    parts = [p for p in re.split(r"\s+", raw) if p]
    if len(parts) < 2:
        return None
    try:
        high = float(parts[0])
        mid = float(parts[1])
        low = float(parts[2]) if len(parts) > 2 else 0.0
    except ValueError:
        return None
    value = high + mid / 60.0 + low / 3600.0
    if hours:
        value *= 15.0
    return sign * value


def ra_dec_from_header(header: fits.Header) -> tuple[float | None, float | None]:
    ra = dec = None
    if "OBJCTRA" in header:
        ra = _sexagesimal_to_deg(str(header["OBJCTRA"]), hours=True)
    if "OBJCTDEC" in header:
        dec = _sexagesimal_to_deg(str(header["OBJCTDEC"]), hours=False)
    if ra is None and "CRVAL1" in header and _has_wcs_matrix(header):
        ra = _num(header.get("CRVAL1"))
    if dec is None and "CRVAL2" in header and _has_wcs_matrix(header):
        dec = _num(header.get("CRVAL2"))
    if ra is None:
        raw = header.get("RA")
        ra = _num(raw)
        if ra is None and raw is not None:
            ra = _sexagesimal_to_deg(str(raw), hours=True)
        elif ra is not None and ":" in str(header.get("RA", "")):
            ra = _sexagesimal_to_deg(str(header.get("RA")), hours=True)
    if dec is None:
        raw = header.get("DEC")
        if raw is None:
            raw = header.get("DEC ")
        dec = _num(raw)
        if dec is None and raw is not None:
            dec = _sexagesimal_to_deg(str(raw), hours=False)
    if ra is not None and not 0 <= ra < 360:
        ra = ra % 360
    if dec is not None and not -90 <= dec <= 90:
        dec = None
    return ra, dec


def _has_wcs_matrix(header: fits.Header) -> bool:
    keys = set(header.keys())
    return bool({"CD1_1", "CDELT1"} & keys)


def pixscale_from_header(header: fits.Header) -> float | None:
    for key in ("PIXSCALE", "SECPIX", "SCALE"):
        value = _num(header.get(key))
        if value and 0.05 < value < 100:
            return value
    pix = _num(header.get("XPIXSZ")) or _num(header.get("PIXSIZE")) or _num(header.get("XPIXELSZ"))
    focal = _num(header.get("FOCALLEN")) or _num(header.get("FOCAL"))
    if not pix or not focal or focal <= 0:
        return None
    binning = _num(header.get("XBINNING")) or 1.0
    # arcsec/pixel = 206.265 * pixel_um * bin / focal_mm
    return 206.265 * pix * binning / focal


def exposure_seconds(header: fits.Header) -> float:
    for key in ("EXPTIME", "EXPOSURE", "ONTIME"):
        value = _num(header.get(key))
        if value and value > 0:
            return float(value)
    return 1.0


def is_light_frame(header: fits.Header) -> tuple[bool, str | None]:
    kind = str(header.get("IMAGETYP") or header.get("IMAGETYP") or "").strip().lower()
    if not kind:
        return True, None
    if any(token in kind for token in ("light", "object", "science", "sky")):
        return True, None
    if any(token in kind for token in ("dark", "bias", "flat")):
        return False, f"not a light frame ({header.get('IMAGETYP')})"
    return True, None


def describe_header(header: fits.Header) -> dict[str, Any]:
    ra, dec = ra_dec_from_header(header)
    bayer = header.get("BAYERPAT")
    filt = header.get("FILTER")
    if isinstance(filt, str):
        filt = filt.strip() or None
    return {
        "ra": ra,
        "dec": dec,
        "pixscale": pixscale_from_header(header),
        "exptime": exposure_seconds(header),
        "bayerpat": str(bayer).strip() if bayer else None,
        "filter": filt,
        "gain": _num(header.get("GAIN")),
        "instrument": (str(header.get("INSTRUME")).strip() if header.get("INSTRUME") else None),
        "object": (str(header.get("OBJECT")).strip() if header.get("OBJECT") else None),
        "imagetyp": (str(header.get("IMAGETYP")).strip() if header.get("IMAGETYP") else None),
        "has_wcs": _has_wcs_matrix(header) and "CRVAL1" in header and "CRVAL2" in header,
    }
