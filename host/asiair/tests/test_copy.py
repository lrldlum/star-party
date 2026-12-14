"""Copy resume: a dropped read continues from the bytes already in the spool."""

from __future__ import annotations

from pathlib import Path

import pytest

from host.asiair.copying import pull_resumable
from host.asiair.errors import SmbLinkError, SmbTimeoutError
from host.asiair.tests.support import write_fits
from host.asiair.tuner import ReadTuner


class _Cursor:
    def __init__(self, data: bytes, owner: dict) -> None:
        self.data = data
        self.pos = 0
        self.owner = owner

    def read(self, n: int) -> bytes:
        if n is None or n < 0 or n > 1 << 20:
            raise AssertionError(f"unbounded read {n}")
        fail_at = self.owner.get("fail_at")
        if fail_at is not None and self.owner["served"] >= fail_at and self.owner["fails"]:
            self.owner["fails"] -= 1
            kind = self.owner["kinds"].pop(0)
            raise SmbTimeoutError("timed out") if kind == "timeout" else SmbLinkError("connection lost")
        # Hand back a short chunk so a later read is the one that drops.
        chunk = self.data[self.pos : self.pos + min(n, 4096)]
        self.pos += len(chunk)
        self.owner["served"] += len(chunk)
        self.owner["ranges"].append((self.pos - len(chunk), n))
        return chunk

    def seek(self, off: int, _whence: int = 0) -> int:
        self.pos = off
        self.owner["seeks"].append(off)
        return off

    def close(self) -> None:
        return None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None


def test_timeout_steps_down_and_resumes_from_the_partial(tmp_path: Path):
    path = tmp_path / "Light_M42_240.0s_0001.fit"
    size = write_fits(path, naxis1=200, naxis2=40, pattern=7)
    data = path.read_bytes()
    owner = {"served": 0, "fails": 2, "fail_at": 0, "kinds": ["timeout", "drop"], "ranges": [], "seeks": []}
    # Fail once the copy has delivered 1 MiB, then again shortly after. The file may be smaller
    # than that, so fail after the first chunk instead.
    owner["fail_at"] = 4096

    def open_remote():
        cursor = _Cursor(data, owner)
        return cursor

    tuner = ReadTuner(1 << 20)
    result = pull_resumable(
        open_remote,
        tmp_path / "spool.part",
        size=size,
        tuner=tuner,
        link_retries=5,
        backoff_s=[0, 0, 0],
        sleep=lambda _s: False,
    )
    assert result.sha256 == __import__("hashlib").sha256(data).hexdigest()
    assert (tmp_path / "spool.part").read_bytes() == data
    assert owner["seeks"], "resume must seek to the bytes already copied"
    assert any(off > 0 for off in owner["seeks"])


def test_gives_up_after_link_retries_and_keeps_the_partial(tmp_path: Path):
    spool = tmp_path / "partial.part"
    spool.write_bytes(b"x" * 100)

    def open_remote():
        raise SmbLinkError("connection lost")

    with pytest.raises(SmbLinkError, match="gave up after 3 reconnects"):
        pull_resumable(
            open_remote,
            spool,
            size=2880,
            link_retries=3,
            backoff_s=[0],
            sleep=lambda _s: False,
        )
    assert spool.read_bytes() == b"x" * 100


def test_retry_budget_resets_when_the_copy_makes_progress(tmp_path: Path):
    # ~4.3 MB, a drop every 1.2 MB: more drops than link_retries, but each stretch moves > 1 MB.
    path = tmp_path / "Light.fit"
    size = write_fits(path, naxis1=1200, naxis2=1800, pattern=4)
    data = path.read_bytes()
    state = {"served": 0, "marks": [1_200_000, 2_400_000, 3_600_000]}

    def open_remote():
        return _Marked(data, state)

    result = pull_resumable(
        open_remote,
        tmp_path / "out.part",
        size=size,
        link_retries=2,
        backoff_s=[0],
        sleep=lambda _s: False,
    )
    assert result.sha256 == __import__("hashlib").sha256(data).hexdigest()
    assert state["marks"] == []


class _Marked:
    def __init__(self, data: bytes, state: dict) -> None:
        self.data = data
        self.state = state
        self.pos = 0

    def read(self, n: int) -> bytes:
        marks = self.state["marks"]
        if marks and self.state["served"] >= marks[0]:
            marks.pop(0)
            raise SmbLinkError("connection lost")
        chunk = self.data[self.pos : self.pos + n]
        self.pos += len(chunk)
        self.state["served"] += len(chunk)
        return chunk

    def seek(self, off: int, _whence: int = 0) -> int:
        self.pos = off
        return off

    def close(self) -> None:
        return None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None


@pytest.mark.parametrize("position", [0, None])
def test_resume_never_appends_from_an_unusable_cursor(tmp_path, position):
    partial = tmp_path / "frame.part"
    partial.write_bytes(b"first")
    remote = object() if position is None else type("WrongOffset", (), {"seek": lambda self, n: position})()
    with pytest.raises(SmbLinkError, match="resume"):
        pull_resumable(lambda: remote, partial, size=10, link_retries=0)
    assert partial.read_bytes() == b"first"


def test_failed_local_sync_retries_without_another_remote_open(tmp_path, monkeypatch):
    import errno
    import io
    import os

    path = tmp_path / "Light.fit"
    write_fits(path, naxis1=16, naxis2=16)
    data = path.read_bytes()
    spool = tmp_path / "frame.part"
    sync = os.fsync
    attempts = []

    def sync_once(fd):
        attempts.append(fd)
        if len(attempts) == 1:
            raise OSError(errno.ENOSPC, "disk full")
        sync(fd)

    monkeypatch.setattr(os, "fsync", sync_once)
    with pytest.raises(OSError) as error:
        pull_resumable(lambda: io.BytesIO(data), spool, size=len(data))
    assert error.value.errno == errno.ENOSPC
    assert not isinstance(error.value, SmbLinkError)
    result = pull_resumable(lambda: pytest.fail("downloaded twice"), spool, size=len(data))
    assert result.resumed and len(attempts) == 2
    assert spool.read_bytes() == data
