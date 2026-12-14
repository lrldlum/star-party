"""A read that sends nothing must fail quickly so the puller can resume.

A 52 MB sub on the TUF stopped at exactly 6 MiB, which is six 1 MiB reads, and a
direct read was still waiting after 15 minutes. smbprotocol waits on that READ
with no timeout. Listing stayed fast because it is a short query.
"""

from __future__ import annotations

import threading

import pytest

from host.asiair.errors import SmbTimeoutError
from host.asiair.smb_io import DeadlineReader
from host.asiair.tuner import ReadTuner


class _Blocked:
    def __init__(self) -> None:
        self.released = threading.Event()
        self.calls = 0

    def read(self, _n: int = -1) -> bytes:
        self.calls += 1
        self.released.wait(5)
        return b"x"

    def close(self) -> None:
        self.released.set()


def test_a_stalled_read_fails_and_the_next_chunk_is_smaller():
    raw = _Blocked()
    reader = DeadlineReader(raw, timeout_s=0.05)
    try:
        with pytest.raises(SmbTimeoutError):
            reader.read(1 << 20)
    finally:
        reader.close()
    assert raw.calls == 1
    tuner = ReadTuner(1 << 20)
    assert tuner.level.chunk == 1 << 20
    assert tuner.step_down() is True
    assert tuner.level.chunk == 256 * 1024


def test_a_prompt_read_returns_the_bytes():
    class Ready:
        def read(self, n: int = -1) -> bytes:
            return b"abc"[:n]

        def close(self) -> None:
            return None

    assert DeadlineReader(Ready(), timeout_s=1).read(2) == b"ab"
