"""QA 42aad06 cache-write gap: session.py still did in-place np.save for cache/{sid}.npy and
reference_lum.npy, and readers mmap them (session._frames, _small_cache, enhance_routes). A crash
mid-write could leave a truncated file and SIGBUS the next mmap, same as the master_linear.npy bug.

Both writes (and the small preview caches that also have mmap readers) now go through write_npy_atomic.
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from app import engine_routes
from app.engine.outputs import load_master_npy, npy_complete, write_npy_atomic
from app.engine.session import StackSession

from test_member_masters import H, _up, client  # noqa: F401
from engine_helpers import justin_rig, write_lights


def _guard_inplace_save(monkeypatch):
    real = np.save

    def guarded(file, arr, *a, **k):
        name = Path(file if not hasattr(file, "write") else (getattr(file, "name", None) or ""))
        n = name.name
        if n == "reference_lum.npy" or (
            name.parent.name == "cache" and n.endswith(".npy") and ".tmp." not in n and not n.startswith(".")
        ):
            raise AssertionError(f"in-place np.save of mmap-read path {name}")
        return real(file, arr, *a, **k)

    monkeypatch.setattr(np, "save", guarded)
    monkeypatch.setattr("app.engine.session.np.save", guarded)
    monkeypatch.setattr("app.engine.outputs.np.save", guarded)
    return guarded


def test_ingest_writes_cache_and_reference_lum_via_write_npy_atomic(client, tmp_path, monkeypatch):
    seen: list[str] = []
    real = write_npy_atomic

    def wrap(path, arr, *a, **k):
        seen.append(Path(path).name)
        return real(path, arr, *a, **k)

    monkeypatch.setattr("app.engine.session.write_npy_atomic", wrap)
    _guard_inplace_save(monkeypatch)

    sid = client.post("/api/stacks", json={"name": "M42"}, headers=H("justin")).json()["id"]
    lights = write_lights(tmp_path / "j", justin_rig(), 1)
    _up(client, sid, "justin", lights[0])
    engine_routes.wait_integrations()

    assert "reference_lum.npy" in seen, seen
    cache_names = [n for n in seen if n.endswith(".npy") and n not in {"reference_lum.npy"} and "master" not in n]
    assert cache_names, seen
    root = engine_routes.stacks_root() / sid
    assert (root / "reference_lum.npy").is_file()
    caches = [p for p in (root / "cache").glob("*.npy") if ".small" not in p.name]
    assert caches
    for p in caches + [root / "reference_lum.npy"]:
        assert npy_complete(p)
        assert load_master_npy(p) is not None


def test_crash_mid_cache_or_reference_lum_write_leaves_previous_intact(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    dests = [cache / "sub1.npy", tmp_path / "reference_lum.npy"]
    previous = {}
    for dest in dests:
        write_npy_atomic(dest, np.arange(64, dtype=np.float32))
        previous[dest] = dest.read_bytes()

    real_replace = os.replace

    def crash_replace(src, dst, *a, **k):
        if Path(dst) in dests:
            raise OSError("simulated crash before replace")
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", crash_replace)
    monkeypatch.setattr("app.engine.outputs.os.replace", crash_replace)
    for dest in dests:
        with pytest.raises(OSError, match="simulated crash before replace"):
            write_npy_atomic(dest, np.ones(64, dtype=np.float32))
        assert dest.read_bytes() == previous[dest]
        assert npy_complete(dest)
        assert load_master_npy(dest) is not None
