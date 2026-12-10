"""Write the processed preview beside the raw one.

``preview.png`` and ``live_stf.npz`` stay the raw Live View. This writes
``processed_preview.png``, ``processed_preview.jpg`` and ``processed_stf.npz``.
A failed run leaves the previous files in place.

Re-runs are throttled: a new result is computed when ``every_n_frames`` new
subs have landed, or ``min_interval_s`` has passed since the last success and
at least one new sub has landed, whichever comes first. A settings change runs
immediately. The live worker schedules this off the preview thread.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

import numpy as np

from .linear import accepted_count, load_linear_copy
from .runner import run_chain
from .settings import normalize, read_stack_settings, signature

log = logging.getLogger("starparty.engine.postprocess")

_jobs: dict[str, str] = {}
_jobs_lock = threading.Lock()


def _state_path(root: Path) -> Path:
    return Path(root) / "outputs" / "processed_state.json"


def read_state(root: Path) -> dict:
    path = _state_path(root)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_state(root: Path, state: dict) -> None:
    out = Path(root) / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    path = _state_path(root)
    tmp = out / "processed_state.json.tmp"
    tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _save_stf(root: Path, report: dict) -> None:
    out = Path(root) / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    tmp = out / "processed_stf.tmp.npz"
    blob = np.frombuffer(json.dumps(report).encode(), dtype=np.uint8)
    with open(tmp, "wb") as fh:
        np.savez(fh, stf=blob)
    os.replace(tmp, out / "processed_stf.npz")


def due(state: dict, subs: int, settings: dict, now: float) -> bool:
    """True when the chain should run again."""
    if not any((step or {}).get("enabled") for step in (settings.get("steps") or {}).values()):
        return False
    if not state.get("ok"):
        return True
    if state.get("signature") != signature(settings):
        return True
    last_subs = int(state.get("subs") or 0)
    if subs <= last_subs:
        return False
    if subs - last_subs >= int(settings.get("every_n_frames") or 1):
        return True
    elapsed = now - float(state.get("at_unix") or 0.0)
    return elapsed >= float(settings.get("min_interval_s") or 0.0)


def publish_processed(root: Path, *, settings: dict | None = None, force: bool = False,
                      now: float | None = None, subs: int | None = None) -> dict:
    """Render the processed preview from a copy of the running stack.

    Returns a small status dict. On failure the previous preview files stay.
    """
    root = Path(root)
    cfg = normalize(settings) if settings is not None else read_stack_settings(root)
    state = read_state(root)
    count = accepted_count(root) if subs is None else int(subs)
    clock = time.time() if now is None else float(now)
    if not force and not due(state, count, cfg, clock):
        return {"ran": False, "reason": "throttled", "version": int(state.get("version") or 0), "kept": True}
    before = load_linear_copy(root)
    if before is None:
        return {"ran": False, "reason": "no linear stack", "version": int(state.get("version") or 0), "kept": True}
    try:
        display, report = run_chain(before, cfg, context={
            "root": str(root),
            "cache_dir": str(root / "cache" / "gaia"),
            "solve": True,
            "network": bool(cfg.get("network", False)),
        })
        if report.get("ok") is False:
            reason = str(report.get("error") or report.get("reason") or "post-process failed")
            failed = dict(state)
            failed.update({
                "ok": False, "error": reason, "at_unix": clock,
                "steps": [row.get("name") for row in report.get("steps") or []],
            })
            try:
                _write_state(root, failed)
            except OSError:
                pass
            return {
                "ran": False, "reason": reason, "error": reason,
                "version": int(state.get("version") or 0), "kept": True,
            }
        _write_images(root, display)
        _save_stf(root, report)
    except Exception as exc:
        log.warning("processed preview failed: %s", exc)
        failed = dict(state)
        failed.update({"ok": False, "error": f"{exc.__class__.__name__}: {exc}", "at_unix": clock})
        try:
            _write_state(root, failed)
        except OSError:
            pass
        return {"ran": False, "reason": "error", "error": str(exc), "version": int(state.get("version") or 0), "kept": True}
    version = int(state.get("version") or 0) + 1
    fresh = {
        "ok": True,
        "version": version,
        "subs": count,
        "at_unix": clock,
        "signature": signature(cfg),
        "seconds": report.get("seconds"),
        "backend": report.get("backend"),
        "error": None,
        "steps": [row.get("name") for row in report.get("steps") or []],
        "skipped": [row.get("name") for row in report.get("steps") or [] if row.get("skipped")],
        "low_samples": bool(report.get("low_samples")) or any(
            (row.get("detail") or {}).get("low_samples") for row in report.get("steps") or []
        ),
    }
    _write_state(root, fresh)
    return {"ran": True, "version": version, "seconds": report.get("seconds"), "kept": False}


def _write_images(root: Path, display: np.ndarray) -> None:
    from ..outputs import write_jpeg, write_preview_png
    out = Path(root) / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    shown = np.asarray(display, dtype=np.float32)
    if shown.ndim == 2:
        shown = np.repeat(shown[..., None], 3, axis=2)
    # Display steps already return 0..1. A linear-only chain is scaled here so
    # the JPEG is not a black frame; the metric tests call the steps directly.
    finite = np.isfinite(shown)
    peak = float(np.nanmax(shown)) if finite.any() else 1.0
    if peak > 1.5 or peak < 0:
        lo = float(np.nanmin(shown)) if finite.any() else 0.0
        hi = float(np.nanpercentile(shown[finite], 99.9)) if finite.any() else 1.0
        span = max(hi - lo, 1e-6)
        shown = np.clip((shown - lo) / span, 0, 1).astype(np.float32)
    else:
        shown = np.clip(shown, 0, 1)
    write_preview_png(out / "processed_preview.png", shown, max_edge=1600)
    write_jpeg(out / "processed_preview.jpg", shown, quality=90, max_edge=1600)


def schedule_publish(root: Path) -> None:
    """Run :func:`publish_processed` on a daemon thread. A run already in flight
    is asked to look again when it finishes, so the live worker is not blocked
    and two runs do not write the same preview at once."""
    key = str(Path(root))
    with _jobs_lock:
        if key in _jobs:
            _jobs[key] = "again"
            return
        _jobs[key] = "running"
    threading.Thread(target=_worker, args=(Path(root),), daemon=True, name="postprocess").start()


def _worker(root: Path) -> None:
    key = str(root)
    try:
        while True:
            try:
                result = publish_processed(root)
            except Exception:
                log.warning("processed preview failed for %s", root, exc_info=True)
                result = {"ran": False}
            with _jobs_lock:
                again = _jobs.get(key) == "again"
                if again and result.get("ran"):
                    _jobs[key] = "running"
                    continue
                _jobs.pop(key, None)
                return
    except Exception:
        with _jobs_lock:
            _jobs.pop(key, None)


def reset_schedule() -> None:
    """Test helper. Does not interrupt a thread that is already inside a run."""
    with _jobs_lock:
        _jobs.clear()
