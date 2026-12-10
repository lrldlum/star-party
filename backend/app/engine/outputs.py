"""Writers: linear float32 FITS master, 16-bit TIFF/PNG and JPEG of the stretch."""

from __future__ import annotations

import os
import tempfile
import time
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


def write_master_fits(path, image: np.ndarray, *, meta: dict, wcs_header: fits.Header | None = None) -> Path:
    path = Path(path) if isinstance(path, (str, Path)) else path  # a path, or a file object (downloads)
    data = np.asarray(image, dtype=np.float32)
    payload = np.moveaxis(data, -1, 0) if data.ndim == 3 else data
    hdr = fits.Header() if wcs_header is None else wcs_header.copy()
    hdr["BUNIT"] = ("ADU", meta.get("unit_comment", "linear, normalized to the reference frame"))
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
    if not isinstance(path, (str, Path)):
        fits.writeto(path, payload, hdr, overwrite=True)
        return path
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # writeto(overwrite=True) truncates the destination first. A reader then sees a
    # missing or partial FITS (no FILTER card) until the new bytes land.
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        fits.writeto(tmp, payload, hdr, overwrite=True)
        with open(tmp, "rb") as handle:
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return path


def to_uint16(display: np.ndarray) -> np.ndarray:
    return np.round(np.clip(display, 0, 1) * 65535.0).astype(np.uint16)


def to_uint8(display: np.ndarray) -> np.ndarray:
    shown = np.nan_to_num(np.asarray(display), nan=0.0, posinf=1.0, neginf=0.0)
    return np.round(np.clip(shown, 0, 1) * 255.0).astype(np.uint8)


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


log = __import__("logging").getLogger("stacktogether.engine")


def fsync_dir(folder: Path) -> None:
    """Best-effort fsync of a directory so a rename is durable. Some filesystems refuse it; that is fine."""
    flags = os.O_RDONLY
    if hasattr(os, "O_DIRECTORY"):
        flags |= os.O_DIRECTORY
    try:
        fd = os.open(folder, flags)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def fsync_file(path: Path) -> None:
    with open(path, "rb") as fh:
        os.fsync(fh.fileno())


def publish_tmp(tmp: Path, dest: Path) -> None:
    """fsync the temp file, os.replace onto dest, then fsync the directory (where practical).

    Windows raises PermissionError when the viewer still has dest open. Retry a few times; the
    temp file stays put until the replace lands, so a reader never sees a partial preview.
    """
    try:
        fsync_file(tmp)
    except OSError:
        pass
    last: PermissionError | None = None
    for attempt in range(5):
        try:
            os.replace(tmp, dest)
            last = None
            break
        except PermissionError as exc:
            last = exc
            if attempt == 4:
                break
            time.sleep(0.1)
    if last is not None:
        raise last
    fsync_dir(dest.parent)


def write_npy_atomic(path, arr) -> Path:
    """Write a .npy via a temp file in the same directory: flush + fsync, os.replace, fsync the directory.
    A crash mid-write never leaves a truncated dest (the previous file, if any, stays)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _unique_tmp(path)
    try:
        with open(tmp, "wb") as fh:
            np.save(fh, np.asanyarray(arr))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        fsync_dir(path.parent)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return path


def npy_complete(path) -> bool:
    """True when path is a well-formed .npy whose payload is fully present (a truncated file is not)."""
    path = Path(path)
    try:
        size = path.stat().st_size
        if size < 16:
            return False
        from numpy.lib import format as npio
        with open(path, "rb") as fh:
            version = npio.read_magic(fh)
            if version == (1, 0):
                shape, _fortran, dtype = npio.read_array_header_1_0(fh)
            elif version == (2, 0):
                shape, _fortran, dtype = npio.read_array_header_2_0(fh)
            else:
                shape, _fortran, dtype = npio._read_array_header(fh, version)
            start = fh.tell()
        need = int(np.prod(shape, dtype=np.int64)) * int(dtype.itemsize)
        return need >= 0 and size >= start + need
    except Exception:
        return False


def quarantine_master_npy(path) -> Path | None:
    """Move an unreadable/truncated master aside (not a .npy, so readers and exists() checks ignore it)."""
    path = Path(path)
    dest = path.with_name(path.name + ".corrupt")
    try:
        dest.unlink(missing_ok=True)
        path.replace(dest)
        log.warning("quarantined unreadable master %s -> %s", path, dest)
        return dest
    except OSError:
        try:
            path.unlink()
            log.warning("deleted unreadable master %s (could not quarantine)", path)
        except OSError:
            return None
        return None


def master_npy_readable(path) -> bool:
    path = Path(path)
    return path.is_file() and npy_complete(path)


def ensure_master_npy(path) -> bool:
    """True if path is a complete master .npy. A truncated or unreadable file is quarantined and this is False."""
    path = Path(path)
    if not path.is_file():
        return False
    if npy_complete(path):
        return True
    quarantine_master_npy(path)
    return False


def load_master_npy(path, *, mmap_mode: str | None = "r"):
    """Load a master .npy, or None if it is missing, truncated or unreadable. A bad file is quarantined
    so the next read does not SIGBUS/EOFError (QA d1df8a5: group_metrics mmap of a truncated master_linear.npy)."""
    path = Path(path)
    if not path.is_file():
        return None
    if not npy_complete(path):
        quarantine_master_npy(path)
        return None
    try:
        return np.load(path, mmap_mode=mmap_mode) if mmap_mode else np.load(path)
    except (OSError, ValueError, EOFError) as exc:
        log.warning("unreadable master %s: %s", path, exc)
        quarantine_master_npy(path)
        return None



def write_jpeg(path, display: np.ndarray, quality: int = 92, max_edge: int | None = None) -> Path:
    path = Path(path)
    img = Image.fromarray(to_uint8(display))
    if max_edge and max(img.size) > max_edge:
        img.thumbnail((max_edge, max_edge), Image.LANCZOS)
    tmp = _unique_tmp(path)
    try:
        img.save(tmp, "JPEG", quality=quality, optimize=True, progressive=True)
        publish_tmp(tmp, path)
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
        publish_tmp(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return path
