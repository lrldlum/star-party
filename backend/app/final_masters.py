"""In-app final reprocess: background job, format exports, and Masters library registration."""
from __future__ import annotations
from .engine.atomic_io import atomic_replace

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from astropy.io import fits

from .engine.final_reprocess import final_reprocess
from .engine.outputs import write_jpeg, write_preview_png, write_tiff16
from .engine.session import SessionError
from .engine.stretch import StretchParams, apply_stretch

LAYERS = ("wide", "detail", "party")
FORMATS = {
    "fits": ("master.fits", "application/fits"),
    "tiff": ("master.tif", "image/tiff"),
    "tif": ("master.tif", "image/tiff"),
    "png": ("master.png", "image/png"),
    "jpeg": ("master.jpg", "image/jpeg"),
    "jpg": ("master.jpg", "image/jpeg"),
}
ACTIVE = {"queued", "running"}

_lock = threading.Lock()
_workers: dict[str, threading.Thread] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def job_path(root: Path) -> Path:
    return Path(root) / "final_reprocess" / "job.json"


def library_path(root: Path) -> Path:
    return Path(root) / "final_reprocess" / "library.json"


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True))
    atomic_replace(tmp, path)


def find_party_stack(party_id: int) -> Path | None:
    from .engine_routes import _ID, stacks_root

    root = stacks_root()
    found: list[tuple[int, Path]] = []
    if not root.exists():
        return None
    for folder in root.iterdir():
        if not folder.is_dir() or not _ID.match(folder.name):
            continue
        manifest = read_json(folder / "manifest.json")
        if not manifest or manifest.get("party_id") != party_id:
            continue
        accepted = sum(1 for sub in (manifest.get("subs") or {}).values() if isinstance(sub, dict) and sub.get("status") == "accepted")
        found.append((accepted, folder))
    if not found:
        return None
    return max(found, key=lambda item: item[0])[1]


def _load_fits(path: Path) -> np.ndarray:
    data = np.asarray(fits.getdata(path), dtype=np.float32)
    if data.ndim == 3:
        data = np.moveaxis(data, 0, -1)
    return data


def export_layer(folder: Path) -> dict:
    """Write TIFF / PNG / JPEG beside the layer master FITS. Returns file names that exist."""
    fits_path = folder / "master.fits"
    if not fits_path.is_file():
        raise FileNotFoundError(f"missing {fits_path}")
    image = np.nan_to_num(_load_fits(fits_path))
    linear = np.maximum(image, 0)
    scale = float(linear.max()) or 1.0
    write_tiff16(folder / "master.tif", linear / scale, description=json.dumps({"linear": True, "scale": scale}))
    display, _ = apply_stretch(image, StretchParams())
    write_preview_png(folder / "master.png", display, max_edge=max(display.shape[:2]))
    write_jpeg(folder / "master.jpg", display, quality=92)
    header = fits.getheader(fits_path)
    return {
        "fits": "master.fits",
        "tiff": "master.tif",
        "png": "master.png",
        "jpeg": "master.jpg",
        "ncombine": int(header.get("NCOMBINE") or 0) or None,
        "exptime": float(header["EXPTIME"]) if header.get("EXPTIME") is not None else None,
        "filter": str(header.get("FILTER") or "") or None,
    }


def registered_layers(destination: Path) -> list[str]:
    present = [layer for layer in ("wide", "detail") if (destination / layer / "master.fits").is_file()]
    if present:
        return present
    if (destination / "party" / "master.fits").is_file():
        return ["party"]
    return []


def register_masters(root: Path, destination: Path, party_id: int | None = None) -> list[dict]:
    """Export display formats and record wide/detail (or party) masters for the Library."""
    root = Path(root)
    destination = Path(destination)
    masters = []
    for layer in registered_layers(destination):
        info = export_layer(destination / layer)
        masters.append({
            "kind": layer,
            "layer": layer,
            "stack_id": root.name,
            "party_id": party_id,
            "signature": destination.name,
            "ncombine": info["ncombine"],
            "exptime": info["exptime"],
            "filter": info["filter"],
            "files": {fmt: info[fmt] for fmt in ("fits", "tiff", "png", "jpeg")},
        })
    payload = {
        "stack_id": root.name,
        "party_id": party_id,
        "signature": destination.name,
        "destination": str(destination.relative_to(root)),
        "registered_at": _now(),
        "masters": masters,
    }
    write_json(library_path(root), payload)
    return masters


def library_masters_for_stack(root: Path, party_id: int | None = None) -> list[dict]:
    """Registered final masters, or a scan of a completed CLI reprocess directory."""
    root = Path(root)
    recorded = read_json(library_path(root))
    if recorded and recorded.get("masters"):
        return list(recorded["masters"])
    output = root / "final_reprocess"
    if not output.is_dir():
        return []
    candidates = [folder for folder in output.iterdir() if folder.is_dir() and not folder.name.startswith(".")]
    candidates.sort(key=lambda folder: folder.stat().st_mtime, reverse=True)
    for destination in candidates:
        layers = registered_layers(destination)
        if not layers:
            continue
        try:
            return register_masters(root, destination, party_id=party_id)
        except Exception:
            return [{
                "kind": layer, "layer": layer, "stack_id": root.name, "party_id": party_id,
                "signature": destination.name, "ncombine": None, "exptime": None, "filter": None,
                "files": {"fits": "master.fits"},
            } for layer in layers]
    return []


def public_job(job: dict | None, *, stack_id: str | None = None, party_id: int | None = None) -> dict:
    job = job or {}
    state = job.get("state") or "idle"
    return {
        "state": state,
        "message": job.get("message") or "",
        "error": job.get("error"),
        "stack_id": job.get("stack_id") or stack_id,
        "party_id": job.get("party_id") if job.get("party_id") is not None else party_id,
        "queued_at": job.get("queued_at"),
        "started_at": job.get("started_at"),
        "finished_at": job.get("finished_at"),
        "signature": job.get("signature"),
        "masters": job.get("masters") or [],
    }


def _worker_alive(stack_id: str) -> bool:
    thread = _workers.get(stack_id)
    return bool(thread and thread.is_alive())


def read_status(root: Path, party_id: int | None = None) -> dict:
    root = Path(root)
    job = read_json(job_path(root)) or {}
    stack_id = root.name
    if job.get("state") in ACTIVE and not _worker_alive(stack_id):
        destination = None
        signature = job.get("signature")
        if signature:
            candidate = root / "final_reprocess" / signature
            if candidate.is_dir():
                destination = candidate
        if destination is None:
            masters = library_masters_for_stack(root, party_id=party_id)
            if masters:
                job.update(state="completed", message="Final masters ready", masters=masters,
                           finished_at=job.get("finished_at") or _now(), error=None)
                write_json(job_path(root), job)
            else:
                job.update(state="failed", error="Final reprocess was interrupted",
                           message="Final reprocess was interrupted", finished_at=_now())
                write_json(job_path(root), job)
        else:
            masters = register_masters(root, destination, party_id=party_id)
            job.update(state="completed", message="Final masters ready", masters=masters,
                       signature=destination.name, finished_at=_now(), error=None)
            write_json(job_path(root), job)
    if job.get("state") == "completed" and not job.get("masters"):
        job["masters"] = library_masters_for_stack(root, party_id=party_id)
    return public_job(job, stack_id=stack_id, party_id=party_id)


def _run(root: Path, party_id: int, job: dict) -> None:
    stack_id = root.name
    try:
        job.update(state="running", started_at=_now(), message="Starting final reprocess")
        write_json(job_path(root), job)

        def progress(message: str) -> None:
            job["message"] = message
            write_json(job_path(root), job)

        destination = final_reprocess(root, progress=progress)
        progress("Exporting TIFF, PNG, and JPEG")
        masters = register_masters(root, destination, party_id=party_id)
        job.update(state="completed", message="Final masters ready", masters=masters,
                   signature=destination.name, finished_at=_now(), error=None)
        write_json(job_path(root), job)
    except (SessionError, ValueError, OSError) as exc:
        job.update(state="failed", error=str(exc), message="Final reprocess failed", finished_at=_now())
        write_json(job_path(root), job)
    except Exception as exc:  # noqa: BLE001
        job.update(state="failed", error=f"{type(exc).__name__}: {exc}", message="Final reprocess failed",
                   finished_at=_now())
        write_json(job_path(root), job)
    finally:
        with _lock:
            current = _workers.get(stack_id)
            if current is threading.current_thread():
                _workers.pop(stack_id, None)


def start_job(root: Path, party_id: int) -> tuple[dict, int]:
    """Queue a final reprocess. Returns (payload, http status)."""
    root = Path(root).resolve()
    stack_id = root.name
    with _lock:
        status = read_status(root, party_id=party_id)
        if status["state"] in ACTIVE or _worker_alive(stack_id):
            return public_job(read_json(job_path(root)), stack_id=stack_id, party_id=party_id), 409
        job = {
            "state": "queued",
            "message": "Queued",
            "error": None,
            "stack_id": stack_id,
            "party_id": party_id,
            "queued_at": _now(),
            "started_at": None,
            "finished_at": None,
            "signature": None,
            "masters": [],
        }
        write_json(job_path(root), job)
        thread = threading.Thread(target=_run, args=(root, party_id, job), name=f"final-reprocess-{stack_id}", daemon=True)
        _workers[stack_id] = thread
        thread.start()
        return public_job(job, stack_id=stack_id, party_id=party_id), 202


def master_file(root: Path, layer: str, fmt: str) -> tuple[Path, str]:
    if layer not in LAYERS:
        raise FileNotFoundError(layer)
    spec = FORMATS.get((fmt or "fits").lower())
    if spec is None:
        raise ValueError(fmt)
    masters = library_masters_for_stack(root)
    match = next((row for row in masters if row.get("layer") == layer or row.get("kind") == layer), None)
    if match is None:
        raise FileNotFoundError(layer)
    signature = match.get("signature")
    folder = Path(root) / "final_reprocess" / str(signature) / layer
    path = folder / spec[0]
    if not path.is_file() and spec[0] != "master.fits" and (folder / "master.fits").is_file():
        export_layer(folder)
    if not path.is_file():
        raise FileNotFoundError(path.name)
    return path, spec[1]


def wait_until_idle(stack_id: str, timeout: float = 30.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not _worker_alive(stack_id):
            return
        time.sleep(0.05)
    raise TimeoutError(f"final reprocess still running for {stack_id}")
