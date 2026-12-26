"""Running full-resolution accumulator for a live party.

Each accepted sub is folded in once, in row bands, so a 26 MP colour frame is not
held as several full copies. CUDA does the band arithmetic when the stack backend
resolves to CUDA (the same selection the WSL stack uses). The preview is published
separately. master.fits, the 16-bit PNG and the TIFF wait for an explicit publish.
"""

from __future__ import annotations
from .atomic_io import atomic_replace

import json
import threading
from pathlib import Path

import numpy as np

_fold_guard = threading.Lock()
_fold_locks: dict[tuple[str, str], threading.Lock] = {}

BAND = 128


def array_backend():
    """('cuda', cupy) when CUDA is the selected backend, else ('cpu', None)."""
    from .gpu import accelerator

    kind, mods = accelerator()
    if kind == "cuda" and mods:
        return "cuda", mods[0]
    return "cpu", None


def _meta_path(folder: Path, channel: str) -> Path:
    return folder / f"live-acc-{channel}.json"


def _map_path(folder: Path, channel: str, kind: str) -> Path:
    return folder / f"live-acc-{channel}.{kind}"


def _read_meta(folder: Path, channel: str) -> dict | None:
    path = _meta_path(folder, channel)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("ids"), list):
        return None
    return data


def _write_meta(folder: Path, channel: str, shape: tuple, ids: list[str]) -> None:
    payload = {"ids": ids, "shape": [int(n) for n in shape]}
    path = _meta_path(folder, channel)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    atomic_replace(tmp, path)


def _open_maps(folder: Path, channel: str, shape: tuple, *, create: bool):
    s_path = _map_path(folder, channel, "s")
    w_path = _map_path(folder, channel, "w")
    nbytes = int(np.prod(shape, dtype=np.int64)) * 4
    if create:
        for path in (s_path, w_path):
            with open(path, "wb") as handle:
                handle.truncate(nbytes)
    sums = np.memmap(s_path, dtype=np.float32, mode="r+", shape=shape)
    weights = np.memmap(w_path, dtype=np.float32, mode="r+", shape=shape)
    if create:
        sums[:] = 0
        weights[:] = 0
        sums.flush()
        weights.flush()
    return sums, weights


def _add_band(sums, weights, pixels: np.ndarray, weight: float, xp) -> None:
    """Fold one row band. ``xp`` is cupy when CUDA is selected, else None.

    The multiply runs on the device. The finite mask stays on the host so a band
    of NaNs does not need a second device copy.
    """
    pixels = np.ascontiguousarray(pixels, dtype=np.float32)
    valid = np.isfinite(pixels)
    if xp is None:
        weighted = np.zeros_like(pixels)
        np.multiply(pixels, np.float32(weight), out=weighted, where=valid)
    else:
        weighted = np.asarray(xp.asnumpy(xp.asarray(pixels) * xp.float32(weight)), dtype=np.float32)
        weighted = np.where(valid, weighted, np.float32(0))
    sums += weighted
    np.add(weights, np.float32(weight), out=weights, where=valid)


def fold_frame(folder: Path, channel: str, sid: str, frame: np.ndarray, weight: float) -> str:
    """Add ``sid`` once. Returns 'kept' when it was already folded, else 'added'."""
    key = (str(folder), channel)
    with _fold_guard:
        lock = _fold_locks.setdefault(key, threading.Lock())
    with lock:
        return _fold_frame(folder, channel, sid, frame, weight)


def _fold_frame(folder: Path, channel: str, sid: str, frame: np.ndarray, weight: float) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    shape = tuple(int(n) for n in frame.shape)
    meta = _read_meta(folder, channel)
    ids = [str(item) for item in (meta or {}).get("ids") or []]
    if sid in ids and meta and meta.get("shape") == list(shape):
        return "kept"
    create = meta is None or meta.get("shape") != list(shape) or not _map_path(folder, channel, "s").exists()
    if create:
        ids = []
    sums, weights = _open_maps(folder, channel, shape, create=create)
    _kind, xp = array_backend()
    height = shape[0]
    try:
        for start in range(0, height, BAND):
            stop = min(height, start + BAND)
            _add_band(sums[start:stop], weights[start:stop], frame[start:stop], float(weight), xp)
        sums.flush()
        weights.flush()
    finally:
        del sums
        del weights
    if sid not in ids:
        ids.append(sid)
    _write_meta(folder, channel, shape, ids)
    return "added"


def accumulated_ids(folder: Path, channel: str) -> list[str]:
    meta = _read_meta(folder, channel)
    if not meta:
        return []
    return [str(item) for item in meta["ids"]]


def mean_image(folder: Path, channel: str) -> np.ndarray | None:
    """The running mean, or None when this channel has not been folded."""
    meta = _read_meta(folder, channel)
    if not meta:
        return None
    shape = tuple(meta["shape"])
    if not _map_path(folder, channel, "s").exists():
        return None
    sums, weights = _open_maps(folder, channel, shape, create=False)
    out = np.empty(shape, dtype=np.float32)
    try:
        height = shape[0]
        for start in range(0, height, BAND):
            stop = min(height, start + BAND)
            wb = np.asarray(weights[start:stop])
            with np.errstate(all="ignore"):
                band = np.asarray(sums[start:stop]) / wb
            band = np.where(wb > 0, band, np.nan).astype(np.float32)
            out[start:stop] = band
    finally:
        del sums
        del weights
    return out


def publish_deferred_masters(party_id: int) -> int:
    """Write the full master for each live party stack. Called when the night ends."""
    from app.engine.session import StackSession
    from app.engine_routes import _ID, stacks_root

    root = stacks_root()
    if not root.exists():
        return 0
    written = 0
    for folder in sorted(root.iterdir()):
        if not folder.is_dir() or not _ID.match(folder.name):
            continue
        try:
            stack = StackSession(folder)
        except Exception:
            continue
        if stack.m.get("party_id") != party_id or not stack._defer_full_products():
            continue
        if not stack.accepted_ids():
            continue
        stack.integrate()
        written += 1
    return written
