"""QA mem-fixes P3 batch: heavy-job memory deferral, cgroup resolution, diag counters."""
from __future__ import annotations

import threading
import time

import pytest

from app.engine import heavy, preempt


@pytest.fixture
def short_memory(monkeypatch):
    monkeypatch.setattr(heavy, "available_mb", lambda: 100.0)
    monkeypatch.setattr(heavy, "MIN_AVAIL_MB", 1536.0)
    monkeypatch.setattr(heavy, "DEFER_MAX_S", 1.0)
    monkeypatch.setattr(heavy.time, "sleep", lambda s: time_sleep(min(s, 0.05)))
    heavy._first_wait.clear()
    yield
    heavy._first_wait.clear()


time_sleep = time.sleep


def test_deferral_limit_is_absolute_across_preemptions(short_memory):
    """P3-1: a light preempts the job every ~0.3 s (more often than DEFER_MAX_S = 1 s). The job's retries keep its
    first-deferral time, so it runs ('running anyway') about 1 s after memory was first short, not never."""
    t0 = time.monotonic()
    attempts, ran_at = 0, None
    while time.monotonic() - t0 < 10:
        attempts += 1
        start = time.monotonic()
        try:
            with preempt.preemptible(lambda: time.monotonic() - start > 0.3):
                with heavy.slot("recalibrate test", key=("recalibrate", "s1", "m", "default")):
                    ran_at = time.monotonic() - t0
            break
        except preempt.Preempted:
            continue
    assert ran_at is not None, "the job never ran: deferral clock restarted on every preemption"
    assert 0.9 <= ran_at < 2.5, ran_at
    assert attempts >= 3  # it really was preempted several times before running
    assert ("recalibrate", "s1", "m", "default") not in heavy._first_wait  # done: the next deferral starts afresh


def test_without_a_key_each_wait_has_its_own_clock(short_memory):
    """A bare wait_memory() outside any job (no key) still stops after DEFER_MAX_S of its own."""
    t = time.monotonic()
    heavy.wait_memory("bare")
    assert 0.9 <= time.monotonic() - t < 2.5


def test_per_light_waits_share_the_job_clock(short_memory):
    """Inside one job, the per-light wait_memory() calls use the job's clock: once the job has deferred
    DEFER_MAX_S in total, later lights do not wait again."""
    with heavy.slot("recalibrate t", key=("recalibrate", "s2")):
        t = time.monotonic()
        heavy.wait_memory("recalibrate a light")
        assert time.monotonic() - t < 0.5  # the slot's own wait already used the job's 1 s


# ------------------------------------------------------------ P3-5: the process's own cgroup
MB = 1024 * 1024


def _w(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def test_cgroup_v2_resolved_from_proc_self(tmp_path):
    root = tmp_path / "cg"
    _w(tmp_path / "self", "0::/system.slice/stacktogether-api.service\n")
    svc = root / "system.slice" / "stacktogether-api.service"
    _w(svc / "memory.max", f"{6144 * MB}\n")
    _w(svc / "memory.current", f"{5000 * MB}\n")
    _w(svc / "memory.stat", f"anon {4000 * MB}\nactive_file {300 * MB}\ninactive_file {200 * MB}\n")
    _w(root / "memory.max", "max\n")  # the namespace root has no limit: the old check saw nothing
    got = heavy.cgroup_headroom_mb(str(tmp_path / "self"), str(root))
    assert got == pytest.approx(6144 - 5000 + 500)


def test_cgroup_v2_parent_limit_counts(tmp_path):
    root = tmp_path / "cg"
    _w(tmp_path / "self", "0::/a.slice/b.service\n")
    _w(root / "a.slice" / "memory.max", f"{2000 * MB}\n")
    _w(root / "a.slice" / "memory.current", f"{1900 * MB}\n")
    _w(root / "a.slice" / "memory.stat", "inactive_file 0\n")
    _w(root / "a.slice" / "b.service" / "memory.max", "max\n")
    assert heavy.cgroup_headroom_mb(str(tmp_path / "self"), str(root)) == pytest.approx(100)


def test_cgroup_v1(tmp_path):
    root = tmp_path / "cg"
    _w(tmp_path / "self", "12:cpu,cpuacct:/x\n9:memory:/docker/abc\n0::/\n")
    d = root / "memory" / "docker" / "abc"
    _w(d / "memory.limit_in_bytes", f"{3072 * MB}\n")
    _w(d / "memory.usage_in_bytes", f"{3000 * MB}\n")
    _w(d / "memory.stat", f"total_inactive_file {100 * MB}\ntotal_active_file {28 * MB}\n")
    _w(root / "memory" / "memory.limit_in_bytes", f"{(1 << 63) - 4096}\n")  # unlimited root
    assert heavy.cgroup_headroom_mb(str(tmp_path / "self"), str(root)) == pytest.approx(200)


def test_no_cgroup_falls_back_to_meminfo(tmp_path, monkeypatch):
    assert heavy.cgroup_headroom_mb(str(tmp_path / "missing"), str(tmp_path)) is None
    monkeypatch.setattr(heavy, "cgroup_headroom_mb", lambda *a, **k: None)
    v = heavy.available_mb()
    assert 0 < v < float("inf")  # MemAvailable


# ------------------------------------------------------------ P3-4: logging + box-local counters
def test_deferral_is_logged_and_counted(short_memory, capfd, monkeypatch):
    import io
    import logging

    from app.log_redact import configure_app_logging

    # Reproduce app startup before the current stderr capture was installed.
    with monkeypatch.context() as startup:
        startup.setattr("sys.stderr", io.StringIO())
        configure_app_logging()
    configure_app_logging()  # idempotent: one handler, current stream
    lg = logging.getLogger("stacktogether")
    assert sum(1 for h in lg.handlers if getattr(h, "_stacktogether", False)) == 1
    before = heavy.stats["deferred_by_kind"].get("recalibrate", 0)
    with heavy.slot("recalibrate s9", key=("recalibrate", "s9")):
        pass
    err = capfd.readouterr().err
    assert "recalibrate s9 deferred: 100 MB available" in err
    assert "running anyway" in err
    assert heavy.stats["deferred_by_kind"]["recalibrate"] == before + 1
    assert heavy.stats["last_deferral"]["what"] == "recalibrate s9"
    logging.getLogger("stacktogether.engine").info("fetch /x?token=%s", "abc.def-SECRET")
    assert "SECRET" not in capfd.readouterr().err  # the app handler redacts too


def test_heavy_diag_endpoint_box_only(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app import diag_routes

    monkeypatch.delenv("DIAG_ADMIN_KEY", raising=False)
    app = FastAPI()
    app.include_router(diag_routes.router)
    c = TestClient(app)
    r = c.get("/api/diag/heavy")
    assert r.status_code == 200, r.text
    j = r.json()
    assert {"stats", "busy", "available_mb", "cgroup_headroom_mb", "min_avail_mb", "defer_max_s"} <= set(j)
    assert "deferred_by_kind" in j["stats"]
    assert c.get("/api/diag/heavy", headers={"cf-connecting-ip": "1.2.3.4"}).status_code == 403
