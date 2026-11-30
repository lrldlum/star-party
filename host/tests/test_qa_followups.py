"""QA follow-ups on host-net-fixes: NEW-20, NEW-6b, the 413 unit, and CI docs."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_new20_json_routes_reject_a_large_body_before_it_is_read() -> None:
    from host.core.upload_guard import UploadCap

    async def inner(scope, receive, send):
        called["yes"] = True
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    called = {"yes": False}
    reads = {"n": 0}

    async def receive():
        reads["n"] += 1
        return {"type": "http.request", "body": b"x" * 1024, "more_body": False}

    sent = []

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/host/api/public/redeem",
        "headers": [(b"content-length", b"1048576")],
        "query_string": b"",
    }
    guard = UploadCap(inner, authorize=lambda _token: False)

    async def run():
        await guard(scope, receive, send)

    asyncio.run(run())
    assert sent and sent[0]["status"] == 413
    assert called["yes"] is False
    assert reads["n"] == 0
    body = sent[1]["body"].decode()
    assert "KiB" in body
    assert " MB" not in body


def test_upload_413_names_mib() -> None:
    from host.core.upload_guard import UploadCap

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    sent = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/stacks/abc123abc123/subs",
        "headers": [
            (b"authorization", b"Bearer good"),
            (b"content-length", b"2000000"),
        ],
        "query_string": b"",
    }
    guard = UploadCap(inner, cap_bytes=1024 * 1024, max_upload_mb=1, authorize=lambda token: token == "good")

    async def run():
        await guard(scope, receive, send)

    asyncio.run(run())
    assert sent and sent[0]["status"] == 413
    text = sent[1]["body"].decode()
    assert "MiB" in text
    assert " MB" not in text


def test_ci1b_windows_bat_runs_tunnel_tests_and_names_real_windows() -> None:
    bat = (ROOT / "packaging" / "windows" / "run_tests_windows.bat").read_text(encoding="utf-8")
    assert "win_tunnel_shutdown.py" in bat
    assert "test_qa_shutdown_lan.py" in bat
    assert "test_win_job.py" in bat
    assert "REAL WINDOWS" in bat
    assert "fake kernel32" in bat


def test_new6c_cap_does_not_evict_a_locked_key() -> None:
    """NEW-6c/NEW-6e: a live lock survives unlocked traffic and a full lock flood."""
    from host.core.app import _Gate

    gate = _Gate(3, window_s=60)
    assert gate.hit("victim") is None
    assert gate.hit("victim") is None
    assert gate.hit("victim") is None
    assert gate.hit("victim") is not None
    for index in range(gate.max_keys + 40):
        gate.hit(f"fresh-{index}")
    assert gate.hit("victim") is not None
    assert "victim" in gate._hits or "victim" in gate._locked

    # NEW-6e: driving a full table of other keys all the way to lockout must
    # not clear the victim (that used to be 404 instead of 429). A key that
    # arrives after every slot is a live lock still gets the shared overflow
    # lock. IPv4 /24 and IPv6 /64 share one slot.
    flood = _Gate(1, window_s=60)
    assert flood.hit("victim") is None
    assert flood.hit("victim") is not None
    for index in range(flood.max_keys + 8):
        flood.hit(f"flood-{index}")
        flood.hit(f"flood-{index}")
    assert flood.hit("victim") is not None
    assert "victim" in flood._locked
    assert flood.hit("flood-beyond") is not None
    same = _Gate(1, window_s=60)
    assert same.hit("ip:203.0.113.5") is None
    assert same.hit("ip:203.0.113.5") is not None
    assert same.hit("ip:203.0.113.9") is not None
    assert same.hit("ip:203.0.114.1") is None
    v6 = _Gate(1, window_s=60)
    assert v6.hit("ip:2001:db8::1") is None
    assert v6.hit("ip:2001:db8::1") is not None
    assert v6.hit("ip:2001:db8::abcd") is not None
    assert v6.hit("ip:2001:db9::1") is None


def test_new6f_private_addresses_keep_their_own_counter() -> None:
    """NEW-6f: a LAN, hotspot, loopback, or link-local neighbor does not share the typo counter."""
    from host.core.app import _Gate

    lan = _Gate(1, window_s=60)
    assert lan.hit("ip:192.168.1.5") is None
    assert lan.hit("ip:192.168.1.5") is not None
    assert lan.hit("ip:192.168.1.40") is None
    ten = _Gate(1, window_s=60)
    assert ten.hit("10.0.0.2") is None
    assert ten.hit("10.0.0.2") is not None
    assert ten.hit("10.0.0.9") is None
    hot = _Gate(1, window_s=60)
    assert hot.hit("172.16.8.2") is None
    assert hot.hit("172.16.8.2") is not None
    assert hot.hit("172.16.8.50") is None
    loop = _Gate(1, window_s=60)
    assert loop.hit("127.0.0.1") is None
    assert loop.hit("127.0.0.1") is not None
    assert loop.hit("127.0.0.2") is None
    link = _Gate(1, window_s=60)
    assert link.hit("169.254.4.2") is None
    assert link.hit("169.254.4.2") is not None
    assert link.hit("169.254.4.9") is None
    ula = _Gate(1, window_s=60)
    assert ula.hit("ip:fd12:3456::8") is None
    assert ula.hit("ip:fd12:3456::8") is not None
    assert ula.hit("ip:fd12:3456::9") is None
    public = _Gate(1, window_s=60)
    assert public.hit("ip:203.0.113.5") is None
    assert public.hit("ip:203.0.113.5") is not None
    assert public.hit("ip:203.0.113.9") is not None


def test_new6g_mapped_ipv6_does_not_collapse_with_loopback() -> None:
    """NEW-6g: ::ffff:a.b.c.d is that IPv4, and ::1 is its own key."""
    from host.core.app import _Gate

    gate = _Gate(1, window_s=60)
    assert gate.hit("ip:::1") is None
    assert gate.hit("ip:::1") is not None
    assert gate.hit("ip:::ffff:203.0.113.5") is None
    assert gate.hit("ip:::1") is not None
    plain = _Gate(1, window_s=60)
    assert plain.hit("::1") is None
    assert plain.hit("::1") is not None
    assert plain.hit("::ffff:192.0.2.1") is None
    private = _Gate(1, window_s=60)
    assert private.hit("::ffff:192.168.0.10") is None
    assert private.hit("::ffff:192.168.0.10") is not None
    assert private.hit("192.168.0.10") is not None
    assert private.hit("192.168.0.11") is None
    public = _Gate(1, window_s=60)
    assert public.hit("ip:::ffff:198.51.100.8") is None
    assert public.hit("ip:::ffff:198.51.100.8") is not None
    assert public.hit("ip:198.51.100.9") is not None
    assert public.hit("ip:198.51.101.1") is None


def test_new6d_gate_cost_does_not_scale_with_locked_keys() -> None:
    """NEW-6d: a hit must not scan every locked key. Lockout still holds."""
    from host.core.app import _Gate

    def fill(count: int) -> _Gate:
        gate = _Gate(1, window_s=120)
        for index in range(count):
            gate.hit(f"locked-{index}")
            gate.hit(f"locked-{index}")
        return gate

    small = fill(1)
    large = fill(4000)

    def elapsed(gate: _Gate) -> float:
        started = time.perf_counter()
        for index in range(200):
            gate.hit(f"probe-{index}")
        return time.perf_counter() - started

    elapsed(small)
    elapsed(large)
    baseline = elapsed(small)
    crowded = elapsed(large)
    assert crowded < max(0.05, baseline * 8)
    assert len(large._locked) <= large.max_keys
    assert large.hit("locked-3999") is not None
    hold = _Gate(1, window_s=120)
    hold.hit("victim")
    hold.hit("victim")
    for index in range(300):
        hold.hit(f"fresh-{index}")
    assert hold.hit("victim") is not None


def test_new6b_failure_limiter_drops_expired_keys_and_caps_the_dict() -> None:
    from host.core.app import _Gate

    gate = _Gate(3, window_s=10)
    gate._hits["stale"] = [time.monotonic() - 30]
    gate.hit("fresh")
    assert "stale" not in gate._hits
    for index in range(gate.max_keys + 20):
        gate.hit(f"ip:{index}")
    assert len(gate._hits) <= gate.max_keys


def test_ci_docs_keep_actions_dispatch_only() -> None:
    text = (ROOT / "docs" / "CI.md").read_text(encoding="utf-8")
    brief = (ROOT / "docs" / "host-app" / "briefs" / "06_win_pkg.md").read_text(encoding="utf-8")
    for document in (text, brief):
        assert "workflow_dispatch" in document or "manual dispatch" in document
        assert "run_tests_windows.bat" in document
        assert "pytest host backend" in document
    command = "CI=true STACK_FAKE_CUPY=1 STARPARTY_PLATFORM=fake RAW_DISK_MIN_FREE_GB=0 pytest host backend -q"
    assert command in text
    assert "PASS WITH NOTES" in text
    assert "CHANGES REQUIRED does not count" in text
    template = (ROOT / ".github" / "pull_request_template.md").read_text(encoding="utf-8")
    assert command in template
    assert "QA gate verdict" in template
    assert "Agent VM" in template
    assert "Box" in template
