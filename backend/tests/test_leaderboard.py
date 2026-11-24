"""Plan step 8 / SPEC rig_avatars §4 with the CDS clarifications (Q3 example, Q4 scaled absolute thresholds, Q5 ecc
caps): star_rating boundaries, points and rounding, the screen 22/23 numbers, tie-break, anti-gaming zeros, frozen
vs final, the engine wiring (PSF measured on arrival, rated in the manifest) and the API.
None of this existed on 0babbba (no engine.quality, no /leaderboard routes, minutes-only leaderboard)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.engine import quality as Q

T0 = datetime(2026, 11, 24, 22, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------- star_rating table
@pytest.mark.parametrize("fwhm_as,stars", [(8.0, 5), (8.001, 4), (9.5, 4), (9.501, 3), (11.0, 3), (11.001, 2),
                                           (13.0, 2), (13.001, 1)])
def test_relative_boundaries_are_inclusive(fwhm_as, stars):
    # median 10", scale 1"/px (floor 2"), 20 subs, 2 rigs: r = fwhm / 10
    assert Q.star_rating(fwhm_as, None, 1.0, 10.0, 20, 2) == stars


def test_sampling_floor_dominates_cds_q3_example():
    """CDS Q3: 4.8" at 3.10"/px, floor 6.2", r = 0.77 -> ★5 ("Sharp for this rig")."""
    d = Q.rate(4.8 / 3.10, None, 3.10, 2.6, 30, 4)
    assert d["stars"] == 5 and d["mode"] == "relative" and d["ref_as"] == 6.2 and round(d["r"], 2) == 0.77
    # plan worked example: 1.9 px = 5.89", r = 0.95 -> ★4 (boundary inclusive)
    assert Q.star_rating(1.9, None, 3.10, 2.6, 30, 4) == 4


@pytest.mark.parametrize("n_subs,n_rigs,mode", [(19, 2, "absolute"), (20, 2, "relative"), (20, 1, "absolute"),
                                                (200, 1, "absolute")])
def test_absolute_fallback_below_20_subs_or_2_rigs(n_subs, n_rigs, mode):
    assert Q.rate(2.0, None, 1.0, 2.0, n_subs, n_rigs)["mode"] == mode


@pytest.mark.parametrize("scale,fwhm_as,stars", [
    (0.5, 1.8, 5), (0.5, 1.81, 4), (0.5, 4.5, 2), (0.5, 4.51, 1),     # floor 1": k = 1, the plain thresholds
    (3.10, 6.2, 5), (3.10, 6.21, 4), (3.10, 8.26, 4), (3.10, 8.27, 3), (3.10, 15.5, 2), (3.10, 15.6, 1),  # floor 6.2": k = 3.444
])
def test_absolute_thresholds_scale_with_the_floor_cds_q4(scale, fwhm_as, stars):
    assert Q.star_rating(fwhm_as / scale, None, scale, None, 3, 1) == stars


@pytest.mark.parametrize("ecc,stars", [(0.49, 5), (0.50, 3), (0.59, 3), (0.60, 2), (0.9, 2)])
def test_eccentricity_caps_cds_q5(ecc, stars):
    assert Q.star_rating(1.0, ecc, 1.0, 10.0, 20, 2) == stars


def test_cap_never_raises_a_rating():
    assert Q.star_rating(14.0, 0.55, 1.0, 10.0, 20, 2) == 1


def test_missing_scale_is_unrated_never_guessed():
    d = Q.rate(3.0, 0.2, None, 2.5, 30, 3)
    assert d["stars"] is None and "pixel scale" in d["why"]
    rec = _rec("a", "1", 240, None, scale=None)
    Q.rate_sub(rec, {})
    assert rec["stars"] is None and rec["points"] == 0.0 and rec["rating"]["scale_src"] == "none"


# ---------------------------------------------------------------- per-sub records
def _rec(sid, member, exptime, fwhm_px, scale=1.0, at=None, rig="r1", ecc=0.2, date_obs=None, sha=None):
    at = at or T0
    return {"id": sid, "member": member, "rig": rig, "status": "accepted", "received_at": at.isoformat(),
            "sha256": sha or sid, "rig_profile": {"rig_id": rig, "image_scale_arcsec_px": scale} if scale else None,
            "header": {"exptime": exptime, "date_obs": (date_obs or at).isoformat()},
            "psf": {"fwhm_px": fwhm_px, "ecc": ecc, "hfr_px": fwhm_px / 2 if fwhm_px else None, "round_pct": 90.0} if fwhm_px else None,
            "quality": {"fwhm": fwhm_px, "eccentricity": ecc}}


def test_scale_source_order():
    r = _rec("a", "1", 60, 2.0, scale=3.1)
    assert Q.sub_scale(r) == (3.1, "rig")
    r["header"]["pixscale"] = 3.05
    assert Q.sub_scale(r) == (3.05, "plate solve")
    r = _rec("b", "1", 60, 2.0, scale=None)
    r["header"].update(xpixsz=3.76, focallen=250.0)
    assert Q.sub_scale(r)[1] == "header optics" and abs(Q.sub_scale(r)[0] - 3.102) < 0.001


def test_seestar_fractional_minutes_and_points():
    """10 s subs: 0.1667 min x ★3 = 0.5 pts, unrounded internally; the total rounds half up."""
    subs = {}
    for i in range(3):
        r = _rec(f"s{i}", "9", 10, 2.2, scale=2.4, at=T0 + timedelta(seconds=11 * i))  # 5.28": floor 4.8 -> abs k=2.667
        Q.rate_sub(r, subs)
        subs[r["id"]] = r
    assert all(r["stars"] == 4 for r in subs.values())  # 5.28" <= 2.4 x 2.667 = 6.4"
    assert abs(subs["s0"]["points"] - 10 / 60 * 4) < 1e-12
    row = Q.standings([{"subs": subs, "members": {"9": {"name": "Jenna"}}}])[0]
    assert row["points"] == 2 and row["minutes"] == 0.5 and row["avg_stars"] == 4.0  # 2.0 exact


def test_half_up():
    assert [Q.half_up(x) for x in (0.5, 1.5, 2.5, 391.5, 391.49999)] == [1, 2, 3, 392, 391]


def _subs_with(member, plan, at=T0, prefix=None):
    """plan: [(stars, minutes_each, count)] -> already-rated records (as stored in the manifest)."""
    out, i = {}, 0
    for stars, mins, count in plan:
        for _ in range(count):
            sid = f"{prefix or member}{i:03d}"
            out[sid] = {"id": sid, "member": member, "status": "accepted", "received_at": (at + timedelta(minutes=i)).isoformat(),
                        "header": {"exptime": mins * 60}, "stars": stars, "points": mins * stars,
                        "rating": {"fwhm_as": 6.0 - stars * 0.5, "final": False}, "rig_profile": {"camera": "ZWO ASI2600MC Pro"}}
            i += 1
    return out


def test_screen_22_numbers_justin_392_marco_200():
    justin = _subs_with("4", [(5, 4, 8), (4, 4, 10), (3, 4, 6)])  # 32 min ★5 + 40 ★4 + 24 ★3
    marco = _subs_with("7", [(4, 5, 4), (3, 5, 6), (2, 5, 4)])     # 80 + 90 + 40 = 210 ... adjusted below
    marco = _subs_with("7", [(4, 5, 4), (3, 5, 4), (2, 5, 6)])     # 80 + 60 + 60 = 200, 70 min
    rows = Q.standings([{"subs": {**justin, **marco}, "members": {"4": {"name": "Justin"}, "7": {"name": "Marco"}}}])
    j, m = rows
    assert (j["name"], j["points"], j["minutes"], j["avg_stars"], j["rank"]) == ("Justin", 392, 96.0, 4.1, 1)
    assert j["tiers"] == {"5": 32.0, "4": 40.0, "3": 24.0, "2": 0.0, "1": 0.0}
    assert (m["name"], m["points"], m["minutes"], m["avg_stars"]) == ("Marco", 200, 70.0, 2.9)
    assert j["best_sub"] and j["subs"] == 24


def test_tie_break_more_five_star_minutes_then_earlier_last_sub():
    a = _subs_with("1", [(5, 2, 10)])              # 100 pts, 20 min ★5
    b = _subs_with("2", [(4, 5, 5)])               # 100 pts, 0 ★5
    c = _subs_with("3", [(5, 2, 10)], at=T0 - timedelta(hours=1))  # 100 pts, 20 ★5, earlier last sub
    rows = Q.standings([{"subs": {**a, **b, **c}, "members": {}}])
    assert [r["member"] for r in rows] == ["3", "1", "2"]


def test_zero_points_for_junk_exposure_and_near_duplicates():
    subs = {}
    first = _rec("a1", "1", 120, 2.0, date_obs=T0)
    Q.rate_sub(first, subs)
    subs["a1"] = first
    dup = _rec("a2", "1", 120, 2.0, at=T0 + timedelta(seconds=5), date_obs=T0 + timedelta(seconds=30))
    Q.rate_sub(dup, subs)
    assert dup["points"] == 0.0 and "duplicate" in dup["rating"]["flags"] and dup["rating"]["duplicate_of"] == "a1"
    other_rig = _rec("b1", "1", 120, 2.0, rig="r2", date_obs=T0 + timedelta(seconds=30))  # dual-rig member: fine
    Q.rate_sub(other_rig, subs)
    assert other_rig["points"] > 0
    long = _rec("c1", "1", 3600, 2.0, date_obs=T0 + timedelta(hours=2))
    Q.rate_sub(long, subs)
    assert long["points"] == 0.0 and long["rating"]["flags"] == ["exptime_out_of_range"]


def test_withdrawn_and_rejected_subs_are_not_rated_or_counted():
    subs = _subs_with("1", [(4, 4, 3)])
    subs["x"] = {**subs["1000"], "id": "x", "status": "withdrawn"}
    subs["y"] = {**subs["1000"], "id": "y", "status": "rejected"}
    Q.rerate_all(subs)
    assert "stars" not in subs["x"] and "stars" not in subs["y"]


def test_frozen_at_acceptance_then_final_rerate():
    """The first subs are rated in absolute mode (too few to compare); party end re-rates them against the night."""
    subs = {}
    for i in range(24):
        member = "1" if i % 2 else "2"
        fw = 2.0 if member == "1" else 3.0  # rig 1 sharper
        r = _rec(f"s{i:02d}", member, 60, fw, scale=1.0, rig=member, at=T0 + timedelta(minutes=i))
        Q.rate_sub(r, subs)
        subs[r["id"]] = r
    assert subs["s00"]["rating"]["mode"] == "absolute" and subs["s23"]["rating"]["mode"] == "relative"
    early = subs["s01"]["stars"]
    assert early == 5  # 2.0" absolute: <= 2.4 x k (k = 1.11) ... ★5 needs <= 2.0": exactly at the floor-scaled 1.8k
    Q.rerate_all(subs, final=True)
    assert all(r["rating"]["final"] and r["rating"]["mode"] == "relative" for r in subs.values())
    assert subs["s01"]["stars"] == 5 and subs["s00"]["stars"] == 2  # 2.0 / 2.5 = 0.8 -> ★5; 3.0 / 2.5 = 1.2 -> ★2


def test_median_uses_only_the_last_12_hours():
    subs = {}
    for i in range(20):
        r = _rec(f"o{i}", str(i % 2), 60, 10.0, at=T0 - timedelta(hours=20), rig=str(i % 2))
        subs[r["id"]] = r
    for i in range(20):
        r = _rec(f"n{i}", str(i % 2), 60, 3.0, at=T0 + timedelta(minutes=i), rig=str(i % 2))
        subs[r["id"]] = r
    probe = _rec("p", "0", 60, 3.0, at=T0 + timedelta(minutes=30), rig="0")
    Q.rate_sub(probe, subs)
    assert probe["rating"]["median_as"] == 3.0 and probe["stars"] == 3  # r = 1.0


# ---------------------------------------------------------------- engine wiring
def test_engine_measures_psf_and_rates_on_arrival(tmp_path):
    from app.engine.session import StackSession
    from engine_helpers import justin_rig, write_lights
    s = StackSession.create(tmp_path / "s", name="s")
    s.join("4", "Justin")
    prof = {"rig_id": 12, "name": "Backyard EAA", "camera": "ZWO ASI2600MC Pro", "image_scale_arcsec_px": 1.29}
    from astropy.io import fits
    paths = write_lights(tmp_path / "l", justin_rig(), 3)
    for i, p in enumerate(paths):  # distinct capture times (the synthetic writer stamps one time on all)
        with fits.open(p, mode="update") as h:
            h[0].header["DATE-OBS"] = (T0 + timedelta(minutes=2 * i)).strftime("%Y-%m-%dT%H:%M:%S")
    recs = [s.add_sub("4", p, rig="r12", rig_profile=prof) for p in paths]
    acc = [r for r in recs if r["status"] == "accepted"]
    assert acc
    for r in acc:
        assert r["psf"] and r["psf"]["fwhm_px"] > 0
        assert r["stars"] in (1, 2, 3, 4, 5)
        # the synthetic lights carry a WCS, so the plate-solve scale wins over the rig's
        assert r["rating"]["scale_src"] == "plate solve" and r["rating"]["mode"] == "absolute" and not r["rating"]["final"]
        assert abs(r["points"] - (r["header"]["exptime"] / 60) * r["stars"]) < 1e-9
    assert s.final_rerate() == len(acc)
    s = StackSession(s.root)
    assert all(s.m["subs"][r["id"]]["rating"]["final"] for r in acc)
    assert any(e["kind"] == "leaderboard" for e in s.m["events"])
    thumb = s.sub_thumb(acc[0]["id"])
    assert thumb and thumb.read_bytes()[:2] == b"\xff\xd8"


# ---------------------------------------------------------------- API
@pytest.fixture()
def api(monkeypatch, tmp_path):
    from app import engine_routes, party_logic, party_routes
    from app.db import Base
    from app.models import Party, PartyMember, User, utcnow
    from app.security import user_token
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(party_routes, "session", Session)
    monkeypatch.setattr(party_routes, "maybe_close_voting", lambda db, party: party)
    monkeypatch.setattr(engine_routes, "stacks_root", lambda: tmp_path)
    if hasattr(party_logic, "_member_activity_cache"):
        party_logic._member_activity_cache.clear()
    db = Session()
    users = [User(email=f"lb{i}@example.com", password_hash="x", display_name=n) for i, n in enumerate(["Justin", "Marco", "Zed"])]
    db.add_all(users)
    db.commit()
    p1 = Party(host_user_id=users[0].id, status="live", night_label="Tue", vote_closes_at=utcnow())
    p2 = Party(host_user_id=users[1].id, status="closed", night_label="Sun", vote_closes_at=utcnow())
    db.add_all([p1, p2])
    db.commit()
    for p, us in ((p1, users[:2]), (p2, users[1:])):
        for u in us:
            db.add(PartyMember(party_id=p.id, user_id=u.id))
    db.commit()
    j, m, z = (str(u.id) for u in users)
    tonight = {**_subs_with(j, [(5, 4, 8), (4, 4, 10), (3, 4, 6)]), **_subs_with(m, [(4, 5, 4), (3, 5, 4), (2, 5, 6)])}
    (tmp_path / "aaaaaa000001").mkdir()
    (tmp_path / "aaaaaa000001" / "manifest.json").write_text(json.dumps(
        {"id": "aaaaaa000001", "party_id": p1.id, "subs": tonight, "members": {j: {"name": "Justin"}, m: {"name": "Marco"}},
         "events": []}))
    # an older party: Marco + Zed; one of Marco's files was also uploaded tonight (same sha256): counted once
    older = {**_subs_with(m, [(5, 10, 6)], at=T0 - timedelta(days=3), prefix="old"), **_subs_with(z, [(3, 10, 3)], at=T0 - timedelta(days=3))}
    older["old000"]["sha256"] = "dup"
    tonight_first = next(iter(_subs_with(m, [(4, 5, 4)])))
    (tmp_path / "bbbbbb000002").mkdir()
    (tmp_path / "bbbbbb000002" / "manifest.json").write_text(json.dumps(
        {"id": "bbbbbb000002", "party_id": p2.id, "subs": older, "members": {m: {"name": "Marco"}, z: {"name": "Zed"}}}))
    app = FastAPI()
    app.include_router(party_routes.router)
    c = TestClient(app)
    auth = {n: {"Authorization": f"Bearer {user_token(u.id)}"} for n, u in zip(("Justin", "Marco", "Zed"), users)}
    yield c, p1.id, p2.id, auth, (j, m, z), tmp_path, tonight_first
    db.close()


def test_party_leaderboard_route(api):
    c, p1, _p2, auth, (j, m, _z), _root, _ = api
    assert c.get(f"/api/parties/{p1}/leaderboard").status_code == 401
    b = c.get(f"/api/parties/{p1}/leaderboard", headers=auth["Justin"]).json()
    assert [(r["name"], r["points"], r["minutes"], r["avg_stars"]) for r in b["rows"]] == [("Justin", 392, 96.0, 4.1), ("Marco", 200, 70.0, 2.9)]
    assert b["rows"][0]["is_you"] and b["rows"][0]["is_host"] and b["note"] == "Updates with every sub" and not b["final"]


def test_member_subs_route_sorted(api):
    c, p1, _p2, auth, (j, _m, _z), _root, _ = api
    r = c.get(f"/api/parties/{p1}/leaderboard/{j}/subs?sort=best", headers=auth["Marco"]).json()
    assert r["total_points"] == 392 and len(r["subs"]) == 24 and r["subs"][0]["stars"] == 5 and r["sort"] == "best"
    newest = c.get(f"/api/parties/{p1}/leaderboard/{j}/subs", headers=auth["Marco"]).json()["subs"]
    assert newest[0]["received_at"] > newest[-1]["received_at"]
    assert newest[0]["thumb_url"].startswith("/api/stacks/aaaaaa000001/subs/")
    assert abs(sum(s["points"] for s in newest) - 392) < 1e-9  # totals equal the per-sub sum
    assert c.get(f"/api/parties/{p1}/leaderboard/{j}/subs?sort=x", headers=auth["Marco"]).status_code == 422


def test_alltime_route_members_of_your_parties_hours_and_dedupe(api):
    c, _p1, _p2, auth, (j, m, z), _root, _ = api
    rows = c.get("/api/leaderboard/alltime", headers=auth["Justin"]).json()["rows"]
    names = [r["name"] for r in rows]
    assert "Zed" not in names  # Zed never shared a party with Justin
    marco = next(r for r in rows if r["name"] == "Marco")
    assert marco["parties"] == 2 and marco["points"] == 200 + 300 and marco["hours"] == round((70 + 60) / 60, 2)
    zrows = c.get("/api/leaderboard/alltime", headers=auth["Zed"]).json()["rows"]
    assert {r["name"] for r in zrows} == {"Marco", "Zed"}


def test_alltime_counts_a_file_once_per_user(api):
    c, _p1, _p2, auth, (j, m, z), root, tonight_first = api
    mf = root / "aaaaaa000001" / "manifest.json"
    man = json.loads(mf.read_text())
    man["subs"][tonight_first]["sha256"] = "dup"  # the same file in both parties: the earlier party wins
    mf.write_text(json.dumps(man))
    marco = next(r for r in c.get("/api/leaderboard/alltime", headers=auth["Marco"]).json()["rows"] if r["name"] == "Marco")
    assert marco["points"] == 500 - 20 and marco["subs"] == 14 + 6 - 1


def test_end_party_finalizes_and_posts_the_podium(api):
    from app import party_routes
    from app.models import PartyMessage
    c, p1, _p2, auth, (j, m, _z), root, _ = api
    assert c.post(f"/api/parties/{p1}/end", headers=auth["Marco"]).status_code == 403
    assert c.post(f"/api/parties/{p1}/end", headers=auth["Justin"]).status_code == 200
    man = json.loads((root / "aaaaaa000001" / "manifest.json").read_text())
    assert man.get("leaderboard_final_at") and all(s["rating"]["final"] for s in man["subs"].values())
    with party_routes.session() as db:
        bodies = [x.body for x in db.query(PartyMessage).filter(PartyMessage.party_id == p1).all()]
    # (these fixture subs carry no PSF, so the final re-rate leaves them unrated: 0 pts; the podium line still posts)
    assert any(b.startswith("Final leaderboard: 1st ") for b in bodies), bodies
    assert c.get(f"/api/parties/{p1}/leaderboard", headers=auth["Justin"]).json()["note"] == "Final"
