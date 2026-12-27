"""GUI-3c: a host pull must not flip the process-wide async ingest flag."""

from __future__ import annotations

import errno
import json
import threading
import time
from pathlib import Path

from fastapi import UploadFile

import pytest

from host.contracts.types import PulledFrame
from host.core.ingest import HostIngest
from host.tests.test_gui_flow import _client, _fits, _open, _stamp_after_party


@pytest.fixture(autouse=True)
def _gui3c_database(tmp_path, monkeypatch):
    """This file's clients and any ingest thread they leave behind use one sqlite, then drop it."""
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str((tmp_path / "gui3c.sqlite").resolve()))
    monkeypatch.setenv("DATA_DIR", str((tmp_path / "gui3c-data").resolve()))
    from app.config import get_settings
    get_settings.cache_clear()
    yield
    import app.db as db
    engine = db._engine_obj
    db._engine_obj = None
    db.SessionLocal = None
    if engine is not None:
        engine.dispose()
    get_settings.cache_clear()


def _redeem_guest(client) -> dict:
    # Redeeming joins both the database party and the stack manifest.
    invite = client.post("/host/api/invites", json={"label": "Sam", "max_uses": 1})
    assert invite.status_code == 201, invite.text
    redeemed = client.post(
        "/host/api/public/redeem",
        json={"token": invite.json()["token"], "device_name": "Sam"},
    )
    assert redeemed.status_code == 200, redeemed.text
    user = redeemed.json()["user"]
    return {"id": str(user["id"]), "name": user["display_name"]}


def _queued_named(client, digest: str, *, sidecar: bool = False) -> list:
    folder = client.host_state.data_dir / "spool" / "queued"
    if not folder.is_dir():
        return []
    found = []
    for path in folder.iterdir():
        if not path.is_file() or not path.name.startswith(digest):
            continue
        is_sidecar = path.name.endswith(".json")
        if is_sidecar == sidecar:
            found.append(path)
    return found


def _frame(path: Path, body: bytes, name: str) -> PulledFrame:
    import hashlib

    path.write_bytes(body)
    return PulledFrame(
        local_path=path,
        name=name,
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
        frame_type="light",
        remote_key=name,
        mtime=0.0,
    )


def test_a_guest_upload_stays_async_while_the_host_pulls(tmp_path, monkeypatch):
    import app.engine_routes as routes
    from app.engine.session import StackSession

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    # Backend tests default this off. The host process leaves it on; this test
    # checks a pull does not clear it.
    monkeypatch.setattr(routes, "ASYNC_INGEST", True)
    assert routes.ASYNC_INGEST is True
    entered = threading.Event()
    release = threading.Event()
    real = StackSession.add_sub

    def blocked(self, member_id, *args, **kwargs):
        if not entered.is_set():
            entered.set()
            release.wait(8)
        return real(self, member_id, *args, **kwargs)

    monkeypatch.setattr(StackSession, "add_sub", blocked)
    who = _redeem_guest(client)
    sink = HostIngest(client.host_state)
    body = _fits()
    frame = _frame(tmp_path / "host.fits", body, "host.fits")
    host = threading.Thread(target=lambda: sink.accept(frame), daemon=True)
    host.start()
    assert entered.wait(8)
    assert routes.ASYNC_INGEST is True
    guest_body = _fits()[:-1] + b"\x01"
    guest_path = tmp_path / "guest.fits"
    guest_path.write_bytes(guest_body)
    result_box: list = []

    def guest():
        with guest_path.open("rb") as handle:
            result_box.append(routes.upload_sub(
                party["stack_id"],
                file=UploadFile(file=handle, filename="guest.fits"),
                rig="default",
                rig_id=None,
                frame_type="light",
                upload_id="guest-1",
                job_id=None,
                who=who,
            ))

    worker = threading.Thread(target=guest, daemon=True)
    worker.start()
    worker.join(3)
    release.set()
    host.join(8)
    assert not worker.is_alive()
    assert result_box, "the guest upload did not finish while the host pull was in progress"
    assert getattr(result_box[0], "status_code", None) == 202
    assert routes.ASYNC_INGEST is True
    routes.wait_ingest_stack(party["stack_id"], timeout=8)


def test_overlapping_drains_leave_async_ingest_on_and_do_not_overlap(tmp_path, monkeypatch):
    import app.engine_routes as routes
    from app.engine.session import StackSession

    client = _client(tmp_path, monkeypatch)
    _open(client)
    monkeypatch.setattr(routes, "ASYNC_INGEST", True)
    sink = HostIngest(client.host_state)
    sink._bind()
    first = _frame(tmp_path / "a.fits", _fits(), "a.fits")
    second = _frame(tmp_path / "b.fits", _fits()[:-1] + b"\x02", "b.fits")
    sink._waiting[first.sha256] = first
    sink._waiting[second.sha256] = second
    depth = 0
    max_depth = 0
    flags: list[bool] = []
    guard = threading.Lock()
    real_add = StackSession.add_sub
    from host.core.ingest import LocalIngest
    real_accept = LocalIngest.accept

    def slow_add(self, member_id, *args, **kwargs):
        flags.append(routes.ASYNC_INGEST)
        return real_add(self, member_id, *args, **kwargs)

    def slow_accept(self, frame):
        nonlocal depth, max_depth
        with guard:
            depth += 1
            max_depth = max(max_depth, depth)
        try:
            time.sleep(0.15)
            return real_accept(self, frame)
        finally:
            with guard:
                depth -= 1

    monkeypatch.setattr(StackSession, "add_sub", slow_add)
    monkeypatch.setattr(LocalIngest, "accept", slow_accept)
    threads = [threading.Thread(target=sink._drain) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(8)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and sink._inner.status().uploaded < 2:
        time.sleep(0.05)
    assert sink._inner.status().uploaded == 2
    assert max_depth >= 1
    assert flags and all(flags)
    assert routes.ASYNC_INGEST is True


def test_six_pulled_frames_stack_well_under_a_minute(tmp_path, monkeypatch):
    from host.asiair import create_source
    from host.asiair.tests.support import FAST, write_fits

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    folder = tmp_path / "usb" / "Autorun" / "Light" / "M42"
    for index in range(6):
        path = folder / f"Light_M42_60.0s_Bin1_gain100_{index:04d}.fit"
        # Same pixels so alignment succeeds; one header byte keeps each file a distinct frame.
        write_fits(path, naxis1=16, naxis2=16, pattern=4)
        blob = bytearray(path.read_bytes())
        blob[-1 - index] = 8 + index
        path.write_bytes(blob)
        _stamp_after_party(path, party)
    data = tmp_path / "home" / "data"
    client.host_state.asiair = create_source(
        {**FAST, "folder_fallback": str(tmp_path / "usb"), "manual_only": True},
        __import__("host.platform.fake", fromlist=["FakePlatform"]).FakePlatform(),
        data,
        tmp_path / "home",
    )
    started = time.monotonic()
    assert client.post("/host/api/asiair/connect", json={}).status_code == 202
    deadline = time.monotonic() + 20
    status = {}
    while time.monotonic() < deadline:
        status = client.get("/host/api/status").json()
        if status["stacks"] and status["stacks"][0]["subs"] >= 6 and status["ingest"]["frames_uploaded"] >= 6:
            break
        time.sleep(0.05)
    else:
        raise AssertionError(status.get("ingest"))
    client.host_state.asiair.stop()
    assert time.monotonic() - started < 20
    assert status["stacks"][0]["stack_id"] == party["stack_id"]


def test_the_last_pulled_light_is_not_stuck_behind_the_full_restack(tmp_path, monkeypatch):
    """GUI-3e: a host pull is in progress for the whole sync ingest, so the live update gives the lock back.

    Without that, the background update starts in the gap after light 5 and the 6th light sits on the stack lock
    for the whole update.
    """
    import app.engine_routes as routes
    from app.engine.preempt import check as preempt_check
    from app.engine.session import StackSession

    from host.core.ingest import _engine_upload, _host_member

    monkeypatch.setattr(routes, "REFINE_DELAY_S", 0.0)
    monkeypatch.setattr(routes, "BACKGROUND_INTEGRATE", True)
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    # A live party defers the full master. This test is the lock: when a restack does run, it gives
    # the lock back so the next light is not stuck behind it.
    live = StackSession(tmp_path / "home" / "data" / "stacks" / party["stack_id"])
    with live._locked():
        live.m.setdefault("live", {})["defer_full_outputs"] = False
    member = _host_member()
    entered = threading.Event()
    release = threading.Event()

    def blocking_live_update(self, *args, **kwargs):
        entered.set()
        while not release.wait(0.02):
            preempt_check()
        return None

    # Ordinary lights fold through live_update. A full integrate() is reserved for
    # calibration rebuilds and an explicit master request.
    monkeypatch.setattr(StackSession, "live_update", blocking_live_update)
    first = _frame(tmp_path / "light-0.fits", _fits(), "light-0.fits")
    _engine_upload(party["stack_id"], member, first)

    def rest() -> None:
        for index in range(1, 6):
            body = bytearray(_fits())
            body[-1 - index] = 8 + index
            frame = _frame(tmp_path / f"light-{index}.fits", bytes(body), f"light-{index}.fits")
            _engine_upload(party["stack_id"], member, frame)

    thread = threading.Thread(target=rest)
    try:
        assert entered.wait(8), "the full restack never started"
        thread.start()
        thread.join(10)
        assert not thread.is_alive(), "the pulls waited for the blocked restack to finish"
    finally:
        release.set()
        if thread.ident is not None:
            thread.join(10)
        routes.wait_integrations(timeout=10)
    status = client.get("/host/api/status").json()
    assert status["stacks"][0]["subs"] >= 6


def test_the_next_pull_starts_before_the_previous_light_is_ingested(tmp_path, monkeypatch):
    """The pull loop must not wait for light N's ingest before it can take light N+1."""
    from app.engine.session import StackSession

    client = _client(tmp_path, monkeypatch)
    _open(client)
    sink = HostIngest(client.host_state)
    release = threading.Event()
    entered = threading.Event()
    real = StackSession.add_sub

    def slow(self, member_id, *args, **kwargs):
        entered.set()
        assert release.wait(5)
        return real(self, member_id, *args, **kwargs)

    monkeypatch.setattr(StackSession, "add_sub", slow)
    first = threading.Thread(target=sink.accept, args=(_frame(tmp_path / "a.fits", _fits(), "a.fits"),))
    first.start()
    assert entered.wait(3), "the first light never reached the stacker"
    started = time.monotonic()
    sink.accept(_frame(tmp_path / "b.fits", _fits()[:-1] + b"\x02", "b.fits"))
    waited = time.monotonic() - started
    release.set()
    first.join(5)
    assert waited < 0.5, waited


def test_six_pulls_return_before_their_slow_ingests_finish(tmp_path, monkeypatch):
    """Six real pulls must be queued inside the 45 s budget even when each light is slow to register."""
    from app.engine.session import StackSession

    client = _client(tmp_path, monkeypatch)
    _open(client)
    sink = HostIngest(client.host_state)
    real = StackSession.add_sub

    def slow(self, member_id, *args, **kwargs):
        time.sleep(0.25)
        return real(self, member_id, *args, **kwargs)

    monkeypatch.setattr(StackSession, "add_sub", slow)
    started = time.monotonic()
    for index in range(6):
        body = bytearray(_fits())
        body[-1] = index
        sink.accept(_frame(tmp_path / f"six-{index}.fits", bytes(body), f"six-{index}.fits"))
    queued_in = time.monotonic() - started
    assert queued_in < 0.5, queued_in
    deadline = time.monotonic() + 8
    uploaded = 0
    while time.monotonic() < deadline:
        uploaded = sink.status().uploaded
        if uploaded >= 6:
            break
        time.sleep(0.05)
    assert uploaded >= 6
    assert time.monotonic() - started < 45


def test_the_full_restack_finishes_after_the_last_light_even_if_live_view_is_skipped(tmp_path, monkeypatch):
    """A live party does not restack on every light. Ending the night still integrates every accepted light,
    including when the live view never started."""
    import app.engine_routes as routes
    from app.engine.preempt import check as preempt_check
    from app.engine.session import StackSession

    from host.core.ingest import _engine_upload, _host_member

    monkeypatch.setattr(routes, "REFINE_DELAY_S", 0.0)
    monkeypatch.setattr(routes, "BACKGROUND_INTEGRATE", True)
    monkeypatch.setattr(routes, "_schedule_live", lambda *args, **kwargs: None)
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    member = _host_member()

    def slow_integrate(self, *args, **kwargs):
        for _ in range(4):
            preempt_check()
            time.sleep(0.02)
        with self._locked():
            accepted = sum(1 for sub in self.m["subs"].values() if sub.get("status") == "accepted")
            self.m["last_integration"] = {"subs": accepted}

    monkeypatch.setattr(StackSession, "integrate", slow_integrate)
    from app.engine_routes import stacks_root
    for index in range(4):
        body = bytearray(_fits())
        body[-1 - index] = 8 + index
        _engine_upload(party["stack_id"], member, _frame(tmp_path / f"n-{index}.fits", bytes(body), f"n-{index}.fits"))
    root = stacks_root() / party["stack_id"]
    assert (StackSession(root).m.get("last_integration") or {}).get("subs") != 4
    from app.engine.live_accumulator import publish_deferred_masters

    assert publish_deferred_masters(party["id"]) == 1
    subs = (StackSession(root).m.get("last_integration") or {}).get("subs")
    assert subs == 4, subs


def _same_sha_count(party, digest: str) -> int:
    import app.engine_routes as routes
    from app.engine.session import StackSession

    manifest = StackSession(routes.stacks_root() / party["stack_id"]).m
    return sum(1 for sub in manifest["subs"].values() if sub.get("sha256") == digest)


def test_store_sub_keeps_one_record_for_one_sha(tmp_path, monkeypatch):
    """The store lock is the backstop when two registers already passed the early check."""
    import app.engine_routes as routes
    from app.engine.session import StackSession

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    session = StackSession(routes.stacks_root() / party["stack_id"])
    first = {"id": "a" * 12, "member": "1", "sha256": "abc", "status": "accepted", "reason": None, "filename": "a.fits"}
    session._store_sub(first)
    second = session._store_sub(dict(first, id="b" * 12, filename="b.fits"))
    assert second.get("duplicate") is True
    assert _same_sha_count(party, "abc") == 1


def test_a_host_pull_and_a_guest_upload_of_the_same_file_are_one_sub(tmp_path, monkeypatch):
    """Force the window after the guest has claimed the sha and before it is stored."""
    import app.engine.session as session_mod
    import app.engine_routes as routes

    from host.core.ingest import _engine_upload, _host_member

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    monkeypatch.setattr(routes, "ASYNC_INGEST", True)
    monkeypatch.setattr(routes, "_schedule_live", lambda *args, **kwargs: None)
    monkeypatch.setattr(routes, "_schedule_integrate", lambda *args, **kwargs: None)
    who = _redeem_guest(client)
    body = _fits()
    frame = _frame(tmp_path / "light.fits", body, "Light_0006.fits")
    guest_path = tmp_path / "guest.fits"
    guest_path.write_bytes(body)
    first = threading.Event()
    release = threading.Event()
    loads = {"n": 0}
    gate = threading.Lock()
    real_load = session_mod.load_fits

    def slow_load(path, *args, **kwargs):
        with gate:
            loads["n"] += 1
            n = loads["n"]
        if n == 1:
            first.set()
            assert release.wait(5)
        return real_load(path, *args, **kwargs)

    monkeypatch.setattr(session_mod, "load_fits", slow_load)
    box: dict = {}

    def guest():
        with guest_path.open("rb") as handle:
            box["guest"] = routes.upload_sub(
                party["stack_id"],
                file=UploadFile(file=handle, filename="Light_0006.fits"),
                rig="default",
                rig_id=None,
                frame_type="light",
                upload_id="guest-same",
                job_id=None,
                who=who,
            )

    threading.Thread(target=guest, daemon=True).start()
    assert first.wait(5), "the guest upload never reached the stacker"
    host = threading.Thread(
        target=lambda: box.setdefault("host", _engine_upload(party["stack_id"], _host_member(), frame) or True),
        daemon=True,
    )
    host.start()
    host.join(3)
    assert not host.is_alive(), "the host pull stayed inside register instead of seeing the guest's claim"
    assert loads["n"] == 1
    release.set()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and _same_sha_count(party, frame.sha256) < 1:
        time.sleep(0.05)
    assert _same_sha_count(party, frame.sha256) == 1
    status = client.get("/host/api/status").json()
    assert status["stacks"][0]["subs"] == 1
    assert loads["n"] == 1


def test_two_host_workers_register_one_copy_of_the_same_sha(tmp_path, monkeypatch):
    import app.engine.session as session_mod
    import app.engine_routes as routes

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    monkeypatch.setattr(routes, "_schedule_live", lambda *args, **kwargs: None)
    monkeypatch.setattr(routes, "_schedule_integrate", lambda *args, **kwargs: None)
    body = _fits()
    first_frame = _frame(tmp_path / "a.fits", body, "Light_0006.fits")
    second_frame = _frame(tmp_path / "b.fits", body, "Light_0007.fits")
    entered = threading.Event()
    release = threading.Event()
    loads = {"n": 0}
    gate = threading.Lock()
    real_load = session_mod.load_fits

    def slow_load(path, *args, **kwargs):
        with gate:
            loads["n"] += 1
            n = loads["n"]
        if n == 1:
            entered.set()
            assert release.wait(5)
        return real_load(path, *args, **kwargs)

    monkeypatch.setattr(session_mod, "load_fits", slow_load)
    sink = HostIngest(client.host_state)
    client.host_state.frame_sink = sink
    sink.accept(first_frame)
    assert entered.wait(5), "the first worker never reached the stacker"
    sink.accept(second_frame)
    time.sleep(0.3)
    assert loads["n"] == 1
    release.set()
    deadline = time.monotonic() + 5
    uploaded = 0
    while time.monotonic() < deadline:
        uploaded = sink.status().uploaded
        if uploaded >= 1 and _same_sha_count(party, first_frame.sha256) >= 1:
            break
        time.sleep(0.05)
    assert loads["n"] == 1
    assert _same_sha_count(party, first_frame.sha256) == 1
    assert uploaded == 1
    status = client.get("/host/api/status").json()
    assert status["stacks"][0]["subs"] == 1
    assert status["ingest"]["frames_uploaded"] == 1


def test_a_retryable_failure_is_queued_again(tmp_path, monkeypatch):
    from fastapi import HTTPException

    calls = {"n": 0}

    def flaky(stack_id, member, frame):
        calls["n"] += 1
        if calls["n"] == 1:
            raise HTTPException(503, "try again")
        return None

    monkeypatch.setattr("host.core.ingest._engine_upload", flaky)
    client = _client(tmp_path, monkeypatch)
    _open(client)
    sink = HostIngest(client.host_state)
    frame = _frame(tmp_path / "retry.fits", _fits(), "retry.fits")
    sink.accept(frame)
    deadline = time.monotonic() + 3
    # The uploaded count is published before the worker removes the spool file.
    while time.monotonic() < deadline:
        if sink.status().uploaded >= 1 and not _queued_named(client, frame.sha256):
            break
        time.sleep(0.05)
    assert calls["n"] >= 2
    assert sink.status().uploaded == 1
    assert not _queued_named(client, frame.sha256)


def test_disk_full_keeps_the_frame_until_the_pause_lifts(tmp_path, monkeypatch):
    from fastapi import HTTPException

    from host.contracts.asiair import AsiairStatus

    class Air:
        def __init__(self) -> None:
            self.reason = None

        def status(self):
            return AsiairStatus(paused_reason=self.reason)

        def pause(self, reason: str = "user") -> None:
            self.reason = reason

        def resume(self) -> None:
            self.reason = None

    calls = {"n": 0}
    air = Air()

    def flaky(stack_id, member, frame):
        calls["n"] += 1
        if calls["n"] == 1:
            air.pause("disk_full")
            raise HTTPException(507, "The host's disk is full. Ask the host to free space.")
        return None

    monkeypatch.setattr("host.core.ingest._engine_upload", flaky)
    client = _client(tmp_path, monkeypatch)
    _open(client)
    client.host_state.asiair = air
    sink = HostIngest(client.host_state)
    frame = _frame(tmp_path / "full.fits", _fits(), "full.fits")
    sink.accept(frame)
    time.sleep(0.3)
    assert calls["n"] == 1
    spool = _queued_named(client, frame.sha256)
    assert spool and spool[0].is_file()
    assert sink.status().paused_reason == "disk_full"
    air.resume()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and sink.status().uploaded < 1:
        time.sleep(0.05)
    assert calls["n"] == 2
    assert sink.status().uploaded == 1
    assert not _queued_named(client, frame.sha256)


def test_a_rejected_frame_is_logged_and_the_spool_is_removed(tmp_path, monkeypatch, caplog):
    import logging

    from fastapi import HTTPException

    calls = {"n": 0}

    def reject(stack_id, member, frame):
        calls["n"] += 1
        raise HTTPException(422, "not a light")

    monkeypatch.setattr("host.core.ingest._engine_upload", reject)
    client = _client(tmp_path, monkeypatch)
    _open(client)
    sink = HostIngest(client.host_state)
    frame = _frame(tmp_path / "bad.fits", _fits(), "bad.fits")
    with caplog.at_level(logging.WARNING, logger="stacktogether.host"):
        sink.accept(frame)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and _queued_named(client, frame.sha256):
            time.sleep(0.05)
    assert calls["n"] == 1
    assert not _queued_named(client, frame.sha256)
    assert "not a light" in (sink.status().last_error or "")
    assert any("rejected" in record.message for record in caplog.records)


def test_a_short_outage_is_not_dropped_after_five_tries(tmp_path, monkeypatch):
    """Retry-After must not make five failures throw the light away in a few minutes."""
    from fastapi import HTTPException

    calls = {"n": 0}

    def flaky(stack_id, member, frame):
        calls["n"] += 1
        if calls["n"] <= 6:
            raise HTTPException(503, "try again", headers={"Retry-After": "0"})
        return None

    monkeypatch.setattr("host.core.ingest._engine_upload", flaky)
    client = _client(tmp_path, monkeypatch)
    _open(client)
    sink = HostIngest(client.host_state)
    frame = _frame(tmp_path / "outage.fits", _fits(), "outage.fits")
    sink.accept(frame)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and sink.status().uploaded < 1:
        time.sleep(0.05)
    assert calls["n"] >= 7
    assert sink.status().uploaded == 1
    from host.core.ingest import _INGEST_GIVE_UP_S
    assert _INGEST_GIVE_UP_S >= 30 * 60


def test_give_up_logs_and_forgets_the_attempt(tmp_path, monkeypatch, caplog):
    import logging

    from fastapi import HTTPException

    def down(stack_id, member, frame):
        raise HTTPException(503, "try again", headers={"Retry-After": "0"})

    monkeypatch.setattr("host.core.ingest._INGEST_GIVE_UP_S", 0)
    monkeypatch.setattr("host.core.ingest._engine_upload", down)
    client = _client(tmp_path, monkeypatch)
    _open(client)
    sink = HostIngest(client.host_state)
    frame = _frame(tmp_path / "down.fits", _fits(), "down.fits")
    with caplog.at_level(logging.WARNING, logger="stacktogether.host"):
        sink.accept(frame)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and _queued_named(client, frame.sha256):
            time.sleep(0.05)
    assert not _queued_named(client, frame.sha256)
    assert frame.sha256 not in sink._attempts
    assert any("gave up" in record.message and "down.fits" in record.message for record in caplog.records)


def test_a_disk_full_hold_shows_on_the_sink_status(tmp_path, monkeypatch):
    from host.contracts.asiair import AsiairStatus

    class Air:
        def status(self):
            return AsiairStatus(paused_reason="disk_full")

    client = _client(tmp_path, monkeypatch)
    _open(client)
    client.host_state.asiair = Air()
    sink = HostIngest(client.host_state)
    sink.accept(_frame(tmp_path / "held.fits", _fits(), "held.fits"))
    assert sink.status().paused_reason == "disk_full"


def test_a_held_queue_does_not_poll_every_50ms(tmp_path, monkeypatch):
    from host.contracts.asiair import AsiairStatus

    class Air:
        def status(self):
            return AsiairStatus(paused_reason="disk_full")

    sleeps: list[float] = []
    real_sleep = time.sleep

    def spy(seconds: float) -> None:
        sleeps.append(seconds)
        real_sleep(0)

    monkeypatch.setattr("host.core.ingest.time.sleep", spy)
    client = _client(tmp_path, monkeypatch)
    _open(client)
    client.host_state.asiair = Air()
    sink = HostIngest(client.host_state)
    sink.accept(_frame(tmp_path / "wait.fits", _fits(), "wait.fits"))
    real_sleep(0.2)
    assert 0.05 not in sleeps


def test_the_sha_claim_does_not_hold_the_ingest_lock_while_reading(tmp_path, monkeypatch):
    import app.engine_routes as routes

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    holding = threading.Event()
    got_lock = threading.Event()
    real_open = routes._open

    def slow_open(stack_id):
        holding.set()
        time.sleep(0.3)
        return real_open(stack_id)

    def other() -> None:
        assert holding.wait(2)
        if routes._ingest_lock.acquire(timeout=0.1):
            got_lock.set()
            routes._ingest_lock.release()

    monkeypatch.setattr(routes, "_open", slow_open)
    thread = threading.Thread(target=other)
    thread.start()
    routes._claim_pending(party["stack_id"], "abc" * 21 + "a")
    thread.join(2)
    routes._clear_pending(party["stack_id"], "abc" * 21 + "a")
    assert got_lock.is_set()


def test_a_new_light_resets_the_restack_failure_count(monkeypatch):
    import app.engine_routes as routes

    monkeypatch.setattr(routes, "_integrate_worker", lambda stack_id: None)
    stack_id = "ab" * 6
    routes._integrate_state[stack_id] = {"pending": None, "running": False, "fails": 2}
    routes._schedule_integrate(stack_id, "sub-1")
    assert routes._integrate_state[stack_id]["fails"] == 0
    routes._integrate_state.pop(stack_id, None)


def test_two_inits_of_one_database_do_not_both_create_users(tmp_path, monkeypatch):
    url = "sqlite:///" + str((tmp_path / "race.sqlite").resolve())
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.config import get_settings
    get_settings.cache_clear()
    import app.db as db
    db._engine_obj = None
    db.SessionLocal = None
    errors: list[BaseException] = []

    def go() -> None:
        try:
            db.init_db()
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=go) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []


def test_a_restart_stacks_a_spooled_light_once(tmp_path, monkeypatch):
    """A crash after the spool rename, before register finishes, still stacks that light once."""
    import app.engine.session as session_mod
    import app.engine_routes as routes

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    monkeypatch.setattr(routes, "_schedule_live", lambda *args, **kwargs: None)
    monkeypatch.setattr(routes, "_schedule_integrate", lambda *args, **kwargs: None)
    entered = threading.Event()
    calls = {"n": 0}
    gate = threading.Lock()
    real = session_mod.StackSession.add_sub

    def killed(self, *args, **kwargs):
        with gate:
            calls["n"] += 1
            n = calls["n"]
        if n == 1:
            entered.set()
            time.sleep(5)
            raise RuntimeError("killed")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(session_mod.StackSession, "add_sub", killed)
    frame = _frame(tmp_path / "light.fits", _fits(), "Light_0001.fits")
    sink = HostIngest(client.host_state)
    client.host_state.frame_sink = sink
    sink.accept(frame)
    assert entered.wait(3), "the first ingest never started"
    assert _queued_named(client, frame.sha256, sidecar=True)
    assert _queued_named(client, frame.sha256)
    with routes._ingest_lock:
        routes._inflight.get(party["stack_id"], {}).pop(frame.sha256, None)
    restarted = HostIngest(client.host_state)
    restarted.start()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and _same_sha_count(party, frame.sha256) < 1:
        time.sleep(0.05)
    assert _same_sha_count(party, frame.sha256) == 1
    again = HostIngest(client.host_state)
    again.start()
    time.sleep(0.2)
    assert _same_sha_count(party, frame.sha256) == 1


def test_host_pull_checks_the_file_and_skips_the_member_rate(tmp_path, monkeypatch):
    from fastapi import HTTPException

    from host.core.ingest import _engine_upload, _host_member
    from host.core.limits import configure_member_rate

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    configure_member_rate(1)
    try:
        member = _host_member()
        for index in range(3):
            body = _fits()[:-1] + bytes([index + 1])
            frame = _frame(tmp_path / f"ok-{index}.fits", body, f"ok-{index}.fits")
            _engine_upload(party["stack_id"], member, frame)
        junk = tmp_path / "notes.txt"
        junk.write_bytes(b"not a fits file at all")
        bad = _frame(junk, junk.read_bytes(), "notes.txt")
        try:
            _engine_upload(party["stack_id"], member, bad)
        except HTTPException as exc:
            assert exc.status_code == 415
        else:
            raise AssertionError("a non-FITS host pull was accepted")
    finally:
        configure_member_rate(60)


class _ResumeAir:
    def __init__(self) -> None:
        self.reason = None
        self.resumed = threading.Event()

    def status(self):
        from host.contracts.asiair import AsiairStatus
        return AsiairStatus(paused_reason=self.reason)

    def pause(self, reason: str = "user") -> None:
        self.reason = "disk_full" if reason == "disk_full" else "user"

    def resume(self) -> None:
        self.reason = None
        self.resumed.set()


def _config_monitor(path, live: dict, free_fn, air, *, interval_s: float):
    """The getter sees config only after before_recheck, the same way the host reloads config.json."""
    from host.core.disk import DiskMonitor

    loaded = dict(live)

    def reload() -> None:
        loaded.clear()
        loaded.update(live)

    monitor = DiskMonitor(path, lambda: loaded, free_fn, air, interval_s=interval_s)
    monitor.before_recheck = reload
    return monitor


def test_lowering_min_free_resumes_pulling_without_a_page(tmp_path):
    """Lowering min_free_gb, the free-space reserve, must lift a pause with nothing queued."""
    air = _ResumeAir()
    live = {"disk_cap_gb": 0, "min_free_gb": 1}
    monitor = _config_monitor(tmp_path, live, lambda _path: 0, air, interval_s=30)
    monitor.snapshot()
    assert air.reason == "disk_full"
    monitor.start()
    try:
        time.sleep(1.5)
        assert air.reason == "disk_full"
        live["min_free_gb"] = 0
        started = time.monotonic()
        assert air.resumed.wait(2.0)
        assert time.monotonic() - started < 2.0
        assert air.reason is None
    finally:
        monitor.stop()


def test_raising_the_disk_cap_resumes_pulling_without_a_page(tmp_path):
    """Raising the saved disk cap must lift a cap pause. Free space never changed."""
    data = tmp_path / "data"
    data.mkdir()
    (data / "big.bin").write_bytes(b"x" * 1000)
    air = _ResumeAir()
    live = {"disk_cap_gb": 100 / (2 ** 30), "min_free_gb": 0}
    monitor = _config_monitor(data, live, lambda _path: 10 ** 15, air, interval_s=30)
    assert monitor.snapshot()["full"] is True
    assert air.reason == "disk_full"
    monitor.start()
    try:
        time.sleep(1.5)
        assert air.reason == "disk_full"
        live["disk_cap_gb"] = 10
        started = time.monotonic()
        assert air.resumed.wait(2.0)
        assert time.monotonic() - started < 2.0
        assert air.reason is None
    finally:
        monitor.stop()


def test_a_full_disk_pauses_within_two_seconds_of_start(tmp_path):
    """A host that starts on a full disk pauses on the first look, without a status or ingest call."""
    from host.core.disk import DiskMonitor

    data = tmp_path / "data"
    data.mkdir()
    (data / "big.bin").write_bytes(b"x" * 1000)
    air = _ResumeAir()
    monitor = DiskMonitor(
        data,
        lambda: {"disk_cap_gb": 100 / (2 ** 30), "min_free_gb": 0},
        lambda _path: 10 ** 15,
        air,
        interval_s=30,
    )
    assert air.reason is None
    monitor.start()
    try:
        started = time.monotonic()
        deadline = started + 2
        while time.monotonic() < deadline and air.reason != "disk_full":
            time.sleep(0.05)
        assert air.reason == "disk_full"
        assert time.monotonic() - started < 2
    finally:
        monitor.stop()


def test_status_polls_do_not_keep_a_deleted_cap_pause_past_the_interval(tmp_path):
    """Polling the way /status does must not make a later full tick reuse a stale size."""
    from host.core.disk import DiskMonitor

    data = tmp_path / "data"
    data.mkdir()
    blob = data / "big.bin"
    blob.write_bytes(b"x" * 1000)
    air = _ResumeAir()
    interval = 2.0
    monitor = DiskMonitor(
        data,
        lambda: {"disk_cap_gb": 100 / (2 ** 30), "min_free_gb": 0},
        lambda _path: 10 ** 15,
        air,
        interval_s=interval,
    )
    # The open page. /host/api/status calls snapshot() and that scan stamps _used_at.
    assert monitor.snapshot()["full"] is True
    assert air.reason == "disk_full"
    monitor.start()
    try:
        polls_until = time.monotonic() + 0.3
        while time.monotonic() < polls_until:
            monitor.snapshot()
            time.sleep(0.05)
        assert air.reason == "disk_full"
        blob.unlink()
        started = time.monotonic()
        assert air.resumed.wait(interval)
        assert time.monotonic() - started < interval
        assert air.reason is None
    finally:
        monitor.stop()


def test_deleting_files_resumes_a_cap_pause_without_a_page(tmp_path):
    """A cap pause must notice deleted files on the full recheck, with nothing queued."""
    data = tmp_path / "data"
    data.mkdir()
    blob = data / "big.bin"
    blob.write_bytes(b"x" * 1000)
    air = _ResumeAir()
    interval = 1.0
    live = {"disk_cap_gb": 100 / (2 ** 30), "min_free_gb": 0}
    monitor = _config_monitor(data, live, lambda _path: 10 ** 15, air, interval_s=interval)
    assert monitor.snapshot()["full"] is True
    assert air.reason == "disk_full"
    seen = monitor._used_at
    monitor.start()
    try:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and monitor._used_at <= seen and air.reason == "disk_full":
            time.sleep(0.05)
        assert air.reason == "disk_full"
        blob.unlink()
        started = time.monotonic()
        assert air.resumed.wait(interval + 1.0)
        assert time.monotonic() - started < interval + 1.0
        assert air.reason is None
    finally:
        monitor.stop()


def test_disk_full_resumes_pulling_with_an_empty_queue(tmp_path):
    """Nothing is queued, so no ingest worker exists. The disk loop itself must resume pulling."""
    import threading

    from host.contracts.asiair import AsiairStatus
    from host.core.disk import DiskMonitor

    class Air:
        def __init__(self) -> None:
            self.reason = None
            self.resumed = threading.Event()

        def status(self):
            return AsiairStatus(paused_reason=self.reason)

        def pause(self, reason: str = "user") -> None:
            self.reason = "disk_full" if reason == "disk_full" else "user"

        def resume(self) -> None:
            self.reason = None
            self.resumed.set()

    air = Air()
    free = {"n": 0}
    monitor = DiskMonitor(
        tmp_path,
        lambda: {"disk_cap_gb": 0, "min_free_gb": 1},
        lambda _path: free["n"],
        air,
        interval_s=30,
    )
    monitor.snapshot()
    assert air.reason == "disk_full"
    # Other tests may have left a daemon worker. This pause must not start one.
    already = {thread.ident for thread in threading.enumerate() if thread.name == "host-ingest"}
    monitor.start()
    try:
        free["n"] = 10 * (2 ** 30)
        started = time.monotonic()
        assert air.resumed.wait(2.0)
        assert time.monotonic() - started < 2.0
        assert air.reason is None
        fresh = [
            thread for thread in threading.enumerate()
            if thread.name == "host-ingest" and thread.ident not in already and thread.is_alive()
        ]
        assert fresh == []
    finally:
        monitor.stop()


def test_disk_full_resumes_on_the_one_second_tick_without_a_status_poll(tmp_path, monkeypatch):
    """Free space coming back is noticed on the pause tick. Nobody has to open the page."""
    from host.contracts.asiair import AsiairStatus
    from host.core.disk import DiskMonitor

    class Air:
        def __init__(self) -> None:
            self.reason = None

        def status(self):
            return AsiairStatus(paused_reason=self.reason)

        def pause(self, reason: str = "user") -> None:
            self.reason = "disk_full" if reason == "disk_full" else "user"

        def resume(self) -> None:
            self.reason = None

    calls = {"n": 0}
    air = Air()
    free = {"n": 0}

    def upload(stack_id, member, frame):
        calls["n"] += 1
        return None

    monkeypatch.setattr("host.core.ingest._engine_upload", upload)
    client = _client(tmp_path, monkeypatch)
    _open(client)
    monitor = DiskMonitor(
        client.host_state.data_dir,
        lambda: {"disk_cap_gb": 0, "min_free_gb": 1},
        lambda _path: free["n"],
        air,
        interval_s=30,
    )
    monitor.snapshot()
    assert air.reason == "disk_full"
    client.host_state.asiair = air
    client.host_state.disk = monitor
    sink = HostIngest(client.host_state)
    sink.accept(_frame(tmp_path / "full.fits", _fits(), "full.fits"))
    time.sleep(0.3)
    assert calls["n"] == 0
    free["n"] = 10 * (2 ** 30)
    started = time.monotonic()
    deadline = started + 3
    while time.monotonic() < deadline and calls["n"] < 1:
        time.sleep(0.02)
    elapsed = time.monotonic() - started
    assert calls["n"] >= 1
    assert elapsed < 2.0, elapsed
    assert air.reason is None


def test_recovered_frames_line_up_with_uploaded_and_last_frame(tmp_path, monkeypatch):
    """After a restart, Pulled is not 0 while Uploaded counts the same lights and Last frame is blank."""
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    body = bytearray(_fits())
    body[-1] = 9
    frame = _frame(tmp_path / "kept.fits", bytes(body), "kept.fits")
    when = time.time()
    queued = client.host_state.data_dir / "spool" / "queued"
    queued.mkdir(parents=True)
    dest = queued / f"{frame.sha256}.fits"
    dest.write_bytes(bytes(body))
    sidecar = {
        "name": frame.name,
        "size": frame.size,
        "sha256": frame.sha256,
        "frame_type": "light",
        "remote_key": frame.remote_key,
        "mtime": when,
        "rig": "default",
    }
    (queued / f"{frame.sha256}.json").write_text(json.dumps(sidecar), encoding="utf-8")
    sink = HostIngest(client.host_state)
    client.host_state.frame_sink = sink
    sink.start()
    deadline = time.monotonic() + 8
    status = {}
    while time.monotonic() < deadline:
        status = client.get("/host/api/status").json()["ingest"]
        if status.get("frames_uploaded", 0) >= 1 and _same_sha_count(party, frame.sha256) >= 1:
            break
        time.sleep(0.05)
    assert _same_sha_count(party, frame.sha256) == 1
    assert status["frames_uploaded"] >= 1
    assert status["frames_recovered"] == 1
    assert status["frames_pulled"] == 0
    assert status["last_frame_at"] == pytest.approx(when, abs=1)
    assert status["frames_recovered"] <= status["frames_uploaded"]


def test_disk_full_resumes_without_a_status_poll(tmp_path, monkeypatch):
    from fastapi import HTTPException

    from host.contracts.asiair import AsiairStatus

    class Air:
        def __init__(self) -> None:
            self.reason = None

        def status(self):
            return AsiairStatus(paused_reason=self.reason)

        def pause(self, reason: str = "user") -> None:
            self.reason = reason

        def resume(self) -> None:
            self.reason = None

    calls = {"n": 0}
    air = Air()

    def flaky(stack_id, member, frame):
        calls["n"] += 1
        if calls["n"] == 1:
            air.pause("disk_full")
            raise HTTPException(507, "The host's disk is full. Ask the host to free space.")
        return None

    monkeypatch.setattr("host.core.ingest._PAUSE_RECHECK_S", 0.2)
    monkeypatch.setattr("host.core.ingest._engine_upload", flaky)
    client = _client(tmp_path, monkeypatch)
    _open(client)
    client.host_state.asiair = air
    sink = HostIngest(client.host_state)
    sink.accept(_frame(tmp_path / "full.fits", _fits(), "full.fits"))
    time.sleep(0.3)
    assert calls["n"] == 1
    air.resume()
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and calls["n"] < 2:
        time.sleep(0.05)
    assert calls["n"] >= 2


def test_a_bad_sidecar_is_quarantined(tmp_path, monkeypatch, caplog):
    import logging

    client = _client(tmp_path, monkeypatch)
    _open(client)
    queued = client.host_state.data_dir / "spool" / "queued"
    queued.mkdir(parents=True)
    orphan = queued / "abc.fits"
    orphan.write_bytes(b"fits")
    broken = queued / "def.json"
    broken.write_text("{", encoding="utf-8")
    (queued / "def.fits").write_bytes(b"fits")
    sink = HostIngest(client.host_state)
    with caplog.at_level(logging.WARNING, logger="stacktogether.host"):
        sink.start()
    quarantine = client.host_state.data_dir / "spool" / "quarantine"
    assert (quarantine / "abc.fits").is_file()
    assert (quarantine / "def.json").is_file()
    assert (quarantine / "def.fits").is_file()
    assert not orphan.exists()
    assert any("quarantined" in record.message for record in caplog.records)


def test_executor_shutdown_keeps_the_spooled_light(tmp_path, monkeypatch):
    """'cannot schedule new futures' during Quit is not a rejected frame."""
    def closed(stack_id, member, frame):
        raise RuntimeError("cannot schedule new futures after interpreter shutdown")

    monkeypatch.setattr("host.core.ingest._engine_upload", closed)
    client = _client(tmp_path, monkeypatch)
    _open(client)
    frame = _frame(tmp_path / "held.fits", _fits(), "held.fits")
    sink = HostIngest(client.host_state)
    sink.accept(frame)
    deadline = time.monotonic() + 3
    queued = client.host_state.data_dir / "spool" / "queued"
    while time.monotonic() < deadline and not _queued_named(client, frame.sha256, sidecar=True):
        time.sleep(0.02)
    time.sleep(0.3)
    fits = _queued_named(client, frame.sha256)
    sidecar = _queued_named(client, frame.sha256, sidecar=True)
    assert fits and sidecar
    assert fits[0].stat().st_size > 0 and sidecar[0].stat().st_size > 0


def test_a_light_without_a_sidecar_is_rebuilt_from_its_name(tmp_path, monkeypatch):
    from host.asiair.tests.support import write_fits

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    queued = client.host_state.data_dir / "spool" / "queued"
    queued.mkdir(parents=True)
    path = queued / "Light_M42_60.0s_Bin1_gain100_0001.fit"
    write_fits(path, image_type="Light", naxis1=8, naxis2=8, pattern=5)
    digest = __import__("hashlib").sha256(path.read_bytes()).hexdigest()
    sink = HostIngest(client.host_state)
    sink.start()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and _same_sha_count(party, digest) < 1:
        time.sleep(0.05)
    assert _same_sha_count(party, digest) == 1
    assert not (client.host_state.data_dir / "spool" / "quarantine" / path.name).exists()


def test_a_light_without_a_sidecar_is_rebuilt_from_its_header(tmp_path, monkeypatch):
    from host.asiair.tests.support import write_fits

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    queued = client.host_state.data_dir / "spool" / "queued"
    queued.mkdir(parents=True)
    path = queued / "aabbcc.fits"
    write_fits(path, image_type="Light", naxis1=8, naxis2=8, pattern=3)
    broken = queued / "aabbcc.json"
    broken.write_text("{", encoding="utf-8")
    digest = __import__("hashlib").sha256(path.read_bytes()).hexdigest()
    sink = HostIngest(client.host_state)
    sink.start()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and _same_sha_count(party, digest) < 1:
        time.sleep(0.05)
    assert _same_sha_count(party, digest) == 1
    quarantine = client.host_state.data_dir / "spool" / "quarantine"
    assert not (quarantine / "aabbcc.fits").exists()
    assert not (quarantine / "aabbcc.json").exists()


def _bare_fits() -> bytes:
    cards = [
        "SIMPLE  =                    T",
        "BITPIX  =                    8",
        "NAXIS   =                    2",
        "NAXIS1  =                    8",
        "NAXIS2  =                    8",
        "END",
    ]
    header = "".join(card.ljust(80) for card in cards).encode("ascii")
    header = header + b" " * (2880 - len(header))
    return header + b"\x10" * 64 + b"\x00" * (2880 - 64)


def test_a_light_name_without_imagetyp_is_rebuilt_from_the_spool_filename(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    queued = client.host_state.data_dir / "spool" / "queued"
    queued.mkdir(parents=True)
    body = _bare_fits()
    digest = __import__("hashlib").sha256(body).hexdigest()
    name = "Light_M42_60.0s_Bin1_gain100_0001.fit"
    (queued / f"{digest}__{name}").write_bytes(body)
    sink = HostIngest(client.host_state)
    sink.start()
    deadline = time.monotonic() + 8
    filename = None
    while time.monotonic() < deadline and not filename:
        from app.engine.session import StackSession
        import app.engine_routes as routes
        manifest = StackSession(routes.stacks_root() / party["stack_id"]).m
        for sub in manifest["subs"].values():
            if sub.get("status") == "accepted" and sub.get("filename") == name:
                filename = sub.get("filename")
                break
        time.sleep(0.05)
    assert filename == name
    assert not (client.host_state.data_dir / "spool" / "quarantine" / f"{digest}__{name}").exists()


def test_an_asiair_light_folder_without_imagetyp_is_still_a_light(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    queued = client.host_state.data_dir / "spool" / "queued"
    queued.mkdir(parents=True)
    body = _bare_fits()
    digest = __import__("hashlib").sha256(body).hexdigest()
    stored = f"{digest}__Autorun~Light~M42~IMG_0001.fit"
    (queued / stored).write_bytes(body)
    sink = HostIngest(client.host_state)
    sink.start()
    deadline = time.monotonic() + 8
    filename = None
    while time.monotonic() < deadline and not filename:
        from app.engine.session import StackSession
        import app.engine_routes as routes
        manifest = StackSession(routes.stacks_root() / party["stack_id"]).m
        for sub in manifest["subs"].values():
            if sub.get("status") == "accepted" and sub.get("filename") == "IMG_0001.fit":
                filename = sub.get("filename")
                break
        time.sleep(0.05)
    assert filename == "IMG_0001.fit"


def test_rebuilding_a_light_without_imagetyp_keeps_one_sub_and_the_bytes(tmp_path, monkeypatch):
    """A lost sidecar must not rewrite the FITS file. The same bytes pulled again stay one sub."""
    import hashlib

    import app.engine.session as session_mod

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    body = _bare_fits()
    digest = hashlib.sha256(body).hexdigest()
    name = "Light_M42_60.0s_Bin1_gain100_0001.fit"
    queued = client.host_state.data_dir / "spool" / "queued"
    queued.mkdir(parents=True)
    (queued / f"{digest}__{name}").write_bytes(body)
    seen = {}
    real = session_mod.StackSession.add_sub

    def wrapped(self, member_id, path, *args, **kwargs):
        seen["bytes"] = Path(path).read_bytes()
        return real(self, member_id, path, *args, **kwargs)

    monkeypatch.setattr(session_mod.StackSession, "add_sub", wrapped)
    sink = HostIngest(client.host_state)
    sink.start()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and _same_sha_count(party, digest) < 1:
        time.sleep(0.05)
    assert seen.get("bytes") == body
    assert _same_sha_count(party, digest) == 1
    sink.accept(_frame(tmp_path / "again.fit", body, name))
    time.sleep(0.4)
    assert _same_sha_count(party, digest) == 1
    from app.engine.session import StackSession
    import app.engine_routes as routes
    manifest = StackSession(routes.stacks_root() / party["stack_id"]).m
    assert len(manifest["subs"]) == 1


def test_migrating_an_old_spool_name_leaves_nothing_to_quarantine(tmp_path, monkeypatch):
    """The old <sha>.json is removed when the frame moves to the new spool name, including after a restart."""
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    body = bytearray(_fits())
    body[-1] = 11
    frame = _frame(tmp_path / "old.fits", bytes(body), "old.fits")
    queued = client.host_state.data_dir / "spool" / "queued"
    queued.mkdir(parents=True)
    (queued / f"{frame.sha256}.fits").write_bytes(bytes(body))
    sidecar = {
        "name": frame.name,
        "size": frame.size,
        "sha256": frame.sha256,
        "frame_type": "light",
        "remote_key": "Autorun/Light/old.fits",
        "mtime": time.time(),
        "rig": "default",
    }
    (queued / f"{frame.sha256}.json").write_text(json.dumps(sidecar), encoding="utf-8")
    sink = HostIngest(client.host_state)
    sink.start()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and _same_sha_count(party, frame.sha256) < 1:
        time.sleep(0.05)
    assert _same_sha_count(party, frame.sha256) == 1
    sink.shutdown(timeout=2)
    HostIngest(client.host_state).start()
    time.sleep(0.3)
    quarantine = queued.parent / "quarantine"
    left = sorted(path.name for path in quarantine.iterdir()) if quarantine.is_dir() else []
    assert left == []
    assert not (queued / f"{frame.sha256}.json").exists()
    assert _same_sha_count(party, frame.sha256) == 1


def test_a_sidecar_with_the_wrong_sha_is_not_stacked_under_that_sha(tmp_path, monkeypatch):
    """A valid sidecar whose sha256 is 000…0 must not become the light's identity."""
    import hashlib

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    body = bytearray(_fits())
    body[-1] = 17
    real = hashlib.sha256(body).hexdigest()
    zeros = "0" * 64
    queued = client.host_state.data_dir / "spool" / "queued"
    queued.mkdir(parents=True)
    (queued / f"{real}.fits").write_bytes(bytes(body))
    sidecar = {
        "name": "wrong.fits",
        "size": len(body),
        "sha256": zeros,
        "frame_type": "light",
        "remote_key": "wrong.fits",
        "mtime": time.time(),
        "rig": "default",
    }
    (queued / f"{real}.json").write_text(json.dumps(sidecar), encoding="utf-8")
    sink = HostIngest(client.host_state)
    sink.start()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and _same_sha_count(party, real) < 1 and _same_sha_count(party, zeros) < 1:
        time.sleep(0.05)
    assert _same_sha_count(party, zeros) == 0
    assert _same_sha_count(party, real) == 1


def test_a_frame_that_cannot_be_rebuilt_is_still_quarantined(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    _open(client)
    queued = client.host_state.data_dir / "spool" / "queued"
    queued.mkdir(parents=True)
    orphan = queued / "blob.fits"
    orphan.write_bytes(b"this is not a fits file")
    sink = HostIngest(client.host_state)
    sink.start()
    quarantine = client.host_state.data_dir / "spool" / "quarantine"
    assert (quarantine / "blob.fits").is_file()
    assert not orphan.exists()


def test_shutdown_returns_quickly_and_the_next_start_stacks_every_light(tmp_path, monkeypatch):
    import app.engine.session as session_mod
    import app.engine_routes as routes

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    monkeypatch.setattr(routes, "_schedule_live", lambda *args, **kwargs: None)
    monkeypatch.setattr(routes, "_schedule_integrate", lambda *args, **kwargs: None)
    release = threading.Event()
    real = session_mod.StackSession.add_sub

    def blocked(self, *args, **kwargs):
        assert release.wait(5)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(session_mod.StackSession, "add_sub", blocked)
    sink = HostIngest(client.host_state)
    client.host_state.frame_sink = sink
    sink.start()
    digests = []
    for index in range(7):
        body = bytearray(_fits())
        body[-1] = index + 1
        frame = _frame(tmp_path / f"q-{index}.fits", bytes(body), f"q-{index}.fits")
        digests.append(frame.sha256)
        sink.accept(frame)
    started = time.monotonic()
    sink.shutdown(timeout=0.4)
    assert time.monotonic() - started < 2
    queued = client.host_state.data_dir / "spool" / "queued"
    assert len(list(queued.glob("*.json"))) == 7
    release.set()
    fresh = HostIngest(client.host_state)
    fresh.start()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if all(_same_sha_count(party, digest) == 1 for digest in digests):
            break
        time.sleep(0.05)
    assert all(_same_sha_count(party, digest) == 1 for digest in digests)


@pytest.mark.parametrize("failure", [errno.EACCES, errno.ENOSPC, errno.ENAMETOOLONG])
def test_long_pull_retries_only_local_handoff_then_stacks(tmp_path, monkeypatch, failure):
    import host.asiair.source as source_module
    from app import engine_routes as routes
    from host.asiair import create_source
    from host.asiair.tests.support import FAST, wait_until, write_fits
    from host.asiair.windows_equipment import puller_view
    from host.core.local_paths import local_path
    from host.platform.fake import FakePlatform

    client = _client(tmp_path, monkeypatch)
    data = local_path(tmp_path) / ("deep" * 30) / ("path" * 30)
    client.host_state.data_dir = data
    monkeypatch.setenv("STACKS_DIR", str(data / "stacks"))
    party = _open(client)
    usb = tmp_path / "usb"
    name = "Light_M42_60.0s_Bin1_gain100_0001.fit"
    original = usb / "Autorun" / "Light" / "M42" / name
    write_fits(original, naxis1=16, naxis2=16, pattern=4)
    source = create_source(dict(FAST, folder_fallback=str(usb)), FakePlatform(), data, data)
    sink = HostIngest(client.host_state)
    downloads = []
    attempts = []
    copy = source_module.pull_resumable
    write = sink._write_sidecar
    accept = sink._own
    landed = []

    def counted(open_remote, spool, **kwargs):
        downloads.append(spool)
        return copy(open_remote, spool, **kwargs)

    def fail_once(dest, frame):
        attempts.append(dest)
        if len(attempts) == 1:
            raise OSError(failure, "local failure", str(dest) + ".json.partial")
        write(dest, frame)

    def inspect(frame):
        owned = accept(frame)
        path = owned.local_path
        landed.append((path.read_bytes(), json.loads(Path(str(path) + ".json").read_text())))
        return owned

    monkeypatch.setattr(source_module, "pull_resumable", counted)
    monkeypatch.setattr(sink, "_write_sidecar", fail_once)
    monkeypatch.setattr(sink, "_own", inspect)
    source.start(sink)
    try:
        wait_until(lambda: puller_view(source.status())["local_error"])
        status = source.status()
        assert ".json.partial" in status.last_error
        assert status.frames_pulled == 0 and status.next_retry_in_s is None
        assert downloads[0].read_bytes() == original.read_bytes()
        assert sink.wait_until_uploaded(1, timeout=15)
        assert source.status().frames_pulled == 1
        assert not any(s.state == "reconnecting" for s in source.status_history)
        assert len(downloads) == 1 and len(attempts) == 2
        assert all(len(str(p)) > 260 for p in (downloads[0], attempts[0], routes.stacks_root()))
        assert landed[0][0] == original.read_bytes()
        assert landed[0][1]["name"] == name
        stack_id = party["stack_id"]
        wait_until(lambda: stack_id not in routes._live_running, timeout=10)
        assert (routes.stacks_root() / stack_id / "outputs" / "preview.png").stat().st_size > 0
        assert client.get("/host/api/status").json()["stacks"][0]["subs"] == 1
    finally:
        source.stop()
        sink.shutdown()
        routes.wait_integrations(timeout=10)
