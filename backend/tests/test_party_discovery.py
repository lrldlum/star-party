"""Discovery filters use persisted sites and rigs without returning either."""

import json

from sqlalchemy import select

from app.models import Party, Rig, User
from app.rigs import validate
from test_party_multi import env  # noqa: F401


def _create(client, headers, name, **extra):
    result = client.post("/api/parties", headers=headers, json={"name": name, "target": {"name": "M42"}, **extra})
    assert result.status_code == 200, result.text
    return result.json()["id"]


def _add_rig(db, user, name, focal, *, default=True):
    spec = validate({
        "name": name,
        "camera": {"pixel_um": 4, "width_px": 3000, "height_px": 2000},
        "telescope": {"focal_mm": focal, "aperture_mm": 90},
    })
    rig = Rig(user_id=user.id, name=name, spec=json.dumps(spec), is_default=default)
    db.add(rig)
    db.flush()
    return rig.id


def test_region_uses_saved_sites_bounds_and_listing_policy(env):
    client, _old, auth, Session, _ = env
    with Session() as db:
        users = {user.display_name: user for user in db.scalars(select(User))}
        synthetic_latitude = float(len("test site"))
        for index, name in enumerate(("Justin", "Amy", "Eve")):
            users[name].latitude = synthetic_latitude
            users[name].longitude = float(index * index)
        db.commit()

    near = _create(client, auth["Justin"], "Near")
    limited = _create(client, auth["Justin"], "Limited", discovery_radius_miles=25)
    far = _create(client, auth["Eve"], "Far")
    hidden = _create(client, auth["Justin"], "Hidden", visibility="unlisted")
    private = _create(client, auth["Justin"], "Private", visibility="invite")
    with Session() as db:
        assert db.get(Party, limited).discovery_radius_miles == 25

    def discover(headers, **params):
        response = client.get("/api/parties/discover", headers=headers, params=params)
        assert response.status_code == 200, response.text
        assert not {"latitude", "longitude", "location", "site"} & {
            key for party in response.json()["parties"] for key in party
        }
        return {party["id"]: party for party in response.json()["parties"]}

    region = discover(auth["Amy"], view="region", within=100)
    # Distance uses the host's saved location on the server when the party has no explicit site.
    assert near in region
    assert region[near]["distance_band_miles"] == 100
    nearby = discover(auth["Amy"], view="region", within=250)
    assert near in nearby and far in nearby
    assert limited in discover(auth["Justin"], view="region", within=25)
    assert limited not in discover({}, view="discover")
    assert hidden not in discover(auth["Justin"])
    assert private not in discover(auth["Amy"])
    own_private = discover(auth["Justin"], visibility="invite")
    assert set(own_private) == {private}
    assert own_private[private]["distance_band_miles"] is None
    assert private not in discover(auth["Justin"], view="region")
    assert client.get("/api/parties/discover?within=99").status_code == 422

    detail = client.get(f"/api/parties/{near}/join-info", headers=auth["Amy"]).json()["party"]
    assert not {"latitude", "longitude", "location", "site", "viewer_location"} & detail.keys()
    # Discovery IDs must not give a nonmember the exact site through the older detail or list endpoints.
    public_detail = client.get(f"/api/parties/{near}", headers=auth["Amy"]).json()["party"]
    assert public_detail["site"] is None and public_detail["location"] is None
    legacy_list = client.get("/api/parties?status=open", headers=auth["Amy"]).json()["parties"]
    public_row = next(party for party in legacy_list if party["id"] == near)
    assert public_row["site"] is None and public_row["location"] is None
    host_detail = client.get(f"/api/parties/{near}", headers=auth["Justin"]).json()["party"]
    assert host_detail["site"] is None and host_detail["location"] is None
    assert host_detail.get("viewer_location") is None
    joined = client.post(f"/api/parties/{near}/join", headers=auth["Amy"])
    assert joined.status_code == 200, joined.text
    member_detail = client.get(f"/api/parties/{near}", headers=auth["Amy"]).json()["party"]
    blob = str(member_detail)
    assert str(synthetic_latitude) not in blob
    assert member_detail.get("viewer_location") is None
    assert member_detail.get("site") is None and member_detail.get("location") is None


def test_matches_use_owned_reference_rig_and_viewer_active_rig(env):
    client, _old, auth, Session, _ = env
    with Session() as db:
        users = {user.display_name: user for user in db.scalars(select(User))}
        _add_rig(db, users["Justin"], "Narrow", 1800)
        reference = _add_rig(db, users["Justin"], "Wide", 350, default=False)
        viewer_rig = _add_rig(db, users["Amy"], "My active rig", 350)
        db.commit()

    same = _create(client, auth["Justin"], "Similar framing", reference_rig_id=reference)
    different = _create(client, auth["Justin"], "Narrow framing")
    unknown = _create(client, auth["Eve"], "Without equipment")
    forbidden = client.post("/api/parties", headers=auth["Justin"],
                            json={"target": {"name": "M42"}, "reference_rig_id": viewer_rig})
    assert forbidden.status_code == 400
    missing_location = client.post("/api/parties", headers=auth["Justin"],
                                   json={"target": {"name": "M42"}, "discovery_radius_miles": 100})
    assert missing_location.status_code == 400
    # Removing the source rig cannot change the stored optical reference.
    with Session() as db:
        db.delete(db.get(Rig, reference))
        db.commit()

    result = client.get("/api/parties/discover", headers=auth["Amy"]).json()
    rows = {party["id"]: party for party in result["parties"]}
    assert result["has_rig"]
    assert rows[same]["compatible"] is True
    assert rows[different]["compatible"] is False
    assert rows[unknown]["compatible"] is None
    assert not {"reference_rig_id", "reference_fov_width", "reference_fov_height"} & rows[same].keys()
    for params in ({"view": "matches"}, {"matching": "true"}):
        matched = client.get("/api/parties/discover", params=params, headers=auth["Amy"]).json()
        assert [party["id"] for party in matched["parties"]] == [same]
    missing_rig = client.get("/api/parties/discover?view=matches", headers=auth["Eve"]).json()
    assert not missing_rig["has_rig"] and missing_rig["parties"] == []
