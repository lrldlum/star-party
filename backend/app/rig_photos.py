"""Rig photos = member avatars (rig-avatars SPEC 1.3).

Upload -> sniff type (JPEG / PNG / WebP) -> decode with a pixel cap -> apply EXIF orientation -> re-encode from
pixels only (no EXIF, GPS, XMP, ICC, comments survive) -> centre square -> 512² / 192² / 96² JPEG q85, the 96² copy
with a +0.3 EV / +12 % contrast lift so dark night-sky photos stay readable at 20-36 pt -> blurhash (4x4) of the
96² copy. Stored in object storage as ``rig_photos/{user}/{rig}/{hash}_{size}.jpg`` (hash = sha256 of the 512²
JPEG) and served immutable with the hash in the URL.

Only users' own uploads become avatars. Nothing here seeds or ships a default photo: a rig without a photo has
``photo = None`` and the app draws the generated fallback badge (SPEC 1.4).
"""

from __future__ import annotations

import hashlib
import io
import math
import re
import threading
import time

import numpy as np
from PIL import Image, ImageOps

SIZES = (512, 192, 96)
MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 40_000_000
UPLOADS_PER_HOUR = 10
QUALITY = 85
LIFT_EV = 0.3
LIFT_CONTRAST = 0.12
KEY_RE = re.compile(r"^(?P<hash>[a-f0-9]{64})_(?P<size>512|192|96)\.jpg$")


class PhotoError(ValueError):
    def __init__(self, message: str, code: int = 422):
        super().__init__(message)
        self.code = code


def sniff(data: bytes) -> str | None:
    """The real image type from magic bytes (the client's content-type and file name are not trusted)."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftyphevc", b"ftypmsf1"):
        return "heic"
    return None


def _decode(data: bytes) -> Image.Image:
    if len(data) > MAX_BYTES:
        raise PhotoError(f"Photo is too large (max {MAX_BYTES // (1024 * 1024)} MB)", 413)
    kind = sniff(data)
    if kind == "heic":
        raise PhotoError("HEIC photos aren't supported; the app sends JPEG", 415)
    if kind is None:
        raise PhotoError("Not a JPEG, PNG or WebP image", 415)
    try:
        with Image.open(io.BytesIO(data)) as probe:
            w, h = probe.size
            if w * h > MAX_PIXELS:
                raise PhotoError(f"Photo has too many pixels ({w}x{h}, max {MAX_PIXELS // 1_000_000} MP)", 413)
            img = probe
            img.load()
            img = ImageOps.exif_transpose(img)  # apply orientation before the metadata is dropped
    except PhotoError:
        raise
    except Image.DecompressionBombError:
        raise PhotoError("Photo has too many pixels", 413)
    except Exception:
        raise PhotoError("Couldn't read this image", 415)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (14, 23, 36))  # card base, for transparent PNGs
        bg.paste(img, mask=img.split()[-1])
        img = bg
    return img.convert("RGB")


def _square(img: Image.Image) -> Image.Image:
    w, h = img.size
    s = min(w, h)
    left, top = (w - s) // 2, (h - s) // 2
    return img.crop((left, top, left + s, top + s))


def _srgb_to_linear(v: np.ndarray) -> np.ndarray:
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def _linear_to_srgb(v: np.ndarray) -> np.ndarray:
    v = np.clip(v, 0, 1)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * np.power(v, 1 / 2.4) - 0.055)


def lift(img: Image.Image, ev: float = LIFT_EV, contrast: float = LIFT_CONTRAST) -> Image.Image:
    """+ev exposure (in linear light) then +contrast around the lifted image's own mean (in sRGB). Pivoting at the
    mean, not mid-grey, keeps the lift on dark night-sky photos (a mid-grey pivot pushes their shadows back down)."""
    a = np.asarray(img, dtype=np.float32) / 255.0
    a = _linear_to_srgb(_srgb_to_linear(a) * (2.0 ** ev))
    pivot = float(a.mean())
    a = np.clip((a - pivot) * (1.0 + contrast) + pivot, 0, 1)
    return Image.fromarray((a * 255 + 0.5).astype(np.uint8), "RGB")


def _jpeg(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    # No exif=, no icc_profile=, no comment: a fresh file from pixels only.
    img.save(buf, "JPEG", quality=QUALITY, optimize=True, progressive=True)
    return buf.getvalue()


# ---------------------------------------------------------------- blurhash (published algorithm, woltapp/blurhash)
_B83 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz#$%*+,-.:;=?@[]^_{|}~"


def _b83(value: int, length: int) -> str:
    return "".join(_B83[(value // (83 ** (length - i - 1))) % 83] for i in range(length))


def _sign_pow(v: float, e: float) -> float:
    return math.copysign(abs(v) ** e, v)


def blurhash(img: Image.Image, cx: int = 4, cy: int = 4) -> str:
    a = _srgb_to_linear(np.asarray(img.convert("RGB"), dtype=np.float64) / 255.0)
    h, w = a.shape[:2]
    xs = np.arange(w)
    ys = np.arange(h)
    factors = []
    for j in range(cy):
        for i in range(cx):
            norm = 1.0 if i == 0 and j == 0 else 2.0
            basis = np.outer(np.cos(math.pi * j * ys / h), np.cos(math.pi * i * xs / w))
            factors.append(norm * (basis[..., None] * a).sum(axis=(0, 1)) / (w * h))
    dc, ac = factors[0], factors[1:]
    out = _b83((cx - 1) + (cy - 1) * 9, 1)
    if ac:
        actual_max = max(float(np.max(np.abs(f))) for f in ac)
        qmax = int(max(0, min(82, math.floor(actual_max * 166 - 0.5))))
        max_value = (qmax + 1) / 166
        out += _b83(qmax, 1)
    else:
        max_value = 1.0
        out += _b83(0, 1)
    rgb = [int(round(float(_linear_to_srgb(np.array(c))) * 255)) for c in dc]
    out += _b83((rgb[0] << 16) + (rgb[1] << 8) + rgb[2], 4)
    for f in ac:
        q = [int(max(0, min(18, math.floor(_sign_pow(float(c) / max_value, 0.5) * 9 + 9.5)))) for c in f]
        out += _b83(q[0] * 19 * 19 + q[1] * 19 + q[2], 2)
    return out


def blurhash_decode_dc(h: str) -> tuple[int, int, int]:
    """Average colour encoded in a blurhash (tests / sanity checks)."""
    v = 0
    for ch in h[2:6]:
        v = v * 83 + _B83.index(ch)
    return (v >> 16) & 255, (v >> 8) & 255, v & 255


# ---------------------------------------------------------------- processing + storage
def process(data: bytes) -> dict:
    """Bytes in -> {hash, blurhash, files: {512: jpeg, 192: jpeg, 96: jpeg}}. Raises PhotoError."""
    img = _square(_decode(data))
    files = {}
    for size in SIZES:
        im = img.resize((size, size), Image.LANCZOS) if img.size[0] != size else img.copy()
        if size == 96:
            im = lift(im)
        files[size] = _jpeg(im)
    digest = hashlib.sha256(files[512]).hexdigest()
    with Image.open(io.BytesIO(files[96])) as small:
        bh = blurhash(small.convert("RGB").resize((32, 32), Image.BILINEAR))
    return {"hash": digest, "blurhash": bh, "files": files}


def key_prefix(user_id: int, rig_id: int, digest: str) -> str:
    return f"rig_photos/{int(user_id)}/{int(rig_id)}/{digest}"


def object_key(prefix: str, size: int) -> str:
    return f"{prefix}_{int(size)}.jpg"


def urls(user_id: int, rig_id: int, digest: str | None) -> dict | None:
    if not digest:
        return None
    return {str(s): f"/api/rig-photos/{int(user_id)}/{int(rig_id)}/{digest}_{s}.jpg" for s in sizes_small_first()}


def sizes_small_first() -> tuple[int, ...]:
    return tuple(sorted(SIZES))


class Store:
    """Object storage for photos (MinIO via storage.py). Tests swap ``STORE`` for an in-memory dict."""

    def put(self, key: str, data: bytes) -> None:
        from .storage import put_bytes
        put_bytes(key, data, "image/jpeg")

    def get(self, key: str) -> bytes:
        from .storage import get_bytes
        return get_bytes(key)

    def delete(self, key: str) -> None:
        from .storage import delete_key
        delete_key(key)

    def delete_prefix(self, prefix: str) -> int:
        from .config import get_settings
        from .storage import client
        c, bucket, n = client(), get_settings().s3_bucket, 0
        token = None
        while True:
            kw = {"Bucket": bucket, "Prefix": prefix, **({"ContinuationToken": token} if token else {})}
            page = c.list_objects_v2(**kw)
            for o in page.get("Contents") or []:
                c.delete_object(Bucket=bucket, Key=o["Key"])
                n += 1
            if not page.get("IsTruncated"):
                return n
            token = page.get("NextContinuationToken")


class MemoryStore(Store):
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put(self, key, data):
        self.objects[key] = bytes(data)

    def get(self, key):
        if key not in self.objects:
            raise KeyError(key)
        return self.objects[key]

    def delete(self, key):
        self.objects.pop(key, None)

    def delete_prefix(self, prefix):
        gone = [k for k in self.objects if k.startswith(prefix)]
        for k in gone:
            del self.objects[k]
        return len(gone)


STORE: Store = Store()


def save(user_id: int, rig_id: int, processed: dict) -> str:
    prefix = key_prefix(user_id, rig_id, processed["hash"])
    for size, data in processed["files"].items():
        STORE.put(object_key(prefix, size), data)
    return prefix


def delete(prefix: str | None) -> None:
    if not prefix:
        return
    for size in SIZES:
        try:
            STORE.delete(object_key(prefix, size))
        except Exception:
            pass


# ---------------------------------------------------------------- per-user rate limit (in process)
_rate: dict[int, list[float]] = {}
_rate_lock = threading.Lock()


def check_rate(user_id: int, now: float | None = None, limit: int = UPLOADS_PER_HOUR) -> None:
    now = time.time() if now is None else now
    with _rate_lock:
        hits = [t for t in _rate.get(user_id, []) if now - t < 3600]
        if len(hits) >= limit:
            raise PhotoError(f"Up to {limit} photo uploads an hour; try again later", 429)
        hits.append(now)
        _rate[user_id] = hits


def reset_rate() -> None:
    with _rate_lock:
        _rate.clear()
