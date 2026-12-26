"""AI Enhance v1 server API (plans/ai_enhance_plan.md §5-7). Classical engine in engine/enhance.py.

  POST /api/stacks/{id}/enhance            {"size": "preview"|"full"}  members; 202 queued | 409 running | 503 memory
  GET  /api/stacks/{id}/enhance            state, step timings, metrics, image URLs
  GET  /api/stacks/{id}/enhance/{size}.jpg?t=   the result (token like the live preview)

Safety: runs in its own low-priority thread (nice +10), lights first (preempt: a waiting light aborts the run and it is
retried), never holds the stack lock (reads master_linear.npy via mmap, read-only), writes only outputs/enhanced/,
one full-resolution render at a time (shares the fullscreen-zoom lock) and only with >= 3 GB MemAvailable.
No automatic runs in v1 (auto mode waits for the v5 UI)."""
from __future__ import annotations

from .engine.atomic_io import read_json_retry
from .engine.atomic_io import atomic_replace

import json
import os
import shutil
import threading
from contextlib import nullcontext
import time
from pathlib import Path

import numpy as np
from .engine.outputs import load_master_npy
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .engine import heavy, preempt
from .engine_routes import (_FULL_LOCK, _ID, _light_pending, _notify_party, _should_yield, current_member,
                            live_preview_token, stacks_root, stopping)

router = APIRouter(prefix="/api/stacks", tags=["enhance"])

MIN_MEM_FULL = 3 * 1024 ** 3
KEEP_VERSIONS = 2
_jobs: dict[tuple[str, str], dict] = {}
_jobs_lock = threading.Lock()


class EnhanceBody(BaseModel):
    size: str = "preview"


def mem_available() -> int:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024
    except OSError:
        pass
    return 0


def _root(stack_id: str) -> Path:
    if not _ID.match(stack_id):
        raise HTTPException(404, "not found")
    root = stacks_root() / stack_id
    if not (root / "manifest.json").exists():
        raise HTTPException(404, "not found")
    return root


def _member(root: Path, who: dict) -> dict:
    m = read_json_retry(root / "manifest.json")
    if str(who["id"]) not in (m.get("members") or {}):
        raise HTTPException(403, "Only party members can enhance this stack.")
    return m


def _input(root: Path, m: dict, size: str) -> tuple[np.ndarray, int]:
    """The linear master (read-only mmap), or for the preview before any full integration, the mean of the accepted
    subs' preview-size registered caches."""
    version = int(m.get("version") or 0)
    master = root / "outputs" / "master_linear.npy"
    arr = load_master_npy(master)
    if arr is not None:
        return arr, version
    if size == "full":
        raise HTTPException(409, "No full-resolution master yet; try again after the stack integrates.")
    caches = sorted(root.glob("cache/*.small1200.npy"))
    acc = {sid for sid, s in (m.get("subs") or {}).items() if s.get("status") == "accepted"}
    caches = [p for p in caches if p.name.split(".")[0] in acc]
    if not caches:
        raise HTTPException(409, "No stacked subs yet.")
    acc_sum = None
    for p in caches:
        a = np.load(p, mmap_mode="r")
        acc_sum = np.array(a, np.float32) if acc_sum is None else acc_sum + a
    return acc_sum / len(caches), version


def _cleanup(out_root: Path) -> None:
    vs = sorted((d for d in out_root.glob("v*") if d.is_dir() and d.name[1:].isdigit()), key=lambda d: int(d.name[1:]))
    for d in vs[:-KEEP_VERSIONS]:
        shutil.rmtree(d, ignore_errors=True)


def _run(stack_id: str, size: str, job: dict) -> None:
    from PIL import Image
    from .engine.enhance import enhance

    try:
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)  # this thread only: ingest wins the CPU
    except (OSError, AttributeError):
        pass
    root = stacks_root() / stack_id
    lock = _FULL_LOCK if size == "full" else threading.Lock()
    for attempt in range(20):
        try:
            while _light_pending(stack_id) and not stopping(stack_id):
                time.sleep(2.0)
            if stopping(stack_id):
                job.update(state="failed", error="stack deleted")
                return
            job.update(state="running", attempt=attempt + 1, started_at=time.time())
            _notify_party(stack_id, "enhance", state="running", size=size)
            m = read_json_retry(root / "manifest.json")
            image, version = _input(root, m, size)
            with preempt.preemptible(lambda: _should_yield(stack_id)), \
                    (heavy.slot(f"enhance full {stack_id}", key=("enhance", stack_id)) if size == "full" else nullcontext()), lock:
                display, report = enhance(image, size=size)
            del image
            out = root / "outputs" / "enhanced" / f"v{version}"
            out.mkdir(parents=True, exist_ok=True)
            rgb8 = (display * 255.0 + 0.5).astype(np.uint8)
            del display
            im = Image.fromarray(rgb8, "RGB")
            if size == "preview":
                im.thumbnail((1200, 1200))
            tmp = out / f".{size}.tmp.jpg"
            im.save(tmp, "JPEG", quality=85 if size == "preview" else 90)
            atomic_replace(tmp, out / f"{size}.jpg")
            (out / f"report_{size}.json").write_text(json.dumps(report, indent=1))
            _cleanup(out.parent)
            job.update(state="done", stack_version=version, report=report, finished_at=time.time())
            _notify_party(stack_id, "enhance", state="done", size=size, enhanced_version=version)
            return
        except preempt.Preempted:
            if stopping(stack_id):
                job.update(state="failed", error="stack deleted")
                return
            job.update(state="queued", preempted=job.get("preempted", 0) + 1)
            continue
        except HTTPException as e:
            job.update(state="failed", error=e.detail)
            return
        except Exception as e:  # noqa: BLE001
            job.update(state="failed", error=f"{type(e).__name__}: {e}")
            _notify_party(stack_id, "enhance", state="failed", size=size)
            return
    job.update(state="failed", error="kept being interrupted by new lights; will run when the session is quiet")


@router.post("/{stack_id}/enhance", status_code=202)
def start_enhance(stack_id: str, body: EnhanceBody, who: dict = Depends(current_member)):
    root = _root(stack_id)
    m = _member(root, who)
    size = body.size if body.size in ("preview", "full") else "preview"
    if size == "full" and mem_available() < MIN_MEM_FULL:
        raise HTTPException(503, {"reason": "memory", "retry_after": 60}, headers={"Retry-After": "60"})
    with _jobs_lock:
        job = _jobs.get((stack_id, size))
        if job and job["state"] in ("queued", "running"):
            raise HTTPException(409, {"state": job["state"], "size": size})
        job = {"state": "queued", "size": size, "stack_version": int(m.get("version") or 0), "queued_at": time.time()}
        _jobs[(stack_id, size)] = job
    threading.Thread(target=_run, args=(stack_id, size, job), name=f"enhance-{stack_id}-{size}", daemon=True).start()
    return {"state": "queued", "size": size, "stack_version": job["stack_version"]}


def _latest(root: Path, size: str) -> tuple[int, Path] | None:
    best = None
    for d in (root / "outputs" / "enhanced").glob("v*"):
        if d.name[1:].isdigit() and (d / f"{size}.jpg").exists() and (best is None or int(d.name[1:]) > best[0]):
            best = (int(d.name[1:]), d)
    return best


@router.get("/{stack_id}/enhance")
def enhance_state(stack_id: str, who: dict = Depends(current_member)):
    root = _root(stack_id)
    m = _member(root, who)
    out = {"stack_version": int(m.get("version") or 0)}
    for size in ("preview", "full"):
        job = _jobs.get((stack_id, size)) or {}
        lat = _latest(root, size)
        rep = None
        if lat and (lat[1] / f"report_{size}.json").exists():
            rep = json.loads((lat[1] / f"report_{size}.json").read_text())
        out[size] = {
            "state": job.get("state", "done" if lat else "idle"), "error": job.get("error"),
            "enhanced_version": lat[0] if lat else None,
            "stale": bool(lat and lat[0] < out["stack_version"]),
            "url": f"/api/stacks/{stack_id}/enhance/{size}.jpg?v={lat[0]}&t={live_preview_token(stack_id)}" if lat else None,
            "timings_s": (rep or {}).get("timings_s"), "metrics": (rep or {}).get("metrics"),
        }
    return out


@router.get("/{stack_id}/enhance/{size}.jpg")
def enhance_image(stack_id: str, size: str, t: str = "", v: int = 0):
    import hmac
    if size not in ("preview", "full") or not _ID.match(stack_id) or not hmac.compare_digest(t, live_preview_token(stack_id)):
        raise HTTPException(404, "not found")
    lat = _latest(stacks_root() / stack_id, size)
    if not lat:
        raise HTTPException(404, "not enhanced yet")
    return FileResponse(lat[1] / f"{size}.jpg", media_type="image/jpeg", headers={"Cache-Control": "no-cache"})
