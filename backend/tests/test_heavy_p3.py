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
