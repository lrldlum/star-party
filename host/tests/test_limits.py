"""Upload limits and the stack semaphore."""

from __future__ import annotations

import threading

import pytest
from fastapi import HTTPException

from host.core.limits import (
    GuestBuckets,
    concurrent_stack_slot,
    configure_member_rate,
    confine,
    enforce_fits_header,
    enforce_host_upload,
    reset_limits,
    safe_filename,
)


@pytest.fixture(autouse=True)
def _host(monkeypatch):
    monkeypatch.setenv("HOST_MODE", "1")
    reset_limits()
    yield
    reset_limits()


def test_bad_names_and_magic_and_size():
    with pytest.raises(HTTPException) as escaped:
        safe_filename("../../etc/passwd")
    assert escaped.value.status_code == 415
    with pytest.raises(HTTPException):
        safe_filename("/tmp/x.fits")
    assert safe_filename("folder/light.fits") == "light.fits"
    with pytest.raises(HTTPException) as huge:
        enforce_host_upload("a.fits", 401 * 1024 * 1024, "member")
    assert huge.value.status_code == 413
    with pytest.raises(HTTPException) as kind:
        enforce_host_upload("a.txt", 10, "member")
    assert kind.value.status_code == 415
    with pytest.raises(HTTPException) as magic:
        enforce_fits_header(b"not fits")
    assert magic.value.status_code == 415
    enforce_fits_header(b"SIMPLE  =                    T")
    enforce_fits_header(b"XISF0100" + b"\x00" * 8)
    enforce_fits_header(b"II*\x00" + b"\x00" * 8)
    assert enforce_host_upload("light.xisf", 10, "member") == "light.xisf"
    assert enforce_host_upload("light.tif", 10, "member") == "light.tif"
    assert enforce_host_upload("light.tiff", 10, "member") == "light.tiff"


def test_symlink_and_dotdot_stay_inside(tmp_path):
    root = tmp_path / "party"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    link = root / "link"
    link.symlink_to(outside)
    with pytest.raises(ValueError):
        confine(root, link / "secret")
    with pytest.raises(ValueError):
        confine(root, root / ".." / "outside" / "x")
    inside = confine(root, root / "stacks" / "ab" / "in.fits")
    assert root.resolve() in inside.parents


def test_tunnel_guests_do_not_share_one_bucket():
    buckets = GuestBuckets(per_token=2, global_ceiling=3)
    assert buckets.hit("invite-a", 0) is None
    assert buckets.hit("invite-a", 1) is None
    assert buckets.hit("invite-a", 2) is not None
    assert buckets.hit("invite-b", 3) is None
    assert buckets.hit("invite-c", 4) is not None


def test_member_rate_limit():
    configure_member_rate(2)
    assert enforce_host_upload("a.fits", 10, "member")
    assert enforce_host_upload("b.fits", 10, "member")
    with pytest.raises(HTTPException) as exc:
        enforce_host_upload("c.fits", 10, "member")
    assert exc.value.status_code == 429
    assert exc.value.headers["Retry-After"]


def test_semaphore_holds_the_second_caller():
    started = threading.Event()
    release = threading.Event()

    def hold():
        with concurrent_stack_slot(1):
            started.set()
            assert release.wait(2)

    first = threading.Thread(target=hold)
    first.start()
    assert started.wait(2)
    entered = threading.Event()

    def second():
        with concurrent_stack_slot(1):
            entered.set()

    other = threading.Thread(target=second)
    other.start()
    other.join(0.05)
    assert not entered.is_set()
    release.set()
    other.join(2)
    first.join(2)
    assert entered.is_set()
