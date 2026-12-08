"""Sky checker.

GET /api/sky/forecast?lat&lon[&ra&dec][&nights]
    Hourly go/no-go for any site. Signed-in users. nights is 1–4 (default 3).
    ra and dec are degrees; when both are set, each hour includes the target altitude.

GET /api/parties/{id}/sky/forecast
    Same forecast at the party's location (the party's own lat/lon, else the host's).
    Party members only. ra and dec default to the party's target.

GET /api/parties/{id}/sky is already the frame-overlay view (every member's FOV).
This forecast lives under /sky/forecast so that screen keeps working, including
for a party that does not have a stack yet.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from .db import session
from .models import Party, Target, User
from .party_logic import party_member
from .security import resolve_user
from .sky.forecast import build_forecast

router = APIRouter(tags=["sky"])


def _viewer(db, request: Request) -> User:
    return resolve_user(db, request, required=True)


def _run(lat: float, lon: float, ra: float | None, dec: float | None, nights: int) -> dict:
    try:
        return build_forecast(lat, lon, ra=ra, dec=dec, nights=nights)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/api/sky/forecast")
def sky_forecast(
    request: Request,
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
    ra: float | None = None,
    dec: float | None = None,
    nights: int = Query(3, ge=1, le=4),
):
    db = session()
    try:
        _viewer(db, request)
    finally:
        db.close()
    return _run(lat, lon, ra, dec, nights)


def party_coordinates(db, party: Party) -> tuple[float, float, str]:
    if party.latitude is not None and party.longitude is not None:
        return float(party.latitude), float(party.longitude), "party"
    host = db.get(User, party.host_user_id)
    if host is not None and host.latitude is not None and host.longitude is not None:
        return float(host.latitude), float(host.longitude), "host"
    raise HTTPException(
        status_code=422,
        detail="This party has no location yet. The host can set one on their profile.",
    )


@router.get("/api/parties/{party_id}/sky/forecast")
def party_sky_forecast(
    party_id: int,
    request: Request,
    ra: float | None = None,
    dec: float | None = None,
    nights: int = Query(3, ge=1, le=4),
):
    db = session()
    try:
        viewer = _viewer(db, request)
        party = db.get(Party, party_id)
        if party is None:
            raise HTTPException(status_code=404, detail="No such star party.")
        if party_member(db, party, viewer) is None:
            raise HTTPException(status_code=403, detail="Join the party to see its sky forecast.")
        lat, lon, source = party_coordinates(db, party)
        target = db.get(Target, party.target_id) if party.target_id else None
        if ra is None and dec is None and target is not None:
            ra, dec = target.center_ra, target.center_dec
        out = _run(lat, lon, ra, dec, nights)
        out["party_id"] = party.id
        out["location"]["source"] = source
        from .bortle import party_site_bortle
        out["site"] = {
            "name": party.site_name,
            "latitude": lat,
            "longitude": lon,
            "elevation_m": party.elevation_m,
            "bortle": party_site_bortle(lat, lon),
        }
        if target is not None and out.get("target"):
            out["target"]["name"] = target.name
        return out
    finally:
        db.close()


def _saved_location(user: User) -> tuple[float, float]:
    if user.latitude is None or user.longitude is None:
        raise HTTPException(status_code=422, detail="Set your location on your profile first.")
    return float(user.latitude), float(user.longitude)


@router.get("/api/me/sky/forecast")
def my_sky_forecast(request: Request, nights: int = Query(3, ge=1, le=4)):
    """Forecast at the signed-in user's saved location (Open-Meteo clouds, 7Timer seeing/transparency, local moon)."""
    db = session()
    try:
        user = _viewer(db, request)
        lat, lon = _saved_location(user)
    finally:
        db.close()
    out = _run(lat, lon, None, None, nights)
    # The saved location never leaves the server: no coordinates in this response, only the zone and offset.
    loc = out.get("location") or {}
    for key in ("latitude", "longitude", "rounded_latitude", "rounded_longitude"):
        loc.pop(key, None)
    out["location"] = loc
    out["location"]["source"] = "profile"
    try:
        from .light_pollution import lookup

        lp = lookup(lat, lon)
        out["site"] = {"bortle": lp["bortle"], "sqm": lp["sqm"], "light_pollution": lp}
    except Exception:
        out["site"] = {"bortle": None}
    return out


@router.get("/api/me/light-pollution")
def my_light_pollution(request: Request):
    """Artificial sky brightness at the saved location: atlas zone, SQM, Bortle class, source and fetch time."""
    from .light_pollution import LightPollutionError, lookup

    db = session()
    try:
        user = _viewer(db, request)
        lat, lon = _saved_location(user)
    finally:
        db.close()
    try:
        return lookup(lat, lon)
    except LightPollutionError as exc:
        # The atlas cannot be reached right now: an empty answer, not an error. The screen says so.
        return {"available": False, "bortle": None, "sqm": None, "zone": None, "lpi": None, "source": None, "source_url": None,
                "fetched_at": None, "note": str(exc)}
