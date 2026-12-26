"""Leaderboard: points = minutes x stars (SPEC rig_avatars §4, plan step 8, CDS clarifications Q3-Q5 of Nov 24 2026).

* Every accepted sub gets 1-5 stars for sharpness; sub points = sub minutes x stars; a member's score is the sum.
* fwhm_as = fwhm_px x scale. Sampling floor ref_floor = 2.0 px x scale (a 4"/px lens can't record 2" stars).
* Relative (default): ref = max(median_night, ref_floor), r = fwhm_as / ref: ★5 <= 0.80, ★4 <= 0.95, ★3 <= 1.10,
  ★2 <= 1.30, ★1 above. median_night = median fwhm_as of this party's rated subs of the last 12 h.
* Absolute fallback with < 20 rated subs or < 2 rigs: thresholds 1.8/2.4/3.2/4.5" scaled by k = max(1, ref_floor/1.8")
  (CDS Q4: scale the thresholds, don't clamp each tier).
* Eccentricity cap (CDS Q5): ecc >= 0.50 -> at most ★3, ecc >= 0.60 -> at most ★2.
* Frozen when the sub is accepted (median at that moment), re-rated once at party end ("final").
* No pixel scale (no plate solve, rig scale or header optics): stars None, 0 points ("unrated"). Never guessed.
* 0 points (still shown): EXPTIME <= 0 or > 1800 s; a near-duplicate of the same member/rig (DATE-OBS closer than
  the exposure to an earlier accepted sub). Rejected, failed and withdrawn subs are not rated.
* Host exclusion from the group master does not change points (CDS step default).
* Rounding: minutes and points unrounded; the total is round-half-up; avg ★ = points / minutes (1 dp).
  Tie-break: more ★5 minutes, then the earlier last sub.
"""
from __future__ import annotations

import math
import statistics
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

REL_TIERS = ((0.80, 5), (0.95, 4), (1.10, 3), (1.30, 2))
ABS_TIERS_AS = ((1.8, 5), (2.4, 4), (3.2, 3), (4.5, 2))
FLOOR_PX = 2.0
MIN_SUBS_RELATIVE = 20
MIN_RIGS_RELATIVE = 2
MEDIAN_WINDOW_H = 12
ECC_CAP_3 = 0.50
ECC_CAP_2 = 0.60
MAX_EXPTIME_S = 1800.0
EPS = 1e-9


def _tier(value: float, tiers) -> int:
    for limit, stars in tiers:
        if value <= limit + EPS:
            return stars
    return 1


def star_rating(fwhm_px, ecc, scale, median_night, n_subs: int, n_rigs: int) -> int | None:
    """The SPEC 4.5 signature: 1-5, or None without a FWHM or a pixel scale."""
    return rate(fwhm_px, ecc, scale, median_night, n_subs, n_rigs)["stars"]


def rate(fwhm_px, ecc, scale, median_night, n_subs: int, n_rigs: int) -> dict:
    """Stars plus how they were decided (for the explainer, the member detail and audits)."""
    if not fwhm_px or fwhm_px <= 0:
        return {"stars": None, "mode": None, "why": "no stars measured"}
    if not scale or scale <= 0:
        return {"stars": None, "mode": None, "why": "no pixel scale: add your rig's telescope and camera"}
    fwhm_as = float(fwhm_px) * float(scale)
    floor = FLOOR_PX * float(scale)
    out = {"fwhm_as": round(fwhm_as, 3), "floor_as": round(floor, 3)}
    if n_subs >= MIN_SUBS_RELATIVE and n_rigs >= MIN_RIGS_RELATIVE and median_night:
        ref = max(float(median_night), floor)
        r = fwhm_as / ref
        stars = _tier(r, REL_TIERS)
        out.update(mode="relative", ref_as=round(ref, 3), median_as=round(float(median_night), 3), r=round(r, 4))
    else:
        k = max(1.0, floor / ABS_TIERS_AS[0][0])
        stars = _tier(fwhm_as, tuple((t * k, s) for t, s in ABS_TIERS_AS))
        out.update(mode="absolute", k=round(k, 4))
    capped = None
    if ecc is not None:
        if ecc >= ECC_CAP_2 - EPS and stars > 2:
            stars, capped = 2, "trailed stars (ecc >= 0.60)"
        elif ecc >= ECC_CAP_3 - EPS and stars > 3:
            stars, capped = 3, "slightly stretched stars (ecc >= 0.50)"
    out.update(stars=stars, capped_by=capped)
    return out


def _parse(ts):
    from app.utc_time import parse_utc

    return parse_utc(ts)


def sub_scale(rec: dict) -> tuple[float | None, str]:
    """Pixel scale ("/px, native pixels) and where it came from: plate solve in the header > the member's rig >
    header optics (XPIXSZ / FOCALLEN) > none."""
    h = rec.get("header") or {}
    if h.get("pixscale"):
        return float(h["pixscale"]), "plate solve"
    rp = rec.get("rig_profile") or {}
    if rp.get("image_scale_arcsec_px"):
        return float(rp["image_scale_arcsec_px"]), "rig"
    if h.get("xpixsz") and h.get("focallen"):
        return 206.265 * float(h["xpixsz"]) / float(h["focallen"]), "header optics"
    return None, "none"


def sub_fwhm(rec: dict) -> tuple[float | None, float | None]:
    """(fwhm_px native, eccentricity): the PSF measurement (plan F5) when present, else the detector's estimate."""
    psf = rec.get("psf") or {}
    if psf.get("fwhm_px"):
        return float(psf["fwhm_px"]), psf.get("ecc")
    q = rec.get("quality") or {}
    return (float(q["fwhm"]) if q.get("fwhm") else None), q.get("eccentricity")


def minutes_of(rec: dict) -> float:
    return float((rec.get("header") or {}).get("exptime") or 0.0) / 60.0


def _rig_key(rec: dict) -> str:
    rp = rec.get("rig_profile") or {}
    return f"{rec.get('member')}|{rp.get('rig_id') or rec.get('rig')}"


def _rated_pool(subs: dict, at: datetime | None, exclude: str | None = None) -> list[dict]:
    """Accepted subs with a FWHM in arcsec, received within MEDIAN_WINDOW_H before ``at`` (all of them if None)."""
    pool = []
    for sid, r in subs.items():
        if sid == exclude or r.get("status") != "accepted":
            continue
        fw, _ = sub_fwhm(r)
        sc, _src = sub_scale(r)
        if not fw or not sc:
            continue
        t = _parse(r.get("received_at"))
        if at is not None and t is not None and (t > at or at - t > timedelta(hours=MEDIAN_WINDOW_H)):
            continue
        pool.append({"id": sid, "fwhm_as": fw * sc, "rig": _rig_key(r)})
    return pool


def _duplicate_of(rec: dict, subs: dict) -> str | None:
    h = rec.get("header") or {}
    t, e = _parse(h.get("date_obs")), float(h.get("exptime") or 0)
    if t is None or e <= 0:
        return None
    best = None
    for sid, r in subs.items():
        if sid == rec["id"] or r.get("status") != "accepted" or _rig_key(r) != _rig_key(rec):
            continue
        rh = r.get("header") or {}
        rt = _parse(rh.get("date_obs"))
        if rt is None or abs((rt - t).total_seconds()) >= e:
            continue
        if (r.get("received_at") or "") <= (rec.get("received_at") or "") and (best is None or r["received_at"] < best[0]):
            best = (r.get("received_at") or "", sid)
    return best[1] if best else None


def rate_sub(rec: dict, subs: dict, at: datetime | None = None, final: bool = False) -> dict:
    """Rate one accepted sub against the other subs of its stack(s). Sets rec["stars"], rec["points"], rec["rating"].
    ``at``: the moment of rating (frozen ratings use the sub's own arrival); final=True uses every accepted sub."""
    fw, ecc = sub_fwhm(rec)
    scale, src = sub_scale(rec)
    when = None if final else (at or _parse(rec.get("received_at")) or datetime.now(timezone.utc))
    pool = _rated_pool(subs, when, exclude=rec["id"])
    if fw and scale:
        pool.append({"id": rec["id"], "fwhm_as": fw * scale, "rig": _rig_key(rec)})
    median = statistics.median(p["fwhm_as"] for p in pool) if pool else None
    n_rigs = len({p["rig"] for p in pool})
    info = rate(fw, ecc, scale, median, len(pool), n_rigs)
    minutes = minutes_of(rec)
    flags = []
    exptime = minutes * 60
    if exptime <= 0 or exptime > MAX_EXPTIME_S:
        flags.append("exptime_out_of_range")
    dup = _duplicate_of(rec, subs)
    if dup:
        flags.append("duplicate")
    stars = info["stars"]
    points = 0.0 if (stars is None or flags) else minutes * stars
    rec["stars"] = stars
    rec["points"] = points
    rec["rating"] = {**info, "scale": round(scale, 4) if scale else None, "scale_src": src, "n_subs": len(pool),
                     "n_rigs": n_rigs, "final": final, "flags": flags, **({"duplicate_of": dup} if dup else {}),
                     "fwhm_px": round(fw, 3) if fw else None, "ecc": round(ecc, 3) if ecc is not None else None}
    return rec


def rerate_all(subs: dict, final: bool = True) -> int:
    """Party end: re-rate every accepted sub against the whole night (cheap: stored PSFs, no pixels)."""
    n = 0
    for sid, r in subs.items():
        if r.get("status") == "accepted":
            rate_sub(r, subs, final=final)
            n += 1
        else:
            for k in ("stars", "points", "rating"):
                r.pop(k, None)
    return n


def half_up(x: float) -> int:
    return int(Decimal(str(round(x, 9))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def standings(stacks: list[dict]) -> list[dict]:
    """One ranking over the given stack manifests (a party's current and retired stacks)."""
    by: dict = {}
    for m in stacks:
        for sid, r in (m.get("subs") or {}).items():
            if r.get("status") != "accepted":
                continue
            mid = str(r.get("member"))
            row = by.setdefault(mid, {"member": mid, "name": (m.get("members") or {}).get(mid, {}).get("name") or mid,
                                      "points_raw": 0.0, "minutes": 0.0, "tiers": {str(k): 0.0 for k in range(5, 0, -1)},
                                      "subs": 0, "unrated": 0, "best": None, "last": None, "rig": None, "final": True})
            row["subs"] += 1
            stars = r.get("stars")
            mins = minutes_of(r)
            t = r.get("received_at")
            if row["last"] is None or (t and t > row["last"]):
                row["last"] = t
                row["rig"] = r.get("rig_profile")
            if not (r.get("rating") or {}).get("final"):
                row["final"] = False
            if stars is None or r.get("points") is None:
                row["unrated"] += 1
                continue
            row["minutes"] += mins
            row["points_raw"] += float(r.get("points") or 0.0)
            row["tiers"][str(stars)] += mins
            fw = (r.get("rating") or {}).get("fwhm_as") or 1e9
            key = (stars, -fw, t or "")
            if row["best"] is None or key > row["best"][0]:
                row["best"] = (key, sid)
    rows = []
    for row in by.values():
        pts = row.pop("points_raw")
        best = row.pop("best")
        rows.append({**row, "points": half_up(pts), "points_exact": round(pts, 4), "minutes": round(row["minutes"], 4),
                     "avg_stars": round(pts / row["minutes"], 1) if row["minutes"] else None,
                     "tiers": {k: round(v, 4) for k, v in row["tiers"].items()},
                     "best_sub": best[1] if best else None, "last_sub_at": row.pop("last")})
    rows.sort(key=lambda r: (-r["points_exact"], -r["tiers"]["5"], r["last_sub_at"] or "9"))
    for i, r in enumerate(rows):
        r["rank"] = i + 1
    return rows


def sub_row(sid: str, r: dict) -> dict:
    """One sub for the member detail (23) and the member master's sub list (17)."""
    rt = r.get("rating") or {}
    psf = r.get("psf") or {}
    mins = minutes_of(r)
    return {"id": sid, "time": (r.get("header") or {}).get("date_obs") or r.get("received_at"),
            "received_at": r.get("received_at"), "minutes": round(mins, 4), "stars": r.get("stars"),
            "points": round(float(r.get("points") or 0.0), 4), "fwhm_px": rt.get("fwhm_px"), "fwhm_as": rt.get("fwhm_as"),
            "hfr_px": psf.get("hfr_px"), "round_pct": psf.get("round_pct"), "ecc": rt.get("ecc"),
            "scale": rt.get("scale"), "floor_as": rt.get("floor_as"), "mode": rt.get("mode"), "r": rt.get("r"),
            "capped_by": rt.get("capped_by"), "flags": rt.get("flags") or [], "final": bool(rt.get("final")),
            "why": rt.get("why"),
            # the Details list under a sub (SubDetails, screens 17 / 23)
            "exptime_s": (r.get("header") or {}).get("exptime"), "filter": (r.get("header") or {}).get("filter_name"),
            "gain": (r.get("header") or {}).get("gain"), "temp_c": (r.get("header") or {}).get("ccd_temp"),
            "star_count": (r.get("quality") or {}).get("star_count"),
            "calibrated": r.get("calibrated") or [], "offset": r.get("offset"),
            "stack_weight": r.get("stack_weight"), "stack_weight_pct": r.get("stack_weight_pct"),
            "weight_breakdown": r.get("weight_breakdown")}
