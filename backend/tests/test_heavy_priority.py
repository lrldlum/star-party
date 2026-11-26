"""QA 42aad06 B2 (P1): heavy.slot was a plain threading.Lock (not FIFO). The member-master worker released
and immediately re-acquired the slot between members, so a waiting _fire_calibration could sit for >1000 s
and calibration masters landed ~14 min after upload (0ad4ead baseline ~125 s).

The slot is now priority + FIFO: user-triggered stack jobs (calibration / rebuild / integrate / enhance)
always run next ahead of queued member-master builds, and the member-master worker yields between members.
"""
from __future__ import annotations

import threading
import time

from app.engine import heavy


def test_calibration_starts_quickly_while_member_builds_are_queued():
    """A member-master loop that re-acquires immediately must still yield to a waiting calibration."""
    order: list[str] = []
    cal_waited = [None]

    def member_worker():
        for i in range(5):
            with heavy.slot(f"member master {i}", key=("member_master", "stack", i)):
                order.append(f"m{i}")
                time.sleep(0.45)

    def calibrate():
        t0 = time.monotonic()
        with heavy.slot("master rebuild stack", key=("rebuild", "stack")):
            cal_waited[0] = time.monotonic() - t0
            order.append("cal")
            time.sleep(0.05)

    tw = threading.Thread(target=member_worker, name="mm-worker")
    tw.start()
    time.sleep(0.12)  # first member is holding the slot
    tc = threading.Thread(target=calibrate, name="cal")
    tc.start()
    tc.join(timeout=8)
    tw.join(timeout=8)
    assert not tw.is_alive() and not tc.is_alive()
    assert "cal" in order, order
    assert cal_waited[0] is not None and cal_waited[0] < 1.5, (
        f"calibration waited {cal_waited[0]:.2f}s behind member builds; order={order}")
    assert order.index("cal") == 1, order  # after the in-flight member, before the rest
    assert order[0] == "m0"


def test_high_priority_waiters_are_granted_before_earlier_low_priority_ones():
    released = threading.Event()
    started: list[str] = []
    ready = threading.Barrier(4)

    def holder():
        with heavy.slot("master rebuild hold", key=("rebuild", "hold")):
            ready.wait(timeout=5)
            released.wait(timeout=5)

    def waiter(name, what, key):
        ready.wait(timeout=5)
        with heavy.slot(what, key=key):
            started.append(name)

    threads = [
        threading.Thread(target=holder, name="holder"),
        threading.Thread(target=waiter, args=("m1", "member master a", ("member_master", "s", "a")), name="m1"),
        threading.Thread(target=waiter, args=("m2", "member master b", ("member_master", "s", "b")), name="m2"),
        threading.Thread(target=waiter, args=("cal", "master rebuild s", ("rebuild", "s")), name="cal"),
    ]
    for t in threads:
        t.start()
    time.sleep(0.15)
    released.set()
    for t in threads:
        t.join(timeout=8)
    assert started[0] == "cal", started
