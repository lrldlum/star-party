"""Small, private derivatives of the rendered Live View."""

import ctypes
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import tempfile
import threading
import time

from PIL import Image

from host.platform import get_platform

from .config import get_settings

_log = logging.getLogger(__name__)
_wake = threading.Condition()
_pending = {}
_worker = None


def interval():
    try:
        return max(1, int(os.environ.get("LIVE_THUMBNAIL_INTERVAL_SECONDS", "300")))
    except ValueError:
        return 300


def cache_path(party_id):
    return get_settings().data_dir / "party-thumbnails" / f"{party_id}.cache"


def cached(path, *, pixels=False):
    try:
        with path.open("rb") as f:
            header = json.loads(f.readline())
            return header, f.read() if pixels else None
    except (OSError, ValueError):
        return {}, None


def encode(image):
    image.thumbnail((480, 480), Image.Resampling.LANCZOS)
    # Copy pixels to a fresh image so EXIF, XMP, ICC profiles and PNG text cannot carry over.
    clean = Image.frombytes("RGB", image.size, image.convert("RGB").tobytes())
    output = io.BytesIO()
    clean.save(output, "WEBP", quality=73, method=2)
    return output.getvalue()


def _publish(path, source, version, load):
    image = load()
    if image is None:
        return
    data = encode(image)
    etag = hashlib.sha256(data).hexdigest()
    header = {"source": source, "version": version, "etag": etag}
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_bytes(json.dumps(header).encode() + b"\n" + data)
        # Use the existing Windows-safe atomic publication helper.
        from .engine.outputs import publish_tmp

        publish_tmp(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _lower_priority():
    if os.name == "nt":
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentThread.restype = ctypes.c_void_p
        kernel.SetThreadPriority.argtypes = (ctypes.c_void_p, ctypes.c_int)
        kernel.SetThreadPriority(kernel.GetCurrentThread(), -2)
    elif hasattr(os, "setpriority"):
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)


def _run():
    try:
        _lower_priority()
    except OSError:
        _log.debug("Could not lower thumbnail worker priority", exc_info=True)
    while True:
        with _wake:
            _wake.wait_for(lambda: bool(_pending))
            path = min(_pending, key=lambda path: _pending[path][0])
            due, source, version, load = _pending[path]
            if due > time.time():
                _wake.wait(due - time.time())
                continue
            del _pending[path]
        try:
            # A newer submission can arrive while this file is being encoded.
            with get_platform().file_lock(path.with_suffix(".lock")):
                header, _ = cached(path)
                if header.get("source") == source and header["version"] >= version:
                    continue
                if path.is_file() and (due := path.stat().st_mtime + interval()) > time.time():
                    with _wake:
                        _pending.setdefault(path, (due, source, version, load))
                        if _pending[path][0] < due:
                            _pending[path] = (due, *_pending[path][1:])
                    continue
                _publish(path, source, version, load)
        except Exception:
            _log.warning("Live thumbnail generation failed", exc_info=True)


def schedule(party_id, source, version, load):
    """Coalesce pending versions; the worker performs all decoding, resizing and writing."""
    global _worker
    try:
        path = cache_path(party_id)
        with _wake:
            pending = _pending.get(path)
            if pending and pending[1] == source and pending[2] >= version:
                return
            _pending[path] = (pending[0] if pending else time.time(), source, version, load)
            if _worker is None:
                worker = threading.Thread(target=_run, name="live-thumbnails", daemon=True)
                worker.start()
                _worker = worker
            _wake.notify()
    except Exception:
        _log.warning("Could not queue live thumbnail", exc_info=True)


def schedule_display(party_id, stack_id, version, display):
    def load():
        from .engine.outputs import to_uint8

        return Image.fromarray(to_uint8(display))

    schedule(party_id, f"engine:{stack_id}", version, load)


def schedule_target(party_id, target_id, version, key):
    def load():
        from .storage import get_bytes

        with Image.open(io.BytesIO(get_bytes(key))) as image:
            return image.copy()

    schedule(party_id, f"target:{target_id}", version, load)


def schedule_existing_engine(party_id, stack_id, version):
    def load():
        from .engine_routes import stacks_root

        root = stacks_root() / stack_id
        manifest = root / "manifest.json"

        def current():
            m = json.loads(manifest.read_text(encoding="utf-8"))
            published = (m.get("last_render") or {}).get("version")
            real = any(
                entry.get("subs") and entry.get("version") == version
                for entry in (m.get("live_preview") or {}, m.get("last_integration") or {})
            )
            refreshed = (m.get("live_look_refreshed") or {}).get("version") == version
            provisional = any(
                (m.get(key) or {}).get("version", 0) >= version
                for key in ("quick_preview", "late_quick_look")
            )
            return m.get("party_id") == party_id and published == version and not provisional and (real or refreshed)

        if current():
            with Image.open(root / "outputs" / "preview.png") as image:
                pixels = image.copy()
            if current():
                return pixels
        return None

    schedule(party_id, f"engine:{stack_id}", version, load)


def stack_source(stack):
    if not stack or not stack.get("accepted_count"):
        return None
    if stack.get("engine_stack_id"):
        return f"engine:{stack['engine_stack_id']}"
    return f"target:{stack['target_id']}" if stack.get("target_id") else None


def card_url(db, party, stack):
    if party.status not in {"live", "open"} or not (source := stack_source(stack)):
        return None
    header, _ = cached(cache_path(party.id))
    matches = header.get("source") == source
    if stack.get("engine_stack_id") and not matches and stack.get("preview_version"):
        schedule_existing_engine(party.id, stack["engine_stack_id"], stack["preview_version"])
    if stack.get("target_id") and (not matches or header["version"] < stack["stack_version"]):
        from .models import Target

        target = db.get(Target, stack["target_id"])
        if target and target.preview_key and target.stack_version:
            schedule_target(party.id, target.id, target.stack_version, target.preview_key)
    return (f"/api/parties/{party.id}/thumbnail.webp?v={header['etag']}"
            if matches else None)
