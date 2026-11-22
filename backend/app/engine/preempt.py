"""Cooperative preemption for background stack work (lights first).

A background task (master rebuild, late recalibration, full rejection integration, full-resolution outputs) runs
inside ``preemptible(should_yield)``; long loops call ``check()`` between chunks, which raises ``Preempted`` when a
light is waiting, so the task gives the stack lock back within one chunk and is retried later. Request threads never
set a hook, so ``check()`` is a no-op for them."""
from __future__ import annotations

import threading
from contextlib import contextmanager

_tls = threading.local()


class Preempted(Exception):
    """A light is waiting: background work stopped early and will be redone."""


def check() -> None:
    fn = getattr(_tls, "should_yield", None)
    if fn is not None and fn():
        raise Preempted()


@contextmanager
def preemptible(should_yield):
    prev = getattr(_tls, "should_yield", None)
    _tls.should_yield = should_yield
    try:
        yield
    finally:
        _tls.should_yield = prev
