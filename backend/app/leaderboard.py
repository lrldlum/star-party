"""Leaderboard API logic (SPEC rig_avatars §4.5, plan step 8): Tonight (this party) and All-time.

Ratings live per sub in the engine stack manifests (engine/quality.py). Tonight = the party's current engine stack
plus stacks retired from it by a target change. All-time = the same rule summed over every party, for the members
of the viewer's parties; a file (sha256) counts once per user, first party wins. No new database table: the
manifests are the source of truth (the plan's leaderboard_entries summary table is deferred, it would be the first
schema change of this branch)."""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .engine.quality import half_up, standings, sub_row
from .models import Party, PartyMember, User


def _manifests():
    from .engine_routes import _ID, stacks_root
    root = stacks_root()
    for d in sorted(root.iterdir()) if root.exists() else []:
        mf = d / "manifest.json"
        if not _ID.match(d.name) or not mf.exists():
            continue
        try:
            yield d.name, json.loads(mf.read_text())
        except (OSError, ValueError):
            continue


def party_manifests(party_id: int) -> list[tuple[str, dict]]:
    return [(sid, m) for sid, m in _manifests()
            if m.get("party_id") == party_id or m.get("retired_party_id") == party_id]


def _decorate(db: Session, party: Party, rows: list[dict]) -> list[dict]:
    from .party_logic import party_members
    members = {str(m["id"]): m for m in party_members(db, party)}
    for r in rows:
        mem = members.get(r["member"]) or {}
        r["name"] = mem.get("display_name") or r["name"]
        r["is_host"] = bool(mem.get("is_host"))
        r["avatar"] = (mem.get("rig") or {}) or None
        r["calibration"] = mem.get("calibration")
        snap = r.pop("rig") or {}
        r["rig"] = {"camera": snap.get("camera"), "telescope": snap.get("telescope"), "name": snap.get("name"),
                    "image_scale": snap.get("image_scale_arcsec_px")} if snap else None
    return rows


def party_board(db: Session, party: Party) -> dict:
    manifests = [m for _sid, m in party_manifests(party.id)]
    rows = _decorate(db, party, standings(manifests))
    rated = [((s.get("rating") or {}).get("fwhm_as")) for m in manifests for s in (m.get("subs") or {}).values()
             if s.get("status") == "accepted" and s.get("stars") is not None]
    rated = sorted(x for x in rated if x)
    median = rated[len(rated) // 2] if len(rated) % 2 else (sum(rated[len(rated) // 2 - 1:len(rated) // 2 + 1]) / 2 if rated else None)
    final = bool(rows) and all(r["final"] for r in rows)
    return {"party_id": party.id, "rows": rows, "final": final, "median_as": round(median, 3) if median else None,
            "rigs": len(rows), "total_minutes": round(sum(r["minutes"] for r in rows), 4),
            "mode": "relative" if len(rated) >= 20 and len(rows) >= 2 else "absolute",
            "note": "Final" if final else "Updates with every sub"}


def _refresh_stack_weights(stack_id: str, manifest: dict) -> dict:
    try:
        from .engine.session import StackSession
        from .engine_routes import stacks_root

        session = StackSession(stacks_root() / stack_id)
        with session._locked():
            session.refresh_stack_weights()
        return session.m
    except Exception:
        return manifest


def member_subs(db: Session, party: Party, member: int, sort: str = "newest") -> dict:
    out = []
    for stack_id, m in party_manifests(party.id):
        m = _refresh_stack_weights(stack_id, m)
        for sid, r in (m.get("subs") or {}).items():
            if str(r.get("member")) != str(member) or r.get("status") != "accepted":
                continue
            out.append({**sub_row(sid, r), "stack_id": stack_id,
                        "thumb_url": f"/api/stacks/{stack_id}/subs/{sid}/thumb.jpg"})
    if sort == "best":
        out.sort(key=lambda x: (-(x["stars"] or 0), x["fwhm_as"] or 1e9, x["received_at"] or ""))
    else:
        out.sort(key=lambda x: x["received_at"] or "", reverse=True)
    rows = [r for r in party_board(db, party)["rows"] if r["member"] == str(member)]
    me = rows[0] if rows else None
    psf = [x for x in out if x["fwhm_px"]]
    sharp = None
    if psf:
        mid = sorted(psf, key=lambda x: x["fwhm_px"])[len(psf) // 2]
        sharp = {"fwhm_px": mid["fwhm_px"], "fwhm_as": mid["fwhm_as"], "hfr_px": mid["hfr_px"], "round_pct": mid["round_pct"],
                 "scale": mid["scale"], "floor_as": mid["floor_as"]}
    return {"member": str(member), "summary": me, "subs": out, "sharpness": sharp,
            "total_points": me["points"] if me else 0, "sort": "best" if sort == "best" else "newest"}


def alltime(db: Session, viewer: User) -> dict:
    """Members of the viewer's parties, ranked over every party, in hours."""
    my_parties = set(db.scalars(select(PartyMember.party_id).where(PartyMember.user_id == viewer.id)).all())
    my_parties |= set(db.scalars(select(Party.id).where(Party.host_user_id == viewer.id)).all())
    people = set(db.scalars(select(PartyMember.user_id).where(PartyMember.party_id.in_(my_parties))).all()) if my_parties else set()
    people |= set(db.scalars(select(Party.host_user_id).where(Party.id.in_(my_parties))).all()) if my_parties else set()
    people.add(viewer.id)
    want = {str(u) for u in people}
    seen: dict = {}  # (member, sha256) -> received_at of the first party that counted it
    subs_by_stack = []
    for stack_id, m in _manifests():
        if not (m.get("party_id") or m.get("retired_party_id")):
            continue
        kept = {}
        for sid, r in (m.get("subs") or {}).items():
            if r.get("status") != "accepted" or str(r.get("member")) not in want:
                continue
            key = (str(r.get("member")), r.get("sha256") or f"{stack_id}/{sid}")
            if key in seen and seen[key][0] <= (r.get("received_at") or ""):
                continue
            seen[key] = (r.get("received_at") or "", stack_id, sid)
            kept[sid] = r
        subs_by_stack.append((stack_id, {**m, "subs": kept}))
    # a file counted in two stacks: keep only the first
    first = {(v[1], v[2]) for v in seen.values()}
    manifests = [{**m, "subs": {sid: r for sid, r in m["subs"].items() if (stack_id, sid) in first}} for stack_id, m in subs_by_stack]
    rows = standings(manifests)
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_([int(r["member"]) for r in rows if r["member"].isdigit()]))).all()} if rows else {}
    parties: dict = {}
    for _sid, m in subs_by_stack:
        pid = m.get("party_id") or m.get("retired_party_id")
        for r in m["subs"].values():
            parties.setdefault(str(r.get("member")), set()).add(pid)
    from .rigs_routes import active_rigs, public_rig
    rigs = active_rigs(db, [int(r["member"]) for r in rows if r["member"].isdigit()])
    for r in rows:
        u = users.get(int(r["member"])) if r["member"].isdigit() else None
        r["name"] = (u.display_name if u else None) or r["name"]
        r["hours"] = round(r["minutes"] / 60.0, 2)
        r["parties"] = len(parties.get(r["member"], ()))
        r["avatar"] = public_rig(rigs.get(int(r["member"]))) if r["member"].isdigit() else None
        r.pop("rig", None)
        r["is_you"] = r["member"] == str(viewer.id)
    first_party = db.scalar(select(Party.created_at).where(Party.id.in_(my_parties)).order_by(Party.created_at)) if my_parties else None
    return {"rows": rows, "since": first_party.isoformat() if isinstance(first_party, datetime) else None,
            "people": len(want), "total_hours": round(sum(r["minutes"] for r in rows) / 60.0, 2)}


def final_rerate_party(party_id: int) -> int:
    """Party end: re-rate and finalize every stack of the party (cheap, stored PSFs)."""
    from .engine.session import StackSession
    from .engine_routes import stacks_root
    n = 0
    for stack_id, _m in party_manifests(party_id):
        try:
            n += StackSession(stacks_root() / stack_id).final_rerate()
        except Exception:
            continue
    return n


def podium_line(db: Session, party: Party) -> str | None:
    rows = party_board(db, party)["rows"][:3]
    if not rows:
        return None
    medals = ["1st", "2nd", "3rd"]
    return "Final leaderboard: " + " · ".join(f"{medals[i]} {r['name']} {r['points']} pts" for i, r in enumerate(rows))


__all__ = ["alltime", "final_rerate_party", "half_up", "member_subs", "party_board", "party_manifests", "podium_line"]
