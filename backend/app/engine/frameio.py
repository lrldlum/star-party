"""Read FITS, XISF, and 16-bit TIFF light frames into the stacking pipeline.

Incoming files keep their original bytes (and sha256). Detection is by magic,
because spool and raw copies are often renamed to ``.fits``. Pixel values stay
linear: 16-bit samples become float32 ADU, with no stretch and no 8-bit downcast.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
from astropy.io import fits
from astropy.io.fits.verify import VerifyError

from .fitsio import SubHeader, describe

FITS_MAGIC = b"SIMPLE  ="
XISF_MAGIC = b"XISF0100"
TIFF_MAGICS = (b"II*\x00", b"MM\x00*")
LIGHT_FORMAT_HELP = (
    "send a .fit/.fits/.fts, .xisf, or 16-bit .tif/.tiff light frame"
)
MAX_PIXELS = 64_000_000

_XISF_PROPERTIES = {
    "INSTRUME": ("Instrument:Camera:Name", "Instrument:Telescope:Name"),
    "TELESCOP": ("Instrument:Telescope:Name",),
    "EXPTIME": ("Instrument:ExposureTime", "Instrument:FrameExposureTime"),
    "EXPOSURE": ("Instrument:ExposureTime",),
    "FILTER": ("Instrument:Filter:Name",),
    "GAIN": ("Instrument:Camera:Gain",),
    "OFFSET": ("Instrument:Camera:Offset",),
    "XBINNING": ("Instrument:Camera:XBinning",),
    "YBINNING": ("Instrument:Camera:YBinning",),
    "CCD-TEMP": ("Instrument:Sensor:Temperature",),
    "SET-TEMP": ("Instrument:Sensor:TargetTemperature",),
    "DATE-OBS": ("Observation:Time:Start",),
    "OBJECT": ("Observation:Object:Name",),
    "RA": ("Observation:Center:RA", "Observation:Center:X"),
    "DEC": ("Observation:Center:Dec", "Observation:Center:Y"),
    "FOCALLEN": ("Instrument:Telescope:FocalLength",),
    "XPIXSZ": ("Instrument:Sensor:XPixelSize",),
    "BAYERPAT": ("Instrument:Camera:CFAPattern", "Instrument:Sensor:BayerPattern"),
    "IMAGETYP": ("Observation:ImageType", "Instrument:FrameType"),
}

_TIFF_KEYS = (
    "INSTRUME", "CAMERA", "GAIN", "OFFSET", "XBINNING", "YBINNING", "EXPTIME", "EXPOSURE",
    "CCD-TEMP", "SET-TEMP", "FILTER", "BAYERPAT", "DATE-OBS", "IMAGETYP", "OBJECT",
    "RA", "DEC", "OBJCTRA", "OBJCTDEC", "FOCALLEN", "XPIXSZ", "TELESCOP",
)


def frame_kind(head: bytes | None) -> str | None:
    """``fits``, ``xisf``, ``tiff``, or None."""
    blob = bytes(head or b"")
    if blob.startswith(FITS_MAGIC) or blob.startswith(b"SIMPLE"):
        return "fits"
    if blob.startswith(XISF_MAGIC):
        return "xisf"
    if blob[:4] in TIFF_MAGICS:
        return "tiff"
    return None


def _keyword_text(raw) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip().strip("'").strip()
    return text or None


def _header_from_cards(cards: dict, width: int, height: int) -> fits.Header:
    header = fits.Header()
    header["NAXIS1"] = int(width)
    header["NAXIS2"] = int(height)
    for key, value in cards.items():
        if value is None or value == "":
            continue
        try:
            header[key] = value
        except (ValueError, TypeError, VerifyError):
            header[key] = str(value)
    return header


def _as_header_value(text: str):
    try:
        if any(c in text for c in ".eE"):
            number = float(text)
        else:
            number = int(text)
        if np.isfinite(number):
            return number
    except (TypeError, ValueError):
        pass
    return text


def _xisf_cards(image_meta: dict) -> dict:
    cards: dict = {}
    for key, entries in (image_meta.get("FITSKeywords") or {}).items():
        if not entries:
            continue
        text = _keyword_text(entries[0].get("value") if isinstance(entries[0], dict) else entries[0])
        if text is not None:
            cards[str(key).strip().upper()] = _as_header_value(text)
    props = image_meta.get("XISFProperties") or {}
    for card, names in _XISF_PROPERTIES.items():
        if card in cards:
            continue
        for name in names:
            prop = props.get(name)
            if not prop:
                continue
            value = prop.get("value") if isinstance(prop, dict) else prop
            text = _keyword_text(value)
            if text is not None:
                cards[card] = _as_header_value(text)
                break
    return cards


def _tiff_cards(page) -> dict:
    cards: dict = {}
    description = getattr(page, "description", None) or ""
    if isinstance(description, bytes):
        description = description.decode("utf-8", "replace")
    text = str(description).strip()
    if text.startswith("{"):
        try:
            values = json.loads(text)
        except ValueError:
            values = {}
        if isinstance(values, dict):
            for key in _TIFF_KEYS:
                if key in values and values[key] not in (None, ""):
                    cards[key] = values[key]
    elif text:
        for key in _TIFF_KEYS:
            match = re.search(rf"\b{re.escape(key)}\s*[=:]\s*('([^']*)'|\"([^\"]*)\"|([^\s,;]+))", text, re.I)
            if match:
                cards[key] = next(g for g in match.groups()[1:] if g is not None)
    return cards


def _linear_float32(data: np.ndarray, name: str) -> np.ndarray:
    array = np.asarray(data)
    if array.dtype == np.uint8:
        raise ValueError(f"{name}: 8-bit images lose light-frame bit depth; send a 16-bit TIFF or XISF")
    if array.dtype == np.int16:
        array = array.astype(np.int32) + 32768
    if array.ndim == 3:
        if array.shape[-1] == 1:
            array = array[..., 0]
        elif array.shape[0] in (3, 4) and array.shape[-1] not in (3, 4):
            array = np.moveaxis(array[:3], 0, -1)
        elif array.shape[-1] not in (3, 4) and array.shape[0] not in (1, 3, 4):
            raise ValueError(f"{name}: expected a mono, Bayer, or RGB light frame")
        elif array.shape[-1] == 4:
            array = array[..., :3]
    if array.ndim not in (2, 3):
        raise ValueError(f"{name}: expected a 2-D sensor image")
    pixels = int(np.prod(array.shape[:2]))
    if pixels <= 0 or pixels > MAX_PIXELS:
        raise ValueError(f"{name}: expected a sensor image of up to 64 million pixels")
    if not np.isfinite(array.astype(np.float64, copy=False)).all():
        raise ValueError(f"{name}: image contains non-finite pixels")
    return np.asarray(array, dtype=np.float32)


def _load_xisf(path: Path) -> tuple[np.ndarray, fits.Header, SubHeader]:
    from xisf import XISF

    reader = XISF(str(path))
    images = reader.get_images_metadata()
    if len(images) != 1:
        raise ValueError(f"{path.name}: expected one sensor image in the XISF file")
    meta = images[0]
    width, height, channels = meta["geometry"]
    if channels not in (1, 3) or width * height > MAX_PIXELS:
        raise ValueError(f"{path.name}: expected a mono or RGB XISF light of up to 64 million pixels")
    raw = np.asarray(reader.read_image(0))
    image = _linear_float32(raw, path.name)
    header = _header_from_cards(_xisf_cards(meta), width, height)
    info = describe(header, image.shape[:2] if image.ndim == 3 else image.shape)
    return image, header, info


def _load_tiff(path: Path) -> tuple[np.ndarray, fits.Header, SubHeader]:
    import tifffile

    with tifffile.TiffFile(path) as tif:
        if not tif.pages:
            raise ValueError(f"{path.name}: TIFF file has no image")
        page = tif.pages[0]
        try:
            data = page.asarray()
        except (ValueError, NotImplementedError) as exc:
            if "imagecodecs" not in str(exc).lower():
                raise
            from PIL import Image
            with Image.open(path) as image:
                data = np.array(image)
        if data.dtype not in (np.uint16, np.int16):
            raise ValueError(f"{path.name}: TIFF light frames must be 16-bit (got {data.dtype})")
        image = _linear_float32(data, path.name)
        height, width = image.shape[:2]
        header = _header_from_cards(_tiff_cards(page), width, height)
    info = describe(header, image.shape[:2] if image.ndim == 3 else image.shape)
    return image, header, info


def _peek(path: Path, n: int = 16) -> bytes:
    with open(path, "rb") as handle:
        return handle.read(n)


def load_frame(path: str | Path) -> tuple[np.ndarray, fits.Header, SubHeader]:
    """Return (float32 image, header, parsed header) for FITS, XISF, or 16-bit TIFF."""
    path = Path(path)
    kind = frame_kind(_peek(path))
    if kind == "xisf":
        return _load_xisf(path)
    if kind == "tiff":
        return _load_tiff(path)
    from .fitsio import load_fits
    return load_fits(path)


def read_frame_header(path: str | Path) -> SubHeader:
    path = Path(path)
    kind = frame_kind(_peek(path))
    if kind in {"xisf", "tiff"}:
        _image, _header, info = load_frame(path)
        return info
    from .fitsio import read_header
    return read_header(path)


def bayer_problem(header, filename: str | None = None) -> str | None:
    raw = header.get("BAYERPAT") if hasattr(header, "get") else None
    if raw in (None, ""):
        return None
    pattern = str(raw).strip().strip("'").strip().upper()
    if pattern in {"", "RGGB", "BGGR", "GRBG", "GBRG"}:
        return None
    return f"{filename or 'file'}: unknown Bayer pattern {pattern!r} (RGGB, BGGR, GRBG or GBRG)"


def validate_light_file(path: str | Path, filename: str | None = None) -> tuple[np.ndarray, fits.Header, SubHeader]:
    """Decode a light and refuse unreadable, 8-bit, or unknown-Bayer frames."""
    path = Path(path)
    name = filename or path.name
    head = _peek(path, 2880)
    kind = frame_kind(head)
    if kind is None:
        raise ValueError(f"{name} is not a light frame; {LIGHT_FORMAT_HELP}")
    image, header, info = load_frame(path)
    why = bayer_problem(header, name)
    if why:
        raise ValueError(why)
    return image, header, info
