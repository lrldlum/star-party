"""Fast compressed live preview and on-demand full-resolution tiles.

The Live view writes a small WebP (about 800 px, target under 120 KB) before the
larger preview.png so phones on a weak link can paint the new sub immediately.
Zoomed clients then fetch only the visible 256 px tiles of the full-resolution
master. Every publish goes through ``atomic_replace`` so Windows never hits
WinError 5 while a reader still has the previous file open.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import threading
import uuid
from pathlib import Path

import numpy as np
from PIL import Image

from .atomic_io import atomic_replace
from .outputs import publish_tmp, to_uint8

FAST_PREVIEW_NAME = "preview_fast.webp"
FAST_PREVIEW_EDGE = 800
FAST_PREVIEW_MIN_EDGE = 640
FAST_PREVIEW_MAX_EDGE = 960
FAST_PREVIEW_TARGET_BYTES = 100_000
FAST_PREVIEW_MAX_BYTES = 120_000
TILE_SIZE = 256
TILE_JPEG_QUALITY = 85

_FULL_LOCK = threading.Lock()
_SRC_LOCK = threading.Lock()
_SRC_CACHE: dict[str, tuple[str, Image.Image]] = {}


def _unique_tmp(path: Path) -> Path:
    return path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")


def _atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(text)
        atomic_replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _encode_fast(img: Image.Image) -> tuple[bytes, str]:
    """Return (bytes, format) for a thumbnail that prefers WebP and stays near the size target."""
    rgb = img.convert("RGB")
    last = b""
    last_fmt = "WEBP"
    for edge in (FAST_PREVIEW_EDGE, 720, FAST_PREVIEW_MIN_EDGE):
        thumb = rgb.copy()
        if max(thumb.size) > edge:
            thumb.thumbnail((edge, edge), Image.LANCZOS)
        elif max(thumb.size) > FAST_PREVIEW_MAX_EDGE:
            thumb.thumbnail((FAST_PREVIEW_MAX_EDGE, FAST_PREVIEW_MAX_EDGE), Image.LANCZOS)
        for quality in (72, 64, 56, 48, 40):
            buf = io.BytesIO()
            try:
                thumb.save(buf, "WEBP", quality=quality, method=4)
                fmt = "WEBP"
            except (OSError, ValueError, KeyError):
                buf = io.BytesIO()
                thumb.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
                fmt = "JPEG"
            data = buf.getvalue()
            last, last_fmt = data, fmt
            if len(data) <= FAST_PREVIEW_TARGET_BYTES:
                return data, fmt
            if len(data) <= FAST_PREVIEW_MAX_BYTES and quality <= 64:
                return data, fmt
        if last and len(last) <= FAST_PREVIEW_MAX_BYTES:
            return last, last_fmt
    return last, last_fmt


def write_fast_preview(path, display: np.ndarray) -> Path:
    """Write the small live preview with a unique temp file and ``atomic_replace``."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.fromarray(to_uint8(display))
    if max(img.size) > FAST_PREVIEW_MAX_EDGE:
        img.thumbnail((FAST_PREVIEW_MAX_EDGE, FAST_PREVIEW_MAX_EDGE), Image.LANCZOS)
    data, fmt = _encode_fast(img)
    suffix = ".webp" if fmt == "WEBP" else ".jpg"
    if path.suffix.lower() not in (".webp", ".jpg", ".jpeg"):
        path = path.with_suffix(suffix)
    tmp = _unique_tmp(path)
    try:
        tmp.write_bytes(data)
        publish_tmp(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return path


def write_fast_preview_from_png(png_path, dest) -> Path | None:
    """Build the fast preview from an existing preview.png (old stacks, on-demand fallback)."""
    png_path, dest = Path(png_path), Path(dest)
    if not png_path.is_file():
        return None
    with Image.open(png_path) as im:
        arr = np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0
    return write_fast_preview(dest, arr)


def max_zoom_for(width: int, height: int, tile_size: int = TILE_SIZE) -> int:
    span = max(1, math.ceil(max(int(width), int(height)) / max(1, int(tile_size))))
    return max(0, math.ceil(math.log2(span)))


def zoom_scale(z: int, max_zoom: int) -> float:
    z = int(z)
    max_zoom = int(max_zoom)
    if z < 0 or z > max_zoom:
        raise ValueError("zoom out of range")
    return 2.0 ** (z - max_zoom)


def level_size(width: int, height: int, z: int, max_zoom: int) -> tuple[int, int]:
    scale = zoom_scale(z, max_zoom)
    return max(1, int(round(width * scale))), max(1, int(round(height * scale)))


def tile_grid(width: int, height: int, z: int, tile_size: int = TILE_SIZE) -> tuple[int, int, int]:
    mz = max_zoom_for(width, height, tile_size)
    lw, lh = level_size(width, height, z, mz)
    cols = max(1, math.ceil(lw / tile_size))
    rows = max(1, math.ceil(lh / tile_size))
    return cols, rows, mz


def tile_bounds_ok(width: int, height: int, z: int, x: int, y: int, tile_size: int = TILE_SIZE) -> bool:
    try:
        cols, rows, mz = tile_grid(width, height, z, tile_size)
    except ValueError:
        return False
    if z < 0 or z > mz:
        return False
    return 0 <= int(x) < cols and 0 <= int(y) < rows


def tile_etag(revision: str | int, z: int, x: int, y: int) -> str:
    raw = f"{revision}:{int(z)}:{int(x)}:{int(y)}"
    digest = hashlib.sha256(raw.encode()).hexdigest()[:16]
    return f'"{digest}"'


def source_size(root: Path) -> tuple[int, int] | None:
    """Full-resolution pixel size: master if present, otherwise the live preview."""
    master = Path(root) / "outputs" / "master_linear.npy"
    if master.is_file():
        try:
            arr = np.load(master, mmap_mode="r")
            if arr.ndim >= 2:
                return int(arr.shape[1]), int(arr.shape[0])
        except (OSError, ValueError, EOFError):
            pass
    preview = Path(root) / "outputs" / "preview.png"
    if preview.is_file():
        try:
            with Image.open(preview) as im:
                return int(im.size[0]), int(im.size[1])
        except (OSError, ValueError):
            return None
    return None


def tile_revision(root: Path) -> str:
    """Generation key: master mtime when a full master exists, else preview.png mtime."""
    root = Path(root)
    master = root / "outputs" / "master_linear.npy"
    preview = root / "outputs" / "preview.png"
    fast = root / "outputs" / FAST_PREVIEW_NAME
    parts = []
    for path in (master, preview, fast):
        try:
            parts.append(str(path.stat().st_mtime_ns))
        except OSError:
            parts.append("0")
    return "-".join(parts)


def tile_metadata(stack_id: str, root: Path, token: str, version: int) -> dict | None:
    size = source_size(root)
    if not size:
        return None
    width, height = size
    mz = max_zoom_for(width, height, TILE_SIZE)
    revision = tile_revision(root)
    return {
        "width": width,
        "height": height,
        "tile_size": TILE_SIZE,
        "min_zoom": 0,
        "max_zoom": mz,
        "revision": revision,
        "version": int(version),
        "url_template": (
            f"/api/stacks/{stack_id}/tiles/{{z}}/{{x}}/{{y}}"
            f"?v={int(version)}&r={revision}&t={token}"
        ),
    }


def progressive_payload(stack_id: str, root: Path, token: str, version: int, *, display_override: bool = False) -> dict:
    """Fields added to stack status / party preview payloads. Existing keys stay unchanged."""
    root = Path(root)
    fast = root / "outputs" / FAST_PREVIEW_NAME
    preview = root / "outputs" / "preview.png"
    progressive_url = None
    if not display_override and int(version) > 0 and (fast.is_file() or preview.is_file()):
        progressive_url = (
            f"/api/stacks/{stack_id}/live/preview-fast.webp?v={int(version)}&t={token}"
        )
    tiles = tile_metadata(stack_id, root, token, version) if progressive_url or preview.is_file() else None
    return {
        "progressive_preview_url": progressive_url,
        "tiles": tiles,
    }


def ensure_live_full_jpeg(root: Path) -> Path | None:
    """Render (or reuse) outputs/live_full.jpg from the linear master, same stretch as Live zoom."""
    root = Path(root)
    src = root / "outputs" / "master_linear.npy"
    if not src.exists():
        return None
    out = root / "outputs" / "live_full.jpg"
    stamp_file = root / "outputs" / "live_full.src"
    stf_path = root / "outputs" / "live_stf.npz"
    stamp = str(src.stat().st_mtime_ns) + (f":{stf_path.stat().st_mtime_ns}" if stf_path.exists() else "")
    with _FULL_LOCK:
        if out.exists() and stamp_file.exists() and stamp_file.read_text() == stamp:
            return out
        from .session import LIVE_PREVIEW_EDGE
        from .stretch import apply_live_stf_full, black_floor, live_autostretch_full
        from .outputs import load_master_npy

        image = load_master_npy(src)
        if image is None:
            return None
        display = None
        if stf_path.exists():
            try:
                with np.load(stf_path) as z:
                    stf = json.loads(bytes(z["stf"]).decode())
                    models = z["models"] if z["models"].ndim == 3 else None
                if len(stf.get("lo") or []) == 3:
                    display, _ = apply_live_stf_full(image, stf, models)
            except (OSError, ValueError, KeyError):
                display = None
        if display is None:
            factor = max(1, max(image.shape[0], image.shape[1]) // LIVE_PREVIEW_EDGE)
            display, _ = live_autostretch_full(image, factor)
        black_floor(display)
        rgb8 = (display * 255.0 + 0.5).astype("uint8")
        del display
        tmp = out.with_name(f".{out.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp.jpg")
        try:
            Image.fromarray(rgb8, "RGB").save(tmp, "JPEG", quality=90)
            atomic_replace(tmp, out)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
        _atomic_write_text(stamp_file, stamp)
    return out


def _open_source_image(root: Path) -> tuple[Image.Image, str] | None:
    root = Path(root)
    full = ensure_live_full_jpeg(root)
    if full is not None and full.is_file():
        stamp = tile_revision(root)
        key = str(root)
        with _SRC_LOCK:
            cached = _SRC_CACHE.get(key)
            if cached and cached[0] == stamp:
                return cached[1], stamp
        with Image.open(full) as im:
            image = im.convert("RGB")
            image.load()
        with _SRC_LOCK:
            _SRC_CACHE[key] = (stamp, image)
        return image, stamp
    preview = root / "outputs" / "preview.png"
    if preview.is_file():
        stamp = tile_revision(root)
        with Image.open(preview) as im:
            image = im.convert("RGB")
            image.load()
        return image, stamp
    return None


def render_tile(root: Path, z: int, x: int, y: int, tile_size: int = TILE_SIZE) -> tuple[bytes, str, str]:
    """Return (jpeg_bytes, etag, revision) for one tile. Raises ValueError on bad bounds."""
    opened = _open_source_image(root)
    if opened is None:
        raise FileNotFoundError("no tile source")
    image, revision = opened
    width, height = image.size
    if not tile_bounds_ok(width, height, z, x, y, tile_size):
        raise ValueError("tile out of bounds")
    mz = max_zoom_for(width, height, tile_size)
    lw, lh = level_size(width, height, z, mz)
    if (lw, lh) != (width, height):
        level = image.resize((lw, lh), Image.LANCZOS)
    else:
        level = image
    left = int(x) * tile_size
    top = int(y) * tile_size
    right = min(lw, left + tile_size)
    bottom = min(lh, top + tile_size)
    tile = level.crop((left, top, right, bottom))
    if tile.size != (tile_size, tile_size):
        canvas = Image.new("RGB", (tile_size, tile_size), (0, 0, 0))
        canvas.paste(tile, (0, 0))
        tile = canvas
    cache_dir = Path(root) / "outputs" / "tiles" / revision.replace("/", "_")
    cache_path = cache_dir / f"{int(z)}_{int(x)}_{int(y)}.jpg"
    if cache_path.is_file():
        data = cache_path.read_bytes()
    else:
        buf = io.BytesIO()
        tile.save(buf, "JPEG", quality=TILE_JPEG_QUALITY, optimize=True)
        data = buf.getvalue()
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = _unique_tmp(cache_path)
        try:
            tmp.write_bytes(data)
            publish_tmp(tmp, cache_path)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
        _drop_stale_tile_dirs(Path(root) / "outputs" / "tiles", keep=cache_dir.name)
    return data, tile_etag(revision, z, x, y), revision


def _drop_stale_tile_dirs(folder: Path, keep: str) -> None:
    if not folder.is_dir():
        return
    for child in folder.iterdir():
        if child.is_dir() and child.name != keep:
            for item in child.glob("*"):
                try:
                    item.unlink()
                except OSError:
                    pass
            try:
                child.rmdir()
            except OSError:
                pass


def ensure_fast_preview_file(root: Path) -> Path | None:
    """Return the fast preview path, generating it from preview.png when an old stack lacks one."""
    root = Path(root)
    dest = root / "outputs" / FAST_PREVIEW_NAME
    png = root / "outputs" / "preview.png"
    if dest.is_file() and (not png.is_file() or dest.stat().st_mtime_ns >= png.stat().st_mtime_ns):
        return dest
    if png.is_file():
        try:
            return write_fast_preview_from_png(png, dest)
        except (OSError, ValueError):
            if dest.is_file():
                return dest
            return None
    return dest if dest.is_file() else None
