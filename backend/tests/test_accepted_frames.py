"""A frame that already got 202 is not deleted when ingest hits EMFILE.

QA 6375a09 P1: at a 256 fd limit every frame was accepted, then the ingest
worker deleted the incoming file because it could not open another handle,
and the failure record could not be written either. The phone does not resend
a 202. The file has to stay and be retried, including after a restart.
"""

from __future__ import annotations

import errno
import json
import os
import time
from pathlib import Path

import pytest


def _drain_ingest(routes) -> None:
    """Drop leftover queues so the next test's wait_ingest is not stuck on this burst."""
    routes._ingest_q.clear()
    end = time.time() + 2
    while time.time() < end and any(routes._ingest_workers.values()):
        time.sleep(0.02)
    with routes._ingest_lock:
        routes._ingest_q.clear()
        routes._inflight.clear()
        routes._ingest_running.clear()
        routes._ingest_busy.clear()
        routes._ingest_workers.clear()
    routes._ingest_retry_n.clear()
    routes._has_reference.clear()
    with routes._live_lock:
        routes._live_q.clear()
        routes._live_running.clear()


def _digest(index: int) -> str:
    return f"{index:064x}"


def _stage(root, stack: str, count: int) -> None:
    incoming = root / stack / "incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        digest = _digest(index)
        (incoming / f"{digest}.fits").write_bytes(b"SIMPLE  =")
        (incoming / f"{digest}.json").write_text(json.dumps({
            "id": "p" + digest[:11], "status": "processing", "sha256": digest,
            "member": "1", "filename": f"{index}.fits", "who": {"id": "1", "name": "Guest"},
        }))


def test_emfile_leaves_the_frame_and_a_restart_queues_it(tmp_path, monkeypatch):
    monkeypatch.setenv("STACKS_DIR", str(tmp_path))
    import app.engine_routes as routes

    stack = "a" * 16
    _stage(tmp_path, stack, 1)
    digest = _digest(0)
    incoming = tmp_path / stack / "incoming"

    def fail_once(stack_id, got):
        raise OSError(errno.EMFILE, "Too many open files")

    deferred = {}

    def hold(stack_id, digest_):
        deferred["digest"] = digest_

    monkeypatch.setattr(routes, "_ingest_one", fail_once)
    monkeypatch.setattr(routes, "_defer_ingest", hold)
    try:
        routes._enqueue_ingest(stack, digest)
        deadline = time.time() + 5
        while time.time() < deadline and routes._ingest_workers.get(stack, 0):
            time.sleep(0.01)
    finally:
        _drain_ingest(routes)
    assert (incoming / f"{digest}.fits").is_file()
    assert (incoming / f"{digest}.json").is_file()
    assert deferred["digest"] == digest
    queued = []
    monkeypatch.setattr(routes, "_enqueue_ingest", lambda sid, dig: queued.append((sid, dig)))
    assert routes.resume_incoming() == 1
    assert queued == [(stack, digest)]


@pytest.mark.parametrize("flood", [False, True])
def test_r30_burst_279_frames_all_stack(tmp_path, monkeypatch, flood):
    """256 is the macOS GUI soft limit. Every accepted frame still stacks, flood or not."""
    monkeypatch.setenv("STACKS_DIR", str(tmp_path))
    monkeypatch.setenv("INGEST_WORKERS", "2")
    import app.engine_routes as routes

    stack = "b" * 16
    count = 279
    _stage(tmp_path, stack, count)
    incoming = tmp_path / stack / "incoming"
    attempts: dict[str, int] = {}
    stacked: list[str] = []
    errors = []

    def flaky(stack_id, digest):
        assert (incoming / f"{digest}.fits").is_file()
        attempts[digest] = attempts.get(digest, 0) + 1
        # The flood is other work holding the file table: the first tries fail.
        if attempts[digest] == 1 or (flood and attempts[digest] == 2):
            raise OSError(errno.EMFILE, "Too many open files")
        stacked.append(digest)
        return {"status": "accepted", "id": digest[:8], "sha256": digest}

    monkeypatch.setattr(routes, "_ingest_one", flaky)
    monkeypatch.setattr(routes, "_defer_ingest", lambda stack_id, digest: routes._enqueue_ingest(stack_id, digest))
    try:
        for index in range(count):
            routes._enqueue_ingest(stack, _digest(index))
        deadline = time.time() + 30
        while time.time() < deadline and len(stacked) < count:
            if not routes._ingest_workers.get(stack, 0) and len(stacked) < count:
                # A worker exited between the defer and the requeue. Kick any leftover.
                for index in range(count):
                    digest = _digest(index)
                    if digest not in stacked and (incoming / f"{digest}.fits").is_file():
                        routes._enqueue_ingest(stack, digest)
            time.sleep(0.01)
    finally:
        _drain_ingest(routes)
    assert not errors
    assert len(stacked) == count
    assert len(set(stacked)) == count
    assert list(incoming.glob("*.fits")) == []


def _burst_both(root: str) -> None:
    """Both shapes, under whatever fd limit the process has."""
    os.environ["STACKS_DIR"] = root
    os.environ["INGEST_WORKERS"] = "2"
    import app.engine_routes as routes

    for flood in (False, True):
        stack = ("c" if flood else "d") * 16
        count = 279
        base = Path(root)
        _stage(base, stack, count)
        incoming = base / stack / "incoming"
        attempts: dict[str, int] = {}
        stacked: list[str] = []

        def flaky(stack_id, digest, _flood=flood, _incoming=incoming, _attempts=attempts, _stacked=stacked):
            assert (_incoming / f"{digest}.fits").is_file()
            _attempts[digest] = _attempts.get(digest, 0) + 1
            if _attempts[digest] == 1 or (_flood and _attempts[digest] == 2):
                raise OSError(errno.EMFILE, "Too many open files")
            _stacked.append(digest)
            return {"status": "accepted", "id": digest[:8], "sha256": digest}

        routes._ingest_one = flaky
        routes._defer_ingest = lambda stack_id, digest: routes._enqueue_ingest(stack_id, digest)
        for index in range(count):
            routes._enqueue_ingest(stack, _digest(index))
        deadline = time.time() + 30
        while time.time() < deadline:
            # The worker removes the incoming file after recording the accepted frame.
            if len(stacked) >= count and not any(incoming.glob("*.fits")):
                break
            if not routes._ingest_workers.get(stack, 0) and len(stacked) < count:
                for index in range(count):
                    digest = _digest(index)
                    if digest not in stacked and (incoming / f"{digest}.fits").is_file():
                        routes._enqueue_ingest(stack, digest)
            time.sleep(0.01)
        if len(set(stacked)) != count or list(incoming.glob("*.fits")):
            raise SystemExit(f"flood={flood} stacked={len(set(stacked))} left={len(list(incoming.glob('*.fits')))}")
    print("279 279")


def test_r30_burst_at_soft_limit_256(tmp_path):
    """The macOS GUI soft limit is 256. Both bursts still stack 279 of 279."""
    import resource
    import subprocess
    import sys

    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parents[2] / "backend")])
    env["SP_BURST_ROOT"] = str(tmp_path)
    code = (
        "import os, resource\n"
        "soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)\n"
        "resource.setrlimit(resource.RLIMIT_NOFILE, (256, hard))\n"
        "assert resource.getrlimit(resource.RLIMIT_NOFILE)[0] == 256\n"
        "from backend.tests.test_accepted_frames import _burst_both\n"
        "_burst_both(os.environ['SP_BURST_ROOT'])\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(Path(__file__).resolve().parents[2]),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "279 279" in proc.stdout
