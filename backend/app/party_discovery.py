"""Privacy-limited discovery. Sites and saved rig specifications stay on the server."""

import json
import math
from typing import Literal, get_args

from sqlalchemy import select

from .models import MosaicAssignment, Party, PartyMember, PartyMosaic, Rig
from .engine.mosaic import panel_overlap
from .party_access import is_active_member, listed, terms_payload
from .party_logic import member_count, party_name, party_target_label
from .party_score import fov_overlap
from .rigs import computed
from .rigs_routes import active_rigs

DistanceMiles = Literal[25, 50, 100, 250, 500]
DISTANCE_BANDS = get_args(DistanceMiles)
MIN_FRAMING_OVERLAP = 0.5


def rig_fov(rig: Rig | None) -> tuple[float, float] | None:
    if rig is None:
        return None
    try:
        width, height = computed(json.loads(rig.spec))["fov_deg"]
        if all(value > 0 and math.isfinite(value) for value in (width, height)):
            return width, height
    except (ValueError, TypeError, ArithmeticError, KeyError):
        pass
    return None


def distance_band(viewer, party: Party) -> int | None:
    # Nonpublic parties are never a source for location inference, even for members.
    if (party.visibility or "public") != "public" or viewer is None:
        return None
    if None in (viewer.latitude, viewer.longitude, party.latitude, party.longitude):
        return None
    # Fixed cells keep repeated distance queries from exposing the precise site.
    def cell(value: float) -> float:
        return round(value * 2) / 2

    start, end = map(math.radians, (cell(viewer.latitude), cell(party.latitude)))
    lon_delta = math.radians(cell(viewer.longitude) - cell(party.longitude))
    haversine = math.sin((end - start) / 2) ** 2 + math.cos(start) * math.cos(end) * math.sin(lon_delta / 2) ** 2
    miles = 3958.76 * 2 * math.asin(math.sqrt(min(1, max(0, haversine))))
    return next((limit for limit in DISTANCE_BANDS if miles <= limit), 501)


def join_summary(db, party: Party, viewer, membership: PartyMember | None) -> dict:
    host = viewer is not None and party.host_user_id == viewer.id
    status = membership.join_status if membership else None
    if host or is_active_member(membership):
        status = "active"
    elif membership and membership.left_at is not None and status != "denied":
        status = None
    terms = terms_payload(party)
    target = party_target_label(db, party)
    return {
        "id": party.id,
        "name": party_name(db, party),
        "night_label": party.night_label,
        "status": "live" if party.status == "open" else party.status,
        "target": {"name": target} if target else None,
        "member_count": member_count(db, party),
        "visibility": terms["visibility"],
        "join_approval": terms["join_approval"],
        "terms": terms,
        "is_host": host,
        "is_member": status == "active",
        "my_join_status": status,
        "my_role": "host" if host else membership.role if status == "active" and membership else None,
        "viewer_signed_in": viewer is not None,
        "discovery_radius_miles": party.discovery_radius_miles,
    }


def discover_parties(db, viewer, view: str, within: int | None, visibility: str | None, matching: bool) -> dict:
    memberships = {}
    if viewer is not None:
        memberships = {row.party_id: row for row in db.scalars(
            select(PartyMember).where(PartyMember.user_id == viewer.id)
        )}
    active = {pid for pid, row in memberships.items() if is_active_member(row)}
    parties = [
        party for party in db.scalars(
            select(Party).where(Party.status.in_(("open", "live", "voting"))).order_by(Party.id.desc())
        )
        if listed(party, viewer, active) and (visibility is None or (party.visibility or "public") == visibility)
    ]
    user_ids = [
        party.host_user_id for party in parties
        if not party.reference_fov_snapshotted
        and (party.reference_fov_width is None or party.reference_fov_height is None)
    ]
    if viewer is not None:
        user_ids.append(viewer.id)
    fovs = {uid: rig_fov(rig) for uid, rig in active_rigs(db, user_ids).items()}
    viewer_fov = fovs.get(viewer.id) if viewer is not None else None
    has_location = viewer is not None and viewer.latitude is not None and viewer.longitude is not None
    limit = within or (250 if view == "region" else None)
    ids = [party.id for party in parties]
    mosaic_fovs = {grid.party_id: (grid.width, grid.height) for grid in db.scalars(
        select(PartyMosaic).where(PartyMosaic.party_id.in_(ids)))}
    assigned = set(db.scalars(select(MosaicAssignment.party_id).where(
        MosaicAssignment.user_id == viewer.id, MosaicAssignment.party_id.in_(mosaic_fovs)
    ))) if viewer is not None and mosaic_fovs else set()
    result = []
    for party in parties:
        band = distance_band(viewer, party)
        if limit and (band is None or band > limit):
            continue
        radius = party.discovery_radius_miles
        if radius and (party.visibility or "public") == "public":
            member_or_host = viewer is not None and (party.id in active or party.host_user_id == viewer.id)
            if not member_or_host and (band is None or band > radius):
                continue
        reference = None
        if party.reference_fov_width is not None and party.reference_fov_height is not None:
            reference = (party.reference_fov_width, party.reference_fov_height)
        elif not party.reference_fov_snapshotted:
            reference = fovs.get(party.host_user_id)
        compatible = None
        if party.id in mosaic_fovs:
            if viewer_fov and party.id in assigned and (party.id in active or party.host_user_id == viewer.id):
                compatible = panel_overlap(viewer_fov, mosaic_fovs[party.id]) >= MIN_FRAMING_OVERLAP
        elif viewer_fov and reference:
            compatible = fov_overlap([viewer_fov, reference])["overlap"] >= MIN_FRAMING_OVERLAP
        if (matching or view == "matches") and compatible is not True:
            continue
        result.append({
            **join_summary(db, party, viewer, memberships.get(party.id)),
            "distance_band_miles": band,
            "compatible": compatible,
        })
    return {"parties": result, "has_location": has_location, "has_rig": viewer_fov is not None,
            "signed_in": viewer is not None}
