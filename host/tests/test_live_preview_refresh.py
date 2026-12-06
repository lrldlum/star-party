"""Live View must show the growing stack, not the first frame.

A host ASIAIR pull folds each accepted light into cache/live_running.npz. The
picture the room sees is outputs/preview.png plus outputs/live_stf.npz, and the
URL the host status page hands out. Those have to move after every accepted
frame, including the last one.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path

import numpy as np

from host.contracts.types import PulledFrame
from host.tests.test_gui_flow import _client, _open


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _version(url: str) -> int | None:
    query = url.split("?", 1)[-1] if "?" in url else ""
    for part in query.split("&"):
        if part.startswith("v="):
            return int(part[2:])
    return None


def _light(folder: Path, index: int) -> PulledFrame:
    from app.engine import synth

    sky = _light.sky
    rig = _light.rig
    data = synth.make_light(sky, rig, 30.0, dither=(index * 2.0, -index * 1.1), index=index + 3)
    path = folder / f"Light_{index:04d}.fits"
    synth.write_asiair_fits(path, data, rig, exptime=30.0, sky=sky, index=index, object_name="IC 342")
    body = path.read_bytes()
    return PulledFrame(
        local_path=path,
        name=path.name,
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
        frame_type="light",
        remote_key=path.name,
        mtime=0.0,
    )


def _prepare_sky() -> None:
    from app.engine import synth

    _light.sky = synth.make_sky(seed=7, n_stars=80, extent_arcsec=400)
    rig = synth.Rig()
    rig.name = "tiny"
    rig.width = 96
    rig.height = 72
    rig.scale = 2.0
    rig.seed = 3
    _light.rig = rig


def _wait_rendered(root: Path, version: int, timeout: float = 30.0):
    from app.engine.session import StackSession

    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        manifest = StackSession(root).m
        rendered = int(((manifest.get("last_render") or {}).get("version")) or 0)
        preview = root / "outputs" / "preview.png"
        if rendered >= version and preview.is_file():
            return manifest
        last = rendered
        time.sleep(0.05)
    raise AssertionError(f"preview did not reach version {version} (last {last})")


def test_each_accepted_frame_refreshes_the_live_preview(tmp_path, monkeypatch):
    """Three or more lights: preview bytes, mtime, and the preview token move every frame."""
    import app.engine_routes as routes
    from app.engine.session import StackSession
    from host.core.ingest import _engine_upload, _host_member

    monkeypatch.setenv("LIVE_PREVIEW_INTERVAL_S", "0")
    monkeypatch.setattr(routes, "REFINE_DELAY_S", 3600.0)
    _prepare_sky()
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    root = routes.stacks_root() / party["stack_id"]
    member = _host_member()
    seen_sha: list[str] = []
    seen_mtime: list[int] = []
    seen_stf: list[int] = []
    seen_version: list[int | None] = []
    for index in range(4):
        _engine_upload(party["stack_id"], member, _light(tmp_path, index))
        manifest = _wait_rendered(root, index + 1)
        preview = root / "outputs" / "preview.png"
        stf = root / "outputs" / "live_stf.npz"
        assert stf.is_file()
        status = client.get("/host/api/status").json()["stacks"][0]
        seen_sha.append(_sha(preview))
        seen_mtime.append(preview.stat().st_mtime_ns)
        seen_stf.append(stf.stat().st_mtime_ns)
        seen_version.append(_version(status["preview_url"]))
        assert manifest["live_preview"]["subs"] == index + 1
        if index:
            assert seen_sha[index] != seen_sha[index - 1]
            assert seen_mtime[index] > seen_mtime[index - 1]
            assert seen_stf[index] > seen_stf[index - 1]
            assert seen_version[index] is not None
            assert seen_version[index] > seen_version[index - 1]
    assert seen_version[0] is not None
    assert len(set(seen_version)) == 4
    final = StackSession(root).m
    assert final["live_preview"]["subs"] == 4
    assert seen_sha[-1] != seen_sha[0]
    image = client.get(status["preview_url"])
    assert image.status_code == 200
    assert image.content[:2] == b"\xff\xd8"
    with np.load(root / "cache" / "live_running.npz") as running:
        meta = json.loads(str(running["meta"]))
    assert meta["count"] == 4
    assert len(meta["ids"]) == 4


def test_a_throttled_burst_still_publishes_the_full_stack(tmp_path, monkeypatch):
    """Intermediate lights can skip the PNG. The last light in the queue always writes the full stack."""
    import app.engine_routes as routes
    from host.core.ingest import _engine_upload, _host_member

    monkeypatch.setattr(routes, "REFINE_DELAY_S", 3600.0)
    gate = threading.Event()
    real = routes._live_worker

    def blocked(stack_id):
        assert gate.wait(20)
        real(stack_id)

    monkeypatch.setattr(routes, "_live_worker", blocked)
    _prepare_sky()
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    root = routes.stacks_root() / party["stack_id"]
    member = _host_member()
    for index in range(3):
        _engine_upload(party["stack_id"], member, _light(tmp_path, index))
    # Already "published" recently, so only the last queued light may write the preview.
    routes._last_preview_at[party["stack_id"]] = time.monotonic()
    monkeypatch.setenv("LIVE_PREVIEW_INTERVAL_S", "100000")
    gate.set()
    manifest = _wait_rendered(root, 1)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and int((manifest.get("live_preview") or {}).get("subs") or 0) < 3:
        time.sleep(0.05)
        from app.engine.session import StackSession
        manifest = StackSession(root).m
    assert manifest["live_preview"]["subs"] == 3
    # The two earlier lights stayed in the running stack. Only the last one rewrote the preview.
    assert int(manifest["last_render"]["version"]) == 1
    with np.load(root / "cache" / "live_running.npz") as running:
        meta = json.loads(str(running["meta"]))
    assert meta["count"] == 3
    status = client.get("/host/api/status").json()["stacks"][0]
    assert _version(status["preview_url"]) == 1


def test_preview_publish_retries_when_windows_locks_the_file(tmp_path, monkeypatch):
    """os.replace of preview.png raises PermissionError once, the way Windows does if the viewer has it open."""
    import os

    import app.engine_routes as routes
    from host.core.ingest import _engine_upload, _host_member

    monkeypatch.setenv("LIVE_PREVIEW_INTERVAL_S", "0")
    monkeypatch.setattr(routes, "REFINE_DELAY_S", 3600.0)
    _prepare_sky()
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    root = routes.stacks_root() / party["stack_id"]
    member = _host_member()
    _engine_upload(party["stack_id"], member, _light(tmp_path, 0))
    _wait_rendered(root, 1)
    first = (root / "outputs" / "preview.png").read_bytes()
    real = os.replace
    blocked = {"n": 1}

    def flaky(src, dst):
        name = dst.name if isinstance(dst, Path) else str(dst)
        if blocked["n"] and name.endswith("preview.png"):
            blocked["n"] -= 1
            raise PermissionError("preview.png is open")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", flaky)
    _engine_upload(party["stack_id"], member, _light(tmp_path, 1))
    manifest = _wait_rendered(root, 2)
    assert blocked["n"] == 0
    assert (root / "outputs" / "preview.png").read_bytes() != first
    assert (root / "outputs" / "live_stf.npz").is_file()
    assert manifest["live_preview"]["subs"] == 2
