"""QA d1df8a5 re-pass: uvicorn died with SIGBUS during an F-2 member-master run; after the restart,
GET /masters/members returned 500 every time with EOFError "No data left in file" from
np.load(..., mmap_mode="r") in group_metrics (engine/session.py) on a truncated master_linear.npy.

Masters are now written atomically (temp + flush/fsync + os.replace + fsync dir). Readers treat a
truncated or unreadable master as missing, quarantine it, queue a rebuild, and the GET returns 200.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from app import engine_routes
from app.engine.session import StackSession

from test_member_masters import H, _built, _up, client, party  # noqa: F401


def _group_npy(sid: str) -> Path:
    s = StackSession(engine_routes.stacks_root() / sid)
    ch = s.primary_channel()
    assert ch, "party fixture should have a primary channel"
    return s._channel_dir(ch) / "master_linear.npy"


def _member_npy(sid: str, member: str, channel: str = "color") -> Path:
    return StackSession(engine_routes.stacks_root() / sid)._member_dir(member, channel) / "master_linear.npy"


def _truncate(path: Path, keep: int = 64) -> None:
    data = path.read_bytes()
    assert len(data) > keep, path
    path.write_bytes(data[:keep])


def test_truncated_group_master_get_returns_200_and_queues_a_rebuild(client, party):
    _built(client, party, "amy")
    path = _group_npy(party)
    assert path.is_file() and path.stat().st_size > 64
    _truncate(path)
    r = client.get(f"/api/stacks/{party}/masters/members", headers=H("amy"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["group"].get("has_master") is False
    assert not path.exists()  # quarantined, not left for the next mmap to SIGBUS
    assert (path.with_name(path.name + ".corrupt")).is_file()
    with engine_routes._integrate_state_lock:
        st = engine_routes._integrate_state.get(party) or {}
        assert st.get("pending") or st.get("running"), st
    engine_routes.wait_integrations()
    again = client.get(f"/api/stacks/{party}/masters/members", headers=H("amy"))
    assert again.status_code == 200, again.text
    assert again.json()["group"].get("has_master") is True
    np.load(path)  # readable again


def test_truncated_member_master_get_returns_200_and_queues_that_member(client, party):
    _built(client, party, "amy")
    path = _member_npy(party, "justin")
    assert path.is_file()
    _truncate(path)
    r = client.get(f"/api/stacks/{party}/masters/members", headers=H("amy"))
    assert r.status_code == 200, r.text
    rows = {m["member"]: m for m in r.json()["members"]}
    assert rows["justin"]["state"] in ("queued", "running")
    assert rows["justin"]["channels"]["color"]["has_master"] is False
    assert not path.exists()
    engine_routes.wait_member_masters()
    again = {m["member"]: m for m in client.get(f"/api/stacks/{party}/masters/members", headers=H("amy")).json()["members"]}
    assert again["justin"]["state"] == "ready" and again["justin"]["channels"]["color"]["has_master"]


def test_crash_mid_rewrite_leaves_the_previous_master_intact(client, party, monkeypatch):
    """A crash while rewriting the group master must not truncate the file already on disk.

    On d1df8a5, _integrate_channel called np.save(dest), which truncates dest on open. After the fix,
    np.save only sees a temp file; a crash then leaves dest unchanged.
    """
    _built(client, party, "amy")
    s = StackSession(engine_routes.stacks_root() / party)
    path = _group_npy(party)
    before = path.read_bytes()
    old = np.load(path)
    real = np.save

    def boom(file, arr, *a, **k):
        name = Path(file if not hasattr(file, "write") else (getattr(file, "name", None) or ""))
        if name.name == "master_linear.npy":
            path.write_bytes(b"\x93NUMPY")  # what in-place np.save does to dest on open
            raise OSError("simulated crash mid-write")
        if "master_linear.npy" in name.name:
            raise OSError("simulated crash mid-write")
        return real(file, arr, *a, **k)

    monkeypatch.setattr(np, "save", boom)
    monkeypatch.setattr("app.engine.session.np.save", boom)
    monkeypatch.setattr("app.engine.outputs.np.save", boom)
    with pytest.raises(OSError, match="simulated crash mid-write"):
        from app.engine.integrate import IntegrationParams
        s._integrate_channel(s.primary_channel(), IntegrationParams.from_dict(s.m["integration"]))
    assert path.read_bytes() == before
    assert np.array_equal(np.load(path), old)


def test_write_npy_atomic_survives_a_crash_before_replace(tmp_path, monkeypatch):
    from app.engine.outputs import load_master_npy, npy_complete, write_npy_atomic

    path = tmp_path / "master_linear.npy"
    write_npy_atomic(path, np.arange(64, dtype=np.float32))
    before = path.read_bytes()
    import os
    real_replace = os.replace

    def crash_replace(src, dst, *a, **k):
        if Path(dst) == path:
            raise OSError("simulated crash before replace")
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", crash_replace)
    monkeypatch.setattr("app.engine.outputs.os.replace", crash_replace)
    with pytest.raises(OSError, match="simulated crash before replace"):
        write_npy_atomic(path, np.ones(64, dtype=np.float32))
    assert path.read_bytes() == before
    assert npy_complete(path)
    assert load_master_npy(path) is not None

    _truncate(path, 40)
    assert load_master_npy(path) is None
    assert not path.exists()
    assert (tmp_path / "master_linear.npy.corrupt").is_file()
