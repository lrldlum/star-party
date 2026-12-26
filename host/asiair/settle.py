"""Partial-file rule (DESIGN.md 3.10). Poll stat; do not pull a file that is still growing."""

from __future__ import annotations

from dataclasses import dataclass

from host.asiair.fits import FITS_BLOCK, expected_fits_size, parse_fits_header


@dataclass(frozen=True)
class StableFile:
    size: int
    mtime_ns: int


@dataclass(frozen=True)
class Deferred:
    reason: str


def wait_until_stable(stat_fn, peek_fn, *, polls: int, interval_s: float, max_wait_s: float, clock, stop) -> StableFile | Deferred:
    """Return StableFile only when every 3.10 condition holds.

    `polls` observations (default 3) must see the same size and mtime, spaced
    `interval_s` apart (default 2.0, a 4 s window). `stop()` True aborts.
    `clock.sleep(seconds, event)` is not used here: `clock` is a tiny object
    with now() and sleep(seconds) -> bool, so unit tests can inject time without
    a thread event. `stop` is a zero-arg predicate.
    """
    started = clock.now()
    previous = None
    streak = 0
    observations = 0
    polls = max(1, int(polls))
    # A zero interval does not move the clock. Cap observations so a file that
    # changes on every stat cannot spin (the real rule is the 120 s wait).
    observation_cap = polls + max(polls, int(max_wait_s))
    while streak < polls:
        if stop():
            return Deferred("stopped")
        if previous is not None and clock.now() - started > max_wait_s:
            return Deferred("still being written")
        if observations >= observation_cap:
            return Deferred("still being written")
        try:
            current = stat_fn()
        except FileNotFoundError:
            return Deferred("missing")
        observations += 1
        same = (
            previous is not None
            and current.size > 0
            and current.size == previous.size
            and current.mtime_ns == previous.mtime_ns
        )
        if same:
            streak += 1
        else:
            streak = 1 if current.size > 0 else 0
        previous = current
        if streak >= polls:
            break
        if clock.now() - started >= max_wait_s:
            return Deferred("still being written")
        if clock.sleep(interval_s):
            return Deferred("stopped")
    if previous is None or previous.size <= 0:
        return Deferred("still being written")
    try:
        header = peek_fn()
    except Exception:
        header = b""
    magic = bytes(header or b"")
    xisf_or_tiff = magic.startswith(b"XISF0100") or magic[:4] in (b"II*\x00", b"MM\x00*")
    if not xisf_or_tiff and previous.size % FITS_BLOCK != 0:
        return Deferred("still being written")
    promised = None
    if not xisf_or_tiff:
        try:
            parsed = parse_fits_header(header)
            promised = expected_fits_size(parsed)
        except Exception:
            promised = None
    # A short file is still being written even when the last polls agreed.
    # Size may be larger than the header (padding); it may not be smaller.
    if promised is not None and previous.size < promised:
        return Deferred(f"header promises {promised} bytes, {previous.size} written so far")
    return StableFile(size=previous.size, mtime_ns=previous.mtime_ns)
