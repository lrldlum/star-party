"""Partial-file rule: 3 observations, 2.0 s apart, header promise, baseline window."""

from __future__ import annotations

from host.asiair.config import load_config
from host.asiair.settle import Deferred, StableFile, wait_until_stable
from host.asiair.tests.support import SettleClock, fits_header


def test_defaults_are_three_polls_and_two_seconds():
    cfg = load_config({})
    assert cfg["settle_polls"] == 3
    assert cfg["settle_interval_s"] == 2.0
    assert cfg["settle_max_wait_s"] == 120
    assert cfg["backfill_minutes"] == 10


def test_stable_file_is_three_observations_across_four_seconds():
    clock = SettleClock()
    stats = []

    def stat():
        stats.append(clock.now())
        return type("S", (), {"size": 2880, "mtime_ns": 5})()

    header = fits_header("Light", 0, 0)

    def peek():
        return header

    outcome = wait_until_stable(
        stat, peek, polls=3, interval_s=2.0, max_wait_s=120, clock=clock, stop=lambda: False
    )
    assert isinstance(outcome, StableFile)
    assert outcome.size == 2880
    assert clock.sleeps == [2.0, 2.0]
    assert len(stats) == 3
    assert stats[2] - stats[0] == 4.0


def test_growing_file_is_not_ready_until_it_stops_changing():
    clock = SettleClock()
    state = {"n": 0}

    def stat2():
        state["n"] += 1
        if state["n"] == 1:
            return type("S", (), {"size": 2880, "mtime_ns": 1})()
        if state["n"] == 2:
            return type("S", (), {"size": 5760, "mtime_ns": 2})()
        return type("S", (), {"size": 5760, "mtime_ns": 2})()

    outcome = wait_until_stable(
        stat2,
        lambda: b"",
        polls=3,
        interval_s=2.0,
        max_wait_s=120,
        clock=clock,
        stop=lambda: False,
    )
    assert isinstance(outcome, StableFile)
    assert state["n"] >= 4  # the growing observation did not count as stable
    assert clock.sleeps[0] == 2.0


def test_header_that_promises_more_than_the_size_is_not_ready():
    clock = SettleClock()

    def stat():
        return type("S", (), {"size": 2880, "mtime_ns": 1})()

    # Header claims a 64x45 image, far larger than 2,880 bytes.
    big = fits_header("Light", 64, 45)
    outcome = wait_until_stable(
        stat, lambda: big, polls=3, interval_s=2.0, max_wait_s=120, clock=clock, stop=lambda: False
    )
    assert isinstance(outcome, Deferred)
    assert "header promises" in outcome.reason
    assert "2880" in outcome.reason


def test_xisf_and_tiff_skip_the_fits_block_size_rule():
    clock = SettleClock()

    def ready(magic: bytes, size: int):
        clock.t = 0
        clock.sleeps = []

        def stat():
            return type("S", (), {"size": size, "mtime_ns": 5})()

        return wait_until_stable(
            stat, lambda: magic, polls=3, interval_s=2.0, max_wait_s=120, clock=clock, stop=lambda: False
        )

    xisf = ready(b"XISF0100" + b"\x00" * 24, 1000)
    tiff = ready(b"II*\x00" + b"\x00" * 24, 1001)
    assert isinstance(xisf, StableFile) and xisf.size == 1000
    assert isinstance(tiff, StableFile) and tiff.size == 1001


def test_a_file_that_keeps_changing_is_deferred_after_the_max_wait():
    clock = SettleClock()
    n = {"i": 0}

    def stat():
        n["i"] += 1
        return type("S", (), {"size": 2880 * n["i"], "mtime_ns": n["i"]})()

    outcome = wait_until_stable(
        stat, lambda: b"", polls=3, interval_s=2.0, max_wait_s=10, clock=clock, stop=lambda: False
    )
    assert isinstance(outcome, Deferred)
    assert outcome.reason == "still being written"
    assert clock.t >= 10
    from host.asiair.source import _visible_error
    said = _visible_error(outcome.reason)
    assert said == "This frame is still being saved. It will be pulled when it is finished."
    assert "still being written" not in said
