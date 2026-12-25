"""Party-wide calibration: amp-glow cameras need a real dark set; a 2600 does not. Tests clean up their own files."""
from __future__ import annotations

import json
import shutil

from test_party_multi import env  # noqa: F401
from test_phase2_access import _user, _voting

from app.party_calibration import (
    MIN_DARKS, RUIN, assess, read_party_frames, requester_darks_warning,
)

AMY = {"id": 1, "display_name": "Amy", "camera": "ZWO ASI294MC Pro", "rig": "Wide"}
JUSTIN = {"id": 2, "display_name": "Justin", "camera": "ZWO ASI2600MC Pro", "rig": "Newt"}
LEO = {"id": 3, "display_name": "Leo", "camera": "ZWO ASI294MM Pro", "rig": "Mono"}


def _frame(n, member, kind="dark", camera="ZWO ASI294MC Pro", gain=120, offset=30, exposure_s=180, temperature_c=-10.0):
    return [{"member_id": member, "kind": kind, "camera": camera, "gain": gain, "offset": offset,
             "exposure_s": exposure_s, "temperature_c": temperature_c} for _ in range(n)]


def _light(member, camera="ZWO ASI294MC Pro", gain=120, offset=30, exposure_s=180, temperature_c=-10.0):
    return {"member_id": member, "camera": camera, "gain": gain, "offset": offset,
            "exposure_s": exposure_s, "temperature_c": temperature_c}


def _cam(summary, name):
    return next(camera for camera in summary["cameras"] if camera["camera"] == name)


def _kind(camera, kind):
    return next(row for row in camera["kinds"] if row["kind"] == kind)


def test_asi294_without_darks_is_insufficient_and_names_the_rig():
    summary = assess([AMY], [], [])
    camera = _cam(summary, "ZWO ASI294MC Pro")
    assert summary["insufficient"] is True
    assert camera["status"] == "insufficient" and camera["needs_darks"] is True and camera["darks"] == "required"
    assert "amp glow" in camera["reason"].lower()
    assert _kind(camera, "dark")["mark"] == "cross" and _kind(camera, "dark")["required"] is True
    assert "Amy's Wide" in summary["warning"] and "need 15" in summary["warning"] and RUIN in summary["warning"]


def test_asi2600_without_darks_is_sufficient():
    frames = (_frame(20, 2, "flat", camera="ZWO ASI2600MC Pro", exposure_s=0.2, temperature_c=None)
              + _frame(20, 2, "darkflat", camera="ZWO ASI2600MC Pro", exposure_s=0.2, temperature_c=None))
    summary = assess([JUSTIN], frames, [])
    camera = _cam(summary, "ZWO ASI2600MC Pro")
    assert summary["insufficient"] is False and summary["warning"] is None
    assert camera["status"] == "sufficient" and camera["needs_darks"] is False
    assert _kind(camera, "flat")["mark"] == "check"
    assert _kind(camera, "darkflat")["mark"] == "check"
    dark = _kind(camera, "dark")
    assert dark["mark"] == "cross" and dark["required"] is False and dark["count"] == 0


def test_mixed_party_flags_only_the_camera_that_needs_darks():
    frames = (_frame(20, 2, "flat", camera="ZWO ASI2600MC Pro", exposure_s=0.2, temperature_c=None)
              + _frame(20, 2, "bias", camera="ZWO ASI2600MC Pro", exposure_s=0, temperature_c=-10))
    summary = assess([AMY, JUSTIN], frames, [])
    assert summary["insufficient"] is True
    assert _cam(summary, "ZWO ASI294MC Pro")["status"] == "insufficient"
    assert _cam(summary, "ZWO ASI2600MC Pro")["status"] == "sufficient"
    assert "Amy" in summary["warning"] and "Justin" not in summary["warning"]
    assert RUIN in summary["warning"]


def test_fifteen_matching_darks_are_enough_and_fourteen_are_not():
    lights = [_light(1)]
    short = assess([AMY], _frame(MIN_DARKS - 1, 1), lights)
    assert short["insufficient"] is True and "has 14 matching darks" in short["warning"]
    enough = assess([AMY], _frame(MIN_DARKS, 1), lights)
    assert enough["insufficient"] is False
    assert _kind(_cam(enough, "ZWO ASI294MC Pro"), "dark")["mark"] == "check"


def test_darks_must_match_gain_offset_exposure_and_temperature():
    lights = [_light(1, temperature_c=-10)]
    warm = assess([AMY], _frame(MIN_DARKS, 1, temperature_c=-12.0), lights)
    assert warm["insufficient"] is False  # 2.0 C is inside the tolerance
    too_warm = assess([AMY], _frame(MIN_DARKS, 1, temperature_c=-12.2), lights)
    assert too_warm["insufficient"] is True and "has 0 matching darks" in too_warm["warning"]
    other_gain = assess([AMY], _frame(MIN_DARKS, 1, gain=200), lights)
    assert other_gain["insufficient"] is True
    other_offset = assess([AMY], _frame(MIN_DARKS, 1, offset=8), lights)
    assert other_offset["insufficient"] is True
    other_exposure = assess([AMY], _frame(MIN_DARKS, 1, exposure_s=300), lights)
    assert other_exposure["insufficient"] is True


def test_another_members_darks_do_not_cover_this_rig():
    lights = [_light(1), _light(3, camera="ZWO ASI294MM Pro")]
    frames = _frame(MIN_DARKS, 3, camera="ZWO ASI294MM Pro")
    summary = assess([AMY, LEO], frames, lights)
    assert summary["insufficient"] is True
    assert "Amy's Wide" in summary["warning"]
    assert "Leo" not in summary["warning"]
    assert _cam(summary, "ZWO ASI294MC Pro")["status"] == "insufficient"
    assert _cam(summary, "ZWO ASI294MM Pro")["status"] == "sufficient"


def test_unknown_camera_recommends_darks():
    member = {"id": 4, "display_name": "Sam", "camera": "QHY268C", "rig": "Refractor"}
    summary = assess([member], [], [])
    camera = summary["cameras"][0]
    assert camera["darks"] == "recommended" and camera["needs_darks"] is True
    assert summary["insufficient"] is True and "Sam's Refractor" in summary["warning"]


def test_join_warning_only_when_that_camera_needs_darks_and_has_none():
    warning = requester_darks_warning("ZWO ASI294MC Pro", {"darks": False})
    assert warning and "amp glow" in warning and RUIN in warning
    assert requester_darks_warning("ASI294MM", None) and "amp glow" in requester_darks_warning("ASI294MM", None)
    assert requester_darks_warning("ZWO ASI294MC Pro", {"darks": True}) is None
    assert requester_darks_warning("ZWO ASI2600MC Pro", {"darks": False}) is None
    assert requester_darks_warning(None, None) is None
    unknown = requester_darks_warning("Some Odd Camera", None)
    assert unknown and "recommended" in unknown and RUIN in unknown


def _keys(node, found):
    if isinstance(node, dict):
        found.update(node)
        for value in node.values():
            _keys(value, found)
    elif isinstance(node, list):
        for value in node:
            _keys(value, found)


def test_uploaded_frames_group_by_header_and_keep_no_paths(tmp_path, monkeypatch):
    """A real FITS header supplies the group. The original filename, a LAN address and the coordinates stay out."""
    root = tmp_path / "stacks"
    monkeypatch.setattr("app.engine_routes.stacks_root", lambda: root)
    try:
        raw = root / "abc123def456" / "calib" / "1" / "default" / "raw"
        (raw / "dark").mkdir(parents=True)
        from astropy.io import fits
        import numpy as np
        path = raw / "dark" / "0000.fits"
        hdu = fits.PrimaryHDU(np.zeros((2, 2), dtype=np.uint16))
        hdu.header["INSTRUME"] = "ZWO ASI294MC Pro"
        hdu.header["GAIN"] = 120
        hdu.header["OFFSET"] = 30
        hdu.header["EXPTIME"] = 180.0
        hdu.header["CCD-TEMP"] = -10.0
        hdu.header["RA"] = 83.822
        hdu.header["DEC"] = -5.391
        hdu.header["COMMENT"] = "copied from a private camera address"
        hdu.writeto(path)
        (raw / "frames.json").write_text(json.dumps([{
            "kind": "dark", "file": "dark/0000.fits",
            "filename": "/Users/ada/Pictures/secret-dark.fits", "sha256": "abc",
        }]))
        (root / "abc123def456" / "manifest.json").write_text(json.dumps({
            "party_id": 7,
            "subs": {"s1": {"member": "1", "status": "accepted", "header": {
                "instrument": "ZWO ASI294MC Pro", "gain": 120, "offset": 30, "exptime": 180, "ccd_temp": -10,
                "ra": 83.822, "dec": -5.391,
            }}},
        }))
        frames, lights = read_party_frames(7, [AMY])
        summary = assess([AMY], frames, lights)
        group = _cam(summary, "ZWO ASI294MC Pro")["groups"][0]
        assert group["kind"] == "dark" and group["gain"] == 120 and group["offset"] == 30
        assert group["exposure_s"] == 180 and group["temperature_c"] == -10 and group["count"] == 1
        assert group["members"] == [{"id": 1, "display_name": "Amy", "count": 1}]
        assert lights[0]["gain"] == 120 and "ra" not in lights[0]
        blob = json.dumps(summary)
        keys: set[str] = set()
        _keys(summary, keys)
        assert keys.isdisjoint({"latitude", "longitude", "ra", "dec", "file", "filename", "path", "sha256", "ip"})
        assert "/Users" not in blob and "Pictures" not in blob and "private camera address" not in blob and "83.822" not in blob
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_party_payload_shows_calibration_to_host_and_members_only(env, monkeypatch):  # noqa: F811
    from app import party_calibration as PC
    from app import rigs as R
    from app.models import Rig

    PC._party_cache.clear()
    PC._header_cache.clear()
    client, _old, auth, Session, stacks = env
    try:
        monkeypatch.setattr("app.leaderboard._manifests", lambda: iter([]))
        pid = _voting(client, auth, name="Calibration", visibility="invite")["id"]

        def add_rig(who, camera):
            spec = R.validate({"name": "Wide" if "294" in camera else "Newt",
                               "camera": {"model": camera, "color": "osc", "pixel_um": 3.76, "width_px": 4144, "height_px": 2822},
                               "telescope": {"model": "Test scope", "aperture_mm": 80, "focal_mm": 400},
                               "mount": {"model": "AM5"}, "binning": 1})
            with Session() as db:
                db.add(Rig(user_id=_user(env, who), name=spec["name"], spec=json.dumps(spec), is_default=True))
                db.commit()

        add_rig("Justin", "ZWO ASI294MC Pro")
        add_rig("Amy", "ZWO ASI2600MC Pro")
        add_rig("Eve", "ZWO ASI294MM Pro")
        for who in ("Amy", "Eve"):
            joined = client.post(f"/api/parties/{pid}/join", json={"accept_terms": True, "role": "contributor"}, headers=auth[who])
            assert joined.status_code == 200, joined.text
            assert joined.json().get("status") == "pending"
        host = client.get(f"/api/parties/{pid}", headers=auth["Justin"]).json()["party"]
        requests = {row["display_name"]: row for row in host["access"]["join_requests"]}
        assert requests["Eve"]["camera"] == "ZWO ASI294MM Pro"
        assert requests["Eve"]["darks_warning"] and "amp glow" in requests["Eve"]["darks_warning"] and RUIN in requests["Eve"]["darks_warning"]
        assert requests["Amy"]["darks_warning"] is None  # 2600 does not need darks
        assert client.post(f"/api/parties/{pid}/members/{_user(env, 'Amy')}/review",
                           json={"decision": "approve"}, headers=auth["Justin"]).status_code == 200
        PC._party_cache.clear()
        party = client.get(f"/api/parties/{pid}", headers=auth["Justin"]).json()["party"]
        summary = party["party_calibration"]
        assert summary["insufficient"] is True
        by_name = {camera["camera"]: camera for camera in summary["cameras"]}
        assert by_name["ZWO ASI294MC Pro"]["status"] == "insufficient"
        assert by_name["ZWO ASI2600MC Pro"]["status"] == "sufficient"
        assert "Justin" in summary["warning"] and RUIN in summary["warning"]
        blob = json.dumps(summary)
        assert "latitude" not in blob and "longitude" not in blob and "/Users" not in blob and "192.168" not in blob
        # Amy is a member now, so she sees the same summary. Eve is still waiting, and an outsider sees nothing.
        amy = client.get(f"/api/parties/{pid}", headers=auth["Amy"]).json()["party"]
        assert amy["party_calibration"]["insufficient"] is True
        assert client.get(f"/api/parties/{pid}", headers=auth["Eve"]).json()["party"]["party_calibration"] is None
        assert client.get(f"/api/parties/{pid}").json()["party"]["party_calibration"] is None
    finally:
        PC._party_cache.clear()
        PC._header_cache.clear()
        shutil.rmtree(stacks, ignore_errors=True)
