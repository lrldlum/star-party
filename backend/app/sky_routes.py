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
from fastapi.responses import JSONResponse, Response

from .db import session
from .models import Party, Target, User
from .party_logic import party_member
from .security import resolve_user
from .sky.forecast import build_forecast
from .sky import survey as sky_survey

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


@router.get("/api/sky/bortle")
def sky_bortle(
    request: Request,
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
):
    db = session()
    try:
        _viewer(db, request)
    finally:
        db.close()
    from .bortle import party_site_bortle

    return {"bortle": party_site_bortle(lat, lon), "latitude": round(float(lat), 3), "longitude": round(float(lon), 3)}


def party_coordinates(db, party: Party) -> tuple[float, float, str]:
    from .party_logic import party_site_coords

    site = party_site_coords(db, party)
    if site is not None:
        return site[0], site[1], "party"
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
        # Home coordinates stay on /api/me. A host-home fallback still computes the forecast,
        # but the payload does not echo the host's raw latitude or longitude.
        if source == "host":
            out["location"]["latitude"] = None
            out["location"]["longitude"] = None
            if viewer.id != party.host_user_id:
                out["location"]["rounded_latitude"] = None
                out["location"]["rounded_longitude"] = None
            out["site"] = {
                "name": party.site_name,
                "latitude": None,
                "longitude": None,
                "elevation_m": party.elevation_m,
                "bortle": party_site_bortle(lat, lon),
            }
        else:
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


def _when(text: str | None):
    from datetime import datetime, timezone

    if not text:
        return datetime.now(timezone.utc)
    from app.utc_time import parse_utc

    try:
        when = parse_utc(text)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Time must be an ISO timestamp.") from exc
    if when is None:
        raise HTTPException(status_code=422, detail="Time must be an ISO timestamp.")
    when = when.astimezone(timezone.utc)
    if when.year < 1990 or when.year > 2100:
        raise HTTPException(status_code=422, detail="Time is outside the planetarium range.")
    return when


def _saved_site(user) -> tuple[float | None, float | None]:
    return getattr(user, "latitude", None), getattr(user, "longitude", None)


@router.get("/api/sky/chart")
def sky_chart(request: Request, at: str | None = None):
    """Bodies and twilight at the caller's coarse saved location. Query coordinates are ignored."""
    from .planetarium import chart

    db = session()
    try:
        viewer = _viewer(db, request)
        return chart(*_saved_site(viewer), _when(at))
    finally:
        db.close()


@router.get("/api/sky/search")
def sky_search(request: Request, q: str = "", limit: int = Query(20, ge=1, le=50)):
    from .planetarium import search

    db = session()
    try:
        _viewer(db, request)
        return {"query": q, "results": search(q, limit=limit)}
    finally:
        db.close()


@router.get("/api/sky/object")
def sky_object(request: Request, q: str = "", at: str | None = None):
    from .planetarium import object_card

    db = session()
    try:
        viewer = _viewer(db, request)
        card = object_card(q, *_saved_site(viewer), _when(at))
        if card is None:
            raise HTTPException(status_code=404, detail="No catalog object matches that name.")
        return {"object": card}
    finally:
        db.close()


@router.get("/api/sky/figures")
def sky_figures(request: Request):
    from .planetarium import figures

    db = session()
    try:
        _viewer(db, request)
        return figures()
    finally:
        db.close()


@router.get("/api/sky/stars")
def sky_stars(request: Request, max_mag: float = Query(6.5, ge=0, le=8)):
    from .planetarium import stars

    db = session()
    try:
        _viewer(db, request)
        rows = stars(max_mag=max_mag)
        return {"stars": rows, "count": len(rows)}
    finally:
        db.close()


@router.get("/api/sky/deep")
def sky_deep(request: Request, min_arcmin: float = Query(10, ge=0, le=600), limit: int = Query(400, ge=1, le=2000)):
    from .planetarium import deep_sky

    db = session()
    try:
        _viewer(db, request)
        rows = deep_sky(min_arcmin=min_arcmin, limit=limit)
        return {"objects": rows, "count": len(rows)}
    finally:
        db.close()


@router.get("/api/sky/survey")
def sky_survey_cutout(
    request: Request,
    ra: float = Query(..., ge=0, lt=360),
    dec: float = Query(..., ge=-90, le=90),
    fov: float = Query(..., ge=0.02, le=20),
    width: int = Query(640, ge=32, le=1024),
    height: int = Query(480, ge=32, le=1024),
):
    """TAN JPEG of the DSS2 HiPS centered on (ra, dec). 503 when the survey is offline."""
    db = session()
    try:
        _viewer(db, request)
    finally:
        db.close()
    try:
        data = sky_survey.fetch_cutout(ra, dec, fov, width, height)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not data:
        return JSONResponse(
            status_code=503,
            content={"available": False, "fallback": "starfield", "credit": sky_survey.CREDIT},
        )
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=3600", "X-Sky-Survey": sky_survey.HIPS},
    )
