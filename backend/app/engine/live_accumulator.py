"""Running full-resolution accumulator for a live party.

Each accepted sub is folded in once. The weighted sum, weight sum, and optional
sum of squares stay resident in RAM (CPU) or on the GPU (CUDA / MPS / Metal)
so sub #250 costs the same as sub #5. Checkpoints are published with
``atomic_replace`` so a restart reloads the stack without re-reading prior subs.
The preview is published separately. master.fits, the 16-bit PNG and the TIFF
wait for an explicit publish.
"""

from __future__ import annotations

from .atomic_io import atomic_replace

import json
import logging
import os
import threading
import time
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

_fold_guard = threading.Lock()
_fold_locks: dict[tuple[str, str], threading.Lock] = {}
_resident_guard = threading.Lock()
_resident: dict[tuple[str, str], "ResidentAcc"] = {}

BAND = 128
CHECKPOINT_VERSION = 2


def array_backend():
    """('cuda'|'mps'|'metal', module) when that backend is selected, else ('cpu', None)."""
    from .gpu import accelerator

    kind, mods = accelerator()
    if kind == "cuda" and mods:
        return "cuda", mods[0]
    if kind == "mps" and mods:
        return "mps", mods[0]
    if kind == "metal" and mods:
        return "metal", mods[0]
    return "cpu", None


def _meta_path(folder: Path, channel: str) -> Path:
    return folder / f"live-acc-{channel}.json"


def _map_path(folder: Path, channel: str, kind: str) -> Path:
    return folder / f"live-acc-{channel}.{kind}"


def _npy_path(folder: Path, channel: str, kind: str) -> Path:
    return folder / f"live-acc-{channel}.{kind}.npy"


def _read_meta(folder: Path, channel: str) -> dict | None:
    path = _meta_path(folder, channel)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("ids"), list):
        return None
    return data


def _write_npy_atomic(path: Path, array: np.ndarray) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as handle:
        np.save(handle, np.ascontiguousarray(array, dtype=np.float32))
        handle.flush()
        os.fsync(handle.fileno())
    atomic_replace(tmp, path)


def _write_meta(folder: Path, channel: str, shape: tuple, ids: list[str], *, count: int) -> None:
    payload = {
        "ids": ids,
        "shape": [int(n) for n in shape],
        "count": int(count),
        "version": CHECKPOINT_VERSION,
        "checkpoint": "npy",
    }
    path = _meta_path(folder, channel)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    atomic_replace(tmp, path)


def _load_array(folder: Path, channel: str, kind: str, shape: tuple) -> np.ndarray | None:
    npy = _npy_path(folder, channel, kind)
    if npy.exists():
        arr = np.load(npy)
        if tuple(arr.shape) == tuple(shape):
            return np.asarray(arr, dtype=np.float32)
    raw = _map_path(folder, channel, kind)
    if raw.exists():
        nbytes = int(np.prod(shape, dtype=np.int64)) * 4
        if raw.stat().st_size == nbytes:
            mapped = np.memmap(raw, dtype=np.float32, mode="r", shape=shape)
            try:
                return np.array(mapped, dtype=np.float32, copy=True)
            finally:
                del mapped
    return None


def _to_host(array, kind: str) -> np.ndarray:
    if kind == "cuda":
        return np.asarray(array.get(), dtype=np.float32)
    if kind == "mps":
        if hasattr(array, "detach"):
            return np.asarray(array.detach().cpu().numpy(), dtype=np.float32)
        return np.asarray(array, dtype=np.float32)
    if kind == "metal":
        return np.asarray(array, dtype=np.float32)
    return np.asarray(array, dtype=np.float32)


def _zeros(shape: tuple, kind: str, xp):
    if kind == "cuda":
        return xp.zeros(shape, dtype=xp.float32)
    if kind == "mps":
        torch = xp
        if getattr(torch, "FAKE", False):
            return np.zeros(shape, dtype=np.float32)
        return torch.zeros(shape, dtype=torch.float32, device="mps")
    if kind == "metal":
        return xp.zeros(shape, dtype=xp.float32)
    return np.zeros(shape, dtype=np.float32)


def _upload(frame: np.ndarray, kind: str, xp):
    host = np.ascontiguousarray(frame, dtype=np.float32)
    if kind == "cuda":
        return xp.asarray(host)
    if kind == "mps":
        torch = xp
        if getattr(torch, "FAKE", False):
            return host
        return torch.as_tensor(host, device="mps")
    if kind == "metal":
        return xp.array(host)
    return host


class ResidentAcc:
    """One channel's running sums, kept in process memory or on the GPU."""

    def __init__(self, folder: Path, channel: str, shape: tuple, kind: str, xp):
        self.folder = Path(folder)
        self.channel = channel
        self.shape = tuple(int(n) for n in shape)
        self.kind = kind
        self.xp = xp
        self.ids: list[str] = []
        self.sums = _zeros(self.shape, kind, xp)
        self.weights = _zeros(self.shape, kind, xp)
        self.sumsq = _zeros(self.shape, kind, xp)
        self.count = 0

    def fold(self, frame: np.ndarray, weight: float) -> None:
        pixels = _upload(frame, self.kind, self.xp)
        w = float(weight)
        if self.kind == "cuda":
            xp = self.xp
            valid = xp.isfinite(pixels)
            weighted = xp.where(valid, pixels * xp.float32(w), xp.float32(0))
            self.sums += weighted
            self.weights += xp.where(valid, xp.float32(w), xp.float32(0))
            self.sumsq += xp.where(valid, pixels * pixels * xp.float32(w), xp.float32(0))
        elif self.kind == "mps" and not getattr(self.xp, "FAKE", False):
            torch = self.xp
            valid = torch.isfinite(pixels)
            zero = torch.zeros((), dtype=torch.float32, device=pixels.device)
            ww = torch.tensor(w, dtype=torch.float32, device=pixels.device)
            self.sums += torch.where(valid, pixels * ww, zero)
            self.weights += torch.where(valid, ww, zero)
            self.sumsq += torch.where(valid, pixels * pixels * ww, zero)
        elif self.kind == "metal":
            mx = self.xp
            valid = mx.isfinite(pixels)
            weighted = mx.where(valid, pixels * mx.float32(w), mx.float32(0))
            self.sums = self.sums + weighted
            self.weights = self.weights + mx.where(valid, mx.float32(w), mx.float32(0))
            self.sumsq = self.sumsq + mx.where(valid, pixels * pixels * mx.float32(w), mx.float32(0))
            if hasattr(mx, "eval"):
                mx.eval(self.sums, self.weights, self.sumsq)
        else:
            valid = np.isfinite(pixels)
            weighted = np.zeros_like(pixels)
            np.multiply(pixels, np.float32(w), out=weighted, where=valid)
            self.sums += weighted
            np.add(self.weights, np.float32(w), out=self.weights, where=valid)
            sq = np.zeros_like(pixels)
            np.multiply(pixels * pixels, np.float32(w), out=sq, where=valid)
            self.sumsq += sq
        self.count += 1

    def host_arrays(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        return (
            _to_host(self.sums, self.kind),
            _to_host(self.weights, self.kind),
            _to_host(self.sumsq, self.kind),
        )

    def mean(self) -> np.ndarray:
        sums, weights, _ = self.host_arrays()
        out = np.empty(self.shape, dtype=np.float32)
        height = self.shape[0]
        for start in range(0, height, BAND):
            stop = min(height, start + BAND)
            wb = weights[start:stop]
            with np.errstate(all="ignore"):
                band = sums[start:stop] / wb
            out[start:stop] = np.where(wb > 0, band, np.nan).astype(np.float32)
        return out

    def checkpoint(self) -> None:
        sums, weights, sumsq = self.host_arrays()
        _write_npy_atomic(_npy_path(self.folder, self.channel, "s"), sums)
        _write_npy_atomic(_npy_path(self.folder, self.channel, "w"), weights)
        _write_npy_atomic(_npy_path(self.folder, self.channel, "xx"), sumsq)
        # Keep the legacy raw maps in sync so older readers still see the stack.
        for kind, array in (("s", sums), ("w", weights)):
            raw = _map_path(self.folder, self.channel, kind)
            tmp = raw.with_name(raw.name + ".tmp")
            with open(tmp, "wb") as handle:
                handle.write(np.ascontiguousarray(array, dtype=np.float32).tobytes())
                handle.flush()
                os.fsync(handle.fileno())
            atomic_replace(tmp, raw)
        _write_meta(self.folder, self.channel, self.shape, list(self.ids), count=self.count)


def drop_resident(folder: Path | str | None = None, channel: str | None = None) -> None:
    """Forget in-memory / GPU state so the next fold reloads the checkpoint."""
    with _resident_guard:
        if folder is None:
            _resident.clear()
            return
        root = str(Path(folder))
        for key in [k for k in _resident if k[0] == root and (channel is None or k[1] == channel)]:
            _resident.pop(key, None)


def invalidate(folder: Path | str, channel: str | None = None) -> None:
    """Drop resident state and checkpoint files after a rebase or calibration rebuild."""
    folder = Path(folder)
    drop_resident(folder, channel)
    channels = [channel] if channel else []
    if not channels:
        channels = sorted({
            p.name[len("live-acc-"):-len(".json")]
            for p in folder.glob("live-acc-*.json")
        })
    for ch in channels:
        for path in (
            _meta_path(folder, ch),
            _map_path(folder, ch, "s"),
            _map_path(folder, ch, "w"),
            _npy_path(folder, ch, "s"),
            _npy_path(folder, ch, "w"),
            _npy_path(folder, ch, "xx"),
        ):
            path.unlink(missing_ok=True)


def _restore(folder: Path, channel: str, shape: tuple, kind: str, xp) -> ResidentAcc:
    acc = ResidentAcc(folder, channel, shape, kind, xp)
    meta = _read_meta(folder, channel)
    if not meta or meta.get("shape") != list(shape):
        return acc
    sums = _load_array(folder, channel, "s", shape)
    weights = _load_array(folder, channel, "w", shape)
    sumsq = _load_array(folder, channel, "xx", shape)
    if sums is None or weights is None:
        return acc
    if kind == "cpu":
        acc.sums = sums
        acc.weights = weights
        acc.sumsq = sumsq if sumsq is not None else np.zeros(shape, dtype=np.float32)
    else:
        acc.sums = _upload(sums, kind, xp)
        acc.weights = _upload(weights, kind, xp)
        acc.sumsq = _upload(sumsq if sumsq is not None else np.zeros(shape, np.float32), kind, xp)
    acc.ids = [str(item) for item in meta["ids"]]
    acc.count = int(meta.get("count") or len(acc.ids))
    return acc


def _get_resident(folder: Path, channel: str, shape: tuple, *, create: bool) -> ResidentAcc:
    key = (str(folder), channel)
    kind, xp = array_backend()
    with _resident_guard:
        acc = _resident.get(key)
        if acc is not None and acc.shape == tuple(shape) and acc.kind == kind:
            return acc
        acc = _restore(folder, channel, shape, kind, xp)
        if create and not acc.ids and acc.count == 0:
            acc = ResidentAcc(folder, channel, shape, kind, xp)
        _resident[key] = acc
        return acc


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
    t0 = time.perf_counter()
    acc = _get_resident(folder, channel, shape, create=True)
    if acc.shape != shape:
        drop_resident(folder, channel)
        acc = _get_resident(folder, channel, shape, create=True)
    if sid in acc.ids:
        return "kept"
    acc.fold(frame, float(weight))
    acc.ids.append(sid)
    acc.checkpoint()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    log.info(
        "live-acc fold channel=%s sid=%s subs=%d accumulate_ms=%.2f backend=%s",
        channel, sid, len(acc.ids), elapsed_ms, acc.kind,
    )
    return "added"


def accumulated_ids(folder: Path, channel: str) -> list[str]:
    key = (str(folder), channel)
    with _resident_guard:
        acc = _resident.get(key)
        if acc is not None:
            return list(acc.ids)
    meta = _read_meta(folder, channel)
    if not meta:
        return []
    return [str(item) for item in meta["ids"]]


def mean_image(folder: Path, channel: str) -> np.ndarray | None:
    """The running mean, or None when this channel has not been folded."""
    meta = _read_meta(folder, channel)
    key = (str(folder), channel)
    with _resident_guard:
        acc = _resident.get(key)
    if acc is not None:
        return acc.mean()
    if not meta:
        return None
    shape = tuple(meta["shape"])
    kind, xp = array_backend()
    restored = _restore(folder, channel, shape, kind, xp)
    if not restored.ids and restored.count == 0:
        if _load_array(folder, channel, "s", shape) is None:
            return None
    return restored.mean()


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
