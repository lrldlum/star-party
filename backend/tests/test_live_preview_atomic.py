"""Regression tests for concurrent live/preview.jpg & write_jpeg atomicity.

Previously live_preview() wrote to a shared .tmp.jpg and returned Starlette's FileResponse(out),
causing h11 LocalProtocolError ("Too much data for declared Content-Length") and cloudflared
"unexpected EOF" whenever two requests or a sub update raced.
"""
from __future__ import annotations

import asyncio
import io
import os
import threading
import time

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.engine.outputs import write_jpeg, write_preview_png
from app.engine_routes import _snapshot_file_response, live_preview_token, router, stacks_root


def test_live_preview_concurrent_updates_never_mismatch_content_length(tmp_path, monkeypatch):
    monkeypatch.setenv("STACK_DATA_DIR", str(tmp_path))
    stack_id = "abcd1234ef56"
    out_dir = stacks_root() / stack_id / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)

    rng = np.random.default_rng(7)
    write_preview_png(out_dir / "preview.png", rng.random((120, 160, 3), dtype=np.float32))

    mini = FastAPI()
    mini.include_router(router)
    token = live_preview_token(stack_id)
    stop = threading.Event()
    errors: list[str] = []
    ok_count = [0]
    count_lock = threading.Lock()

    def writer():
        sizes = [(64, 64), (480, 360), (96, 96), (640, 480)]
        i = 0
        while not stop.is_set():
            h, w = sizes[i % len(sizes)]
            arr = rng.random((h, w, 3), dtype=np.float32)
            write_preview_png(out_dir / "preview.png", arr)
            st = (out_dir / "preview.png").stat()
            os.utime(out_dir / "preview.png", ns=(st.st_atime_ns, st.st_mtime_ns + (i + 1) * 1000))
            i += 1
            time.sleep(0.005)

    def reader(idx: int):
        try:
            with TestClient(mini) as client:
                for k in range(25):
                    r = client.get(f"/api/stacks/{stack_id}/live/preview.jpg?t={token}&v={idx * 100 + k}")
                    if r.status_code == 503:
                        continue
                    if r.status_code != 200:
                        errors.append(f"status {r.status_code}")
                        return
                    cl = int(r.headers["content-length"])
                    if cl != len(r.content):
                        errors.append(f"content-length mismatch: {cl} != {len(r.content)}")
                        return
                    with Image.open(io.BytesIO(r.content)) as im:
                        im.verify()
                    with count_lock:
                        ok_count[0] += 1
        except Exception as exc:
            errors.append(f"exc: {exc!r}")

    wt = threading.Thread(target=writer, daemon=True)
    wt.start()
    readers = [threading.Thread(target=reader, args=(i,)) for i in range(4)]
    for t in readers:
        t.start()
    for t in readers:
        t.join(timeout=30)
    stop.set()
    wt.join(timeout=5)

    assert not errors, f"concurrent preview failures: {errors}"
    assert ok_count[0] >= 80, f"expected >=80 verified 200 JPEG responses, got {ok_count[0]}"
    leftover_tmps = [p.name for p in out_dir.iterdir() if ".tmp" in p.name]
    assert not leftover_tmps, f"leftover temp files: {leftover_tmps}"


def test_write_jpeg_and_snapshot_file_response_atomic(tmp_path):
    rng = np.random.default_rng(42)
    jpg = tmp_path / "preview.jpg"
    write_jpeg(jpg, rng.random((64, 64, 3), dtype=np.float32))

    resp = _snapshot_file_response(jpg, "image/jpeg", {"Cache-Control": "no-cache"})
    declared = int(resp.headers["content-length"])
    write_jpeg(jpg, rng.random((480, 480, 3), dtype=np.float32))
    assert jpg.stat().st_size > declared

    async def _collect():
        chunks = []
        async for chunk in resp.body_iterator:
            chunks.append(chunk)
        return b"".join(chunks)

    body = asyncio.run(_collect())
    assert len(body) == declared
    with Image.open(io.BytesIO(body)) as im:
        assert im.size == (64, 64)
    assert not [p.name for p in tmp_path.iterdir() if ".tmp" in p.name]
