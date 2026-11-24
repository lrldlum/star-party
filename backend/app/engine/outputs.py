"""Writers: linear float32 FITS master, 16-bit TIFF/PNG and JPEG of the stretch."""

from __future__ import annotations

import os
import uuid
import struct
import zlib
from pathlib import Path

import numpy as np
import tifffile
from astropy.io import fits
from PIL import Image


def _ascii(value: str, limit: int = 68) -> str:
    return value.encode("ascii", "ignore").decode()[:limit]


def write_master_fits(path, image: np.ndarray, *, meta: dict) -> Path:
    path = Path(path) if isinstance(path, (str, Path)) else path  # a path, or a file object (downloads)
    data = np.asarray(image, dtype=np.float32)
    payload = np.moveaxis(data, -1, 0) if data.ndim == 3 else data
    hdr = fits.Header()
    hdr["BUNIT"] = ("ADU", "linear, normalized to the reference frame")
    hdr["CREATOR"] = "StackTogether engine"
    hdr["STACKED"] = True
    if data.ndim == 3:
        hdr["COLORSPC"] = ("RGB", "planes are R, G, B (debayered)")
    for key, card in (("OBJECT", "object"), ("NCOMBINE", "ncombine"), ("EXPTIME", "exptime"),
                      ("REFSUB", "reference"), ("STACKVER", "version"), ("SESSION", "session")):
        if meta.get(card) is not None:
            v = meta[card]
            hdr[key] = _ascii(v) if isinstance(v, str) else v
    if meta.get("filter"):
        hdr["FILTER"] = (_ascii(str(meta["filter"])), "channel master (OSC = one-shot color)")
    contributors = meta.get("contributors") or []
    if contributors:
        hdr["NCONTRIB"] = len(contributors)
        for i, c in enumerate(contributors[:99], start=1):
            hdr[f"CONTR{i:02d}"] = _ascii(f"{c['name']}: {c['subs']} subs, {c['exposure_s']:.0f}s, {c['weight_pct']:.1f}%")
    for key, v in (meta.get("extra") or {}).items():  # e.g. SP_MEMBR / SP_CALIB on a member master
        hdr[str(key)[:8]] = _ascii(v) if isinstance(v, str) else v
    for line in meta.get("history", []):
        hdr.add_history(_ascii(line, 70))
    fits.writeto(path, payload, hdr, overwrite=True)
    return path


def to_uint16(display: np.ndarray) -> np.ndarray:
    return np.round(np.clip(display, 0, 1) * 65535.0).astype(np.uint16)


def to_uint8(display: np.ndarray) -> np.ndarray:
    return np.round(np.clip(display, 0, 1) * 255.0).astype(np.uint8)


def write_png16(path, display: np.ndarray) -> Path:
    """16-bit RGB PNG (Pillow cannot write 16-bit RGB, so encode directly)."""
    path = Path(path)
    arr = to_uint16(display)
    if arr.ndim == 2:
        arr = np.repeat(arr[..., None], 3, axis=2)
    h, w, _ = arr.shape
    raw = arr.astype(">u2").reshape(h, w * 3)
    rows = b"".join(b"\x00" + raw[y].tobytes() for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 16, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(rows, 6))
    png += chunk(b"IEND", b"")
    path.write_bytes(png)
    return path


def write_tiff16(path, display: np.ndarray, description: str = "") -> Path:
    path = Path(path)
    arr = to_uint16(display)
    tifffile.imwrite(path, arr, photometric="rgb" if arr.ndim == 3 else "minisblack",
                     compression="zlib", description=description or None)
    return path


STALE_TMP_AGE_S = 15 * 60


def _is_tmp_name(name: str) -> bool:
    return name.endswith(".tmp") or ".tmp." in name


def sweep_stale_tmp(folder, max_age_s: float = STALE_TMP_AGE_S, now: float | None = None) -> list[Path]:
    """QA P3a: remove temp files our writers leave behind when the process dies between save() and os.replace()
    (``.preview.png.<pid>.<id>.tmp``, ``.preview.jpg...tmp``, ``*.tmp.npy``, ``manifest.json.tmp``). Only files older
    than ``max_age_s`` go, so a write in flight is never touched. Returns what was removed."""
    import time as _time

    root = Path(folder)
    if not root.is_dir():
        return []
    cutoff = (now if now is not None else _time.time()) - max_age_s
    removed: list[Path] = []
    for item in root.rglob("*"):
        try:
            if item.is_file() and _is_tmp_name(item.name) and item.stat().st_mtime < cutoff:
                item.unlink(missing_ok=True)
                removed.append(item)
        except OSError:
            continue
    return removed


def _unique_tmp(path: Path) -> Path:
    return path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")


def write_jpeg(path, display: np.ndarray, quality: int = 92, max_edge: int | None = None) -> Path:
    path = Path(path)
    img = Image.fromarray(to_uint8(display))
    if max_edge and max(img.size) > max_edge:
        img.thumbnail((max_edge, max_edge), Image.LANCZOS)
    tmp = _unique_tmp(path)
    try:
        img.save(tmp, "JPEG", quality=quality, optimize=True, progressive=True)
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return path


def write_preview_png(path, display: np.ndarray, max_edge: int = 1600) -> Path:
    path = Path(path)
    img = Image.fromarray(to_uint8(display))
    if max(img.size) > max_edge:
        img.thumbnail((max_edge, max_edge), Image.LANCZOS)
    # Atomic with a unique temp name so concurrent writers/readers never collide or see a partial file.
    tmp = _unique_tmp(path)
    try:
        img.save(tmp, "PNG", optimize=True)
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return path
