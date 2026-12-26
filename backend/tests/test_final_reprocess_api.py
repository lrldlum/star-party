"""In-app final reprocess: host-only job, duplicate protection, and Masters registration."""
from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS

from app import final_masters, final_reprocess_routes, library_routes, party_routes
from app.engine.session import StackSession
from app.models import User
from test_party_multi import env  # noqa: F401


STACK_ID = "abcdef123456"


def _create(client, auth, who="Justin"):
    response = client.post(
        "/api/parties",
        json={"target": {"name": "IC 342", "ra": 56.7, "dec": 68.1}},
        headers=auth[who],
    )
    assert response.status_code == 200, response.text
    return response.json()


def _light(session, sid, name, scale, member, *, bayer=False):
    grid = WCS(naxis=2)
    grid.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    grid.wcs.crval = [23, 45]
    grid.wcs.crpix = [8.5, 8.5]
    grid.wcs.cdelt = [-scale / 3600, scale / 3600]
    header = grid.to_header()
    header["FILTER"] = name
    header["EXPTIME"] = 30
    if bayer:
        header["BAYERPAT"] = "RGGB"
    data = np.broadcast_to(100 + np.arange(16) - 7.5, (16, 16)).astype(np.float32)
    fits.writeto(session._raw_path(sid), data, header)
    session.m["subs"][sid] = {"id": sid, "status": "accepted", "member": member, "rig": "default"}


def _stack_for(stacks: Path, party_id: int, host_id: int, member_id: int | None = None) -> Path:
    root = stacks / STACK_ID
    session = StackSession.create(root, live={"cosmetic": False}, session_id=STACK_ID)
    host = str(host_id)
    session.join(host)
    if member_id is not None:
        session.join(str(member_id))
    (root / "raw").mkdir(exist_ok=True)
    _light(session, "mono", "Ha", 1, host)
    _light(session, "color", "Clear", 2, host, bayer=True)
    _light(session, "fine", "Ha", 1, host)
    session.m["party_id"] = party_id
    session.m["reference"] = {"sub": "mono"}
    session.m["members"][host] = {**(session.m["members"].get(host) or {}), "host": True}
    session._save()
    bias = root / "bias.fits"
    fits.writeto(bias, np.full((16, 16), 10, dtype=np.float32))
    session.set_calibration(host, bias=[bias])
    return root


def _ready(env, monkeypatch):
    client, _old, auth, Session, stacks = env
    monkeypatch.setattr(final_reprocess_routes, "session", Session)
    monkeypatch.setattr(library_routes, "session", Session)
    monkeypatch.setattr(party_routes, "session", Session)
    client.app.include_router(final_reprocess_routes.router)
    client.app.include_router(library_routes.router)
    party = _create(client, auth)
    client.post(f"/api/parties/{party['id']}/join", headers=auth["Amy"])
    with Session() as db:
        justin = db.query(User).filter_by(display_name="Justin").one()
        amy = db.query(User).filter_by(display_name="Amy").one()
    stacks.mkdir(parents=True, exist_ok=True)
    root = _stack_for(stacks, party["id"], justin.id, amy.id)
    return client, auth, Session, party, root


def _wait(client, auth, party_id, timeout=40):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/api/parties/{party_id}/final-reprocess", headers=auth["Justin"]).json()
        if last.get("state") in {"completed", "failed"}:
            return last
        time.sleep(0.05)
    raise AssertionError(last)


def test_final_reprocess_is_host_only_and_requires_a_closed_party(env, monkeypatch):
    client, auth, _Session, party, _root = _ready(env, monkeypatch)
    open_denied = client.post(f"/api/parties/{party['id']}/final-reprocess", headers=auth["Justin"])
    assert open_denied.status_code == 409
    client.post(f"/api/parties/{party['id']}/end", headers=auth["Justin"])
    assert client.post(f"/api/parties/{party['id']}/final-reprocess").status_code == 401
    member = client.post(f"/api/parties/{party['id']}/final-reprocess", headers=auth["Amy"])
    assert member.status_code == 403
    assert "host" in member.json()["detail"].lower()
    stranger = client.get(f"/api/parties/{party['id']}/final-reprocess", headers=auth["Eve"])
    assert stranger.status_code == 403


def test_final_reprocess_registers_wide_and_detail_masters(env, monkeypatch):
    client, auth, _Session, party, root = _ready(env, monkeypatch)
    client.post(f"/api/parties/{party['id']}/end", headers=auth["Justin"])
    started = client.post(f"/api/parties/{party['id']}/final-reprocess", headers=auth["Justin"])
    assert started.status_code == 202, started.text
    assert started.json()["state"] in {"queued", "running"}
    done = _wait(client, auth, party["id"])
    assert done["state"] == "completed", done
    kinds = {row["kind"] for row in done["masters"]}
    assert kinds == {"wide", "detail"}
    destination = root / "final_reprocess" / done["signature"]
    for layer in ("wide", "detail"):
        for name in ("master.fits", "master.tif", "master.png", "master.jpg"):
            assert (destination / layer / name).is_file(), name
    lib = client.get("/api/library", headers=auth["Justin"]).json()
    listed = [row for row in lib["masters"] if row["kind"] in {"wide", "detail"}]
    assert {row["kind"] for row in listed} == {"wide", "detail"}
    assert all(row["downloads"]["fits"] and row["downloads"]["jpeg"] for row in listed)
    fits_dl = client.get(listed[0]["downloads"]["fits"], headers=auth["Amy"])
    assert fits_dl.status_code == 200
    assert fits_dl.content[:6] == b"SIMPLE"
    jpeg_dl = client.get(listed[0]["downloads"]["jpeg"], headers=auth["Justin"])
    assert jpeg_dl.status_code == 200 and jpeg_dl.content[:2] == b"\xff\xd8"
    tiff_dl = client.get(listed[0]["downloads"]["tiff"], headers=auth["Justin"])
    png_dl = client.get(listed[0]["downloads"]["png"], headers=auth["Justin"])
    assert tiff_dl.status_code == 200 and png_dl.status_code == 200
    again = client.post(f"/api/parties/{party['id']}/final-reprocess", headers=auth["Justin"])
    assert again.status_code == 202
    done_again = _wait(client, auth, party["id"])
    assert done_again["state"] == "completed"
    assert done_again["signature"] == done["signature"]


def test_duplicate_final_reprocess_is_rejected_while_running(env, monkeypatch):
    client, auth, _Session, party, root = _ready(env, monkeypatch)
    client.post(f"/api/parties/{party['id']}/end", headers=auth["Justin"])
    started = threading.Event()
    release = threading.Event()
    real = final_masters.final_reprocess

    def blocked(path, **kwargs):
        started.set()
        assert release.wait(10)
        return real(path, **kwargs)

    monkeypatch.setattr(final_masters, "final_reprocess", blocked)
    first = client.post(f"/api/parties/{party['id']}/final-reprocess", headers=auth["Justin"])
    assert first.status_code == 202
    assert started.wait(5)
    second = client.post(f"/api/parties/{party['id']}/final-reprocess", headers=auth["Justin"])
    assert second.status_code == 409
    release.set()
    final_masters.wait_until_idle(root.name, timeout=40)
    done = _wait(client, auth, party["id"])
    assert done["state"] == "completed", done
