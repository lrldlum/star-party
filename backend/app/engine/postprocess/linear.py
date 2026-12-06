"""Read a copy of the live linear stack. The npz on disk is not opened for write."""

from __future__ import annotations

import ast
import json
import zipfile
from pathlib import Path

import numpy as np

_CHUNK_ROWS = 32


def load_linear_copy(root: Path) -> np.ndarray | None:
    """Mean of ``cache/live_running.npz``, as a new float32 array.

    The sums on disk are float64. Each array is streamed from the zip and
    converted to float32 in row chunks, then divided in place, so a 26 MP
    colour stack never holds a full float64 copy. Returns None when the
    running stack is not there. Does not read or write ``master_linear.npy``.
    """
    path = Path(root) / "cache" / "live_running.npz"
    if not path.is_file():
        return None
    with zipfile.ZipFile(path) as zf:
        weight = _read_npy_float32(zf, "sum_w.npy")
        total = _read_npy_float32(zf, "sum_wx.npy")
    if weight.shape != total.shape:
        raise ValueError("running stack sum_w and sum_wx have different shapes")
    height = int(total.shape[0])
    for y0 in range(0, height, _CHUNK_ROWS):
        y1 = min(height, y0 + _CHUNK_ROWS)
        strip = total[y0:y1]
        w = weight[y0:y1]
        np.divide(strip, w, out=strip, where=w > 0)
        bad = ~np.isfinite(strip) | (w <= 0)
        if bad.any():
            strip[bad] = np.nan
    return total


def _read_npy_float32(zf: zipfile.ZipFile, name: str) -> np.ndarray:
    """Stream one ``.npy`` member into a float32 array, a few rows at a time."""
    with zf.open(name) as raw:
        magic = raw.read(6)
        if magic != b"\x93NUMPY":
            raise ValueError(f"{name} is not an npy array")
        major, _minor = raw.read(2)
        if major == 1:
            header_len = int.from_bytes(raw.read(2), "little")
        else:
            header_len = int.from_bytes(raw.read(4), "little")
        header = ast.literal_eval(raw.read(header_len).decode("latin1").strip())
        shape = tuple(int(n) for n in header["shape"])
        dtype = np.dtype(header["descr"])
        if header.get("fortran_order"):
            count = int(np.prod(shape, dtype=np.int64))
            data = np.frombuffer(raw.read(count * dtype.itemsize), dtype=dtype)
            return np.asarray(data.reshape(shape, order="F"), dtype=np.float32)
        out = np.empty(shape, dtype=np.float32)
        if not shape:
            return out
        row_items = int(np.prod(shape[1:], dtype=np.int64))
        row_bytes = row_items * int(dtype.itemsize)
        rows = int(shape[0])
        for y0 in range(0, rows, _CHUNK_ROWS):
            n = min(_CHUNK_ROWS, rows - y0)
            buf = raw.read(n * row_bytes)
            block = np.frombuffer(buf, dtype=dtype)
            out[y0:y0 + n] = block.reshape((n, *shape[1:]))
        return out


def accepted_count(root: Path) -> int:
    path = Path(root) / "manifest.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    subs = manifest.get("subs") or {}
    if not isinstance(subs, dict):
        return 0
    return sum(1 for row in subs.values() if isinstance(row, dict) and row.get("status") == "accepted")
