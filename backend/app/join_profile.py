"""What a host sees about someone waiting to join (Justin, Dec 7 2026): rating, Bortle and calibration.

Everything is computed from real data and nothing is guessed; an unknown value is None and the UI says "No data yet".

* Rating = sum over the requester's accepted, rated subs of stars x hours of integration time. This is the leaderboard
  rule (engine/quality.py: sub points = sub minutes x stars, SPEC rig_avatars 4), all parties, a file (sha256) counted
  once per user, in star-hours (points / 60). ``avg_stars`` = points / minutes.
* Bortle = the same public chip other members see (bortle.bortle_card(public=True)): class and source only. The
  profile's coordinates, the SQM reading and the site never leave the server.
* Calibration = flats / darks / bias the requester really uploaded (stack manifests, any party), the union over their rigs.
  A requester with no uploads at all is "unknown", not "none".
"""
from __future__ import annotations

from .engine.quality import standings

CAL_KEYS = (("flats", "flat"), ("darks", "dark"), ("bias", "bias"))
NO_DATA = "No data yet"


def _empty() -> dict:
    return {"rating": None, "calibration": None}


def requester_stats(user_ids: list[int]) -> dict[int, dict]:
    """user id -> {"rating": {...} | None, "calibration": {flats, darks, bias} | None}, one pass over the manifests."""
    want = {str(u) for u in user_ids}
    out = {int(u): _empty() for u in user_ids}
    if not want:
        return out
    from .engine_routes import stacks_root
    from .leaderboard import _manifests
    root = stacks_root()
    seen: dict[tuple[str, str], str] = {}
    kept_by_stack: list[dict] = []
    cal: dict[str, dict] = {}
    has_data: set[str] = set()
    for stack_id, m in _manifests():
        # Uploaded calibration frames are indexed in calib/<member>/<rig>/raw/frames.json as soon as they arrive;
        # manifest.calibration is only written when the masters are rebuilt (up to ~45 s later).
        for mid, kind in _raw_calibration_kinds(root, stack_id, want):
            e = cal.setdefault(mid, {k: False for k, _ in CAL_KEYS})
            e[kind] = True
            has_data.add(mid)
        for mid, rigs in (m.get("calibration") or {}).items():
            if str(mid) not in want:
                continue
            for _rig, info in (rigs or {}).items():
                e = cal.setdefault(str(mid), {k: False for k, _ in CAL_KEYS})
                for name, key in CAL_KEYS:
                    e[name] = bool(e[name] or (info or {}).get(key))
                has_data.add(str(mid))
        kept = {}
        for sid, r in (m.get("subs") or {}).items():
            mid = str(r.get("member"))
            if mid not in want or r.get("status") != "accepted":
                continue
            has_data.add(mid)
            key = (mid, r.get("sha256") or f"{stack_id}/{sid}")
            if key in seen and seen[key] <= (r.get("received_at") or ""):
                continue
            seen[key] = r.get("received_at") or ""
            kept[sid] = r
        if kept:
            kept_by_stack.append({**m, "subs": kept})
    # a file counted in two stacks counts once: keep the earliest
    first: dict[tuple[str, str], tuple[str, str, str]] = {}
    for m in kept_by_stack:
        for sid, r in m["subs"].items():
            key = (str(r.get("member")), r.get("sha256") or sid)
            at = r.get("received_at") or ""
            if key not in first or at < first[key][0]:
                first[key] = (at, id(m), sid)
    manifests = [{**m, "subs": {sid: r for sid, r in m["subs"].items()
                                if first.get((str(r.get("member")), r.get("sha256") or sid), (None, None, None))[1:] == (id(m), sid)}}
                 for m in kept_by_stack]
    for row in standings(manifests):
        uid = int(row["member"]) if str(row["member"]).isdigit() else None
        if uid is None or uid not in out or not row["minutes"]:
            continue
        hours = row["minutes"] / 60.0
        star_hours = row["points_exact"] / 60.0
        out[uid]["rating"] = {"star_hours": round(star_hours, 2), "hours": round(hours, 2),
                              "avg_stars": row["avg_stars"], "subs": row["subs"],
                              "label": f"{star_hours:.1f} ★·h"}
    for mid, c in cal.items():
        if mid in has_data and mid.isdigit() and int(mid) in out:
            out[int(mid)]["calibration"] = c
    for mid in has_data:  # lights but no calibration upload: known, and none
        if mid.isdigit() and int(mid) in out and out[int(mid)]["calibration"] is None:
            out[int(mid)]["calibration"] = {k: False for k, _ in CAL_KEYS}
    return out


def _raw_calibration_kinds(root, stack_id: str, want: set[str]):
    """(member, "flats"|"darks"|"bias") for each calibration frame in the member's upload index of one stack."""
    import json as _json
    names = {"flat": "flats", "dark": "darks", "bias": "bias"}
    d = root / stack_id
    for f in d.glob("calib/*/*/raw/frames.json"):
        mid = f.parent.parent.parent.name
        if mid not in want:
            continue
        try:
            entries = _json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        for fr in entries if isinstance(entries, list) else []:
            kind = names.get(str((fr or {}).get("kind") or "").lower())
            if kind:
                yield mid, kind


def join_request_extras(user, member, stats: dict, fit: dict | None = None) -> dict:
    """The three host-view values for one pending request. No coordinates."""
    from .bortle import bortle_card
    card = bortle_card(user, public=True, session_bortle=member.session_bortle)
    klass = card.get("bortle")
    rating = stats.get("rating")
    cal = stats.get("calibration")
    theirs = (fit or {}).get("theirs") if isinstance(fit, dict) else None
    camera = (theirs or {}).get("camera") if isinstance(theirs, dict) else None
    from .party_calibration import requester_darks_warning
    return {
        "bortle": klass,
        "bortle_source": card.get("source"),
        "bortle_label": f"Bortle {klass}" if klass else NO_DATA,
        "rating": rating,
        "rating_label": rating["label"] if rating else NO_DATA,
        "calibration": ({"known": True, **cal} if cal else {"known": False, "flats": None, "darks": None, "bias": None}),
        "has_rig": bool(fit and fit.get("has_rig")),
        "rig_fit": (fit or {}).get("disparity"),
        "calibration_label": NO_DATA if not cal else ", ".join(
            [n for n, _ in CAL_KEYS if cal.get(n)]) or "No calibration frames",
        "camera": camera,
        "darks_warning": requester_darks_warning(camera, cal),
    }


# ---------------------------------------------------------------- rig comparison (host's "..." menu on a request)
# Wide and narrow rigs may always mix: the comparison only shows how far apart they are. It never blocks a request.
CLOSE_MAX = 1.25      # both image scale and field within 25 % of each other
MODERATE_MAX = 2.0    # within 2x
NOT_SET = "Not set"


def _txt(v) -> str | None:
    v = (str(v).strip() if v is not None else "")
    return v or None


def rig_summary(rig) -> dict | None:
    """One rig's public gear + optics, from the owner's saved rig. Missing parts are None (the UI says "Not set")."""
    import json
    from . import rigs as R
    if rig is None:
        return None
    spec = json.loads(rig.spec)
    c = R.computed(spec)
    cam, tel = spec.get("camera") or {}, spec.get("telescope") or {}
    red = spec.get("reducer") or {}
    filt = spec.get("filter") or {}
    return {
        "name": _txt(spec.get("name")),
        "telescope": _txt(tel.get("model")), "aperture_mm": tel.get("aperture_mm"), "native_focal_mm": tel.get("focal_mm"),
        "focal_mm": c.get("effective_focal_mm"), "f_ratio": c.get("f_ratio"),
        "reducer": _txt(red.get("model")) if red.get("factor") not in (None, 1.0) else None,
        "reducer_factor": red.get("factor"),
        "camera": _txt(cam.get("model")), "color": cam.get("color"),
        "sensor_w_mm": cam.get("sensor_w_mm"), "sensor_h_mm": cam.get("sensor_h_mm"),
        "sensor_px": [cam.get("width_px"), cam.get("height_px")], "pixel_um": cam.get("pixel_um"), "binning": spec.get("binning"),
        "mount": _txt((spec.get("mount") or {}).get("model")),
        "filters": _txt(filt.get("model")),
        "image_scale": c.get("image_scale_arcsec_px"), "fov_deg": c.get("fov_deg"), "fov_arcmin": c.get("fov_arcmin"),
    }


def disparity(theirs: dict | None, hosts: dict | None) -> dict:
    """Gap between two rigs from image scale ("/px = 206.265 x pixel um x binning / focal mm) and field of view
    (sensor size with focal length). ratio >= 1 is how many times the larger value is the smaller one."""
    base = {"allowed": True, "label": NO_DATA, "level": None, "bar": None, "scale_ratio": None, "fov_ratio": None, "note": None}
    if not theirs or not hosts or not theirs.get("image_scale") or not hosts.get("image_scale"):
        why = "They have not set up a rig." if not theirs else "Your rig is not set up." if not hosts else "Image scale is unknown."
        return {**base, "note": f"{why} Mixing rigs is always allowed."}
    ts, hs = float(theirs["image_scale"]), float(hosts["image_scale"])
    tw, th = (theirs.get("fov_deg") or [None, None])[:2]
    hw, hh = (hosts.get("fov_deg") or [None, None])[:2]
    scale_ratio = max(ts, hs) / min(ts, hs)
    fov_ratio = None
    if tw and th and hw and hh:
        ta, ha = float(tw) * float(th), float(hw) * float(hh)
        fov_ratio = max(ta, ha) ** 0.5 / min(ta, ha) ** 0.5
    gap = max(scale_ratio, fov_ratio or 1.0)
    level, label = ("close", "Close match") if gap <= CLOSE_MAX else ("moderate", "Moderate") if gap <= MODERATE_MAX else ("far", "Very different scale")
    import math
    bar = round(min(1.0, math.log2(gap) / 3.0) * 100)  # 0 = identical, 100 = 8x or more apart
    wider = None
    if fov_ratio and fov_ratio > 1.05:
        wider = "wider" if (float(tw) * float(th)) > (float(hw) * float(hh)) else "narrower"
    note = {
        "close": "Similar scale and field: frames line up and stack with little loss.",
        "moderate": "Different scale: frames stack after resampling; the finer rig sets the detail, the wider rig the framing.",
        "far": "Very different scale: allowed, but the two will not frame the target alike. Expect a wide-field and a close-up, not one deeper stack.",
    }[level]
    if wider:
        note += f" Their field is {fov_ratio:.1f}x {wider} than yours."
    return {"allowed": True, "label": label, "level": level, "bar": bar, "scale_ratio": round(scale_ratio, 2),
            "fov_ratio": round(fov_ratio, 2) if fov_ratio else None, "their_field": wider, "note": note,
            "their_scale": round(ts, 2), "host_scale": round(hs, 2)}


def rig_compare(db, party, user_id: int) -> dict:
    from .rigs_routes import active_rigs
    rigs = active_rigs(db, [user_id, party.host_user_id])
    theirs, hosts = rig_summary(rigs.get(user_id)), rig_summary(rigs.get(party.host_user_id))
    return {"user_id": user_id, "theirs": theirs, "host": hosts, "disparity": disparity(theirs, hosts), "not_set": NOT_SET}
