"""Party payloads must not carry members' raw home coordinates."""
from __future__ import annotations

from app.models import User
from test_party_multi import env  # noqa: F401

HOME_LAT, HOME_LON = 41.1234, -71.5678  # invented fixture values, not a real site


def test_party_payload_hides_home_coordinates_from_members(env):  # noqa: F811
    client, _old, auth, Session, _ = env
    with Session() as db:
        host = db.query(User).filter(User.display_name == "Justin").one()
        guest = db.query(User).filter(User.display_name == "Amy").one()
        host.latitude, host.longitude = HOME_LAT, HOME_LON
        guest.latitude, guest.longitude = HOME_LAT + 1, HOME_LON + 1
        db.commit()

    made = client.post("/api/parties", json={
        "target": {"name": "M42", "ra": 83.82, "dec": -5.39},
        "name": "Home privacy",
    }, headers=auth["Justin"])
    assert made.status_code == 200, made.text
    pid = made.json()["id"]
    assert client.post(f"/api/parties/{pid}/join", headers=auth["Amy"]).status_code == 200

    for who in (auth["Justin"], auth["Amy"]):
        body = client.get(f"/api/parties/{pid}", headers=who).json()["party"]
        blob = str(body)
        assert str(HOME_LAT) not in blob and str(HOME_LON) not in blob
        assert body.get("viewer_location") is None
        assert body.get("site") is None
        assert body.get("location") is None

    site = client.patch(f"/api/parties/{pid}/site", json={
        "name": "Club field", "latitude": 12.5, "longitude": -43.25,
    }, headers=auth["Justin"])
    assert site.status_code == 200, site.text
    shown = client.get(f"/api/parties/{pid}", headers=auth["Amy"]).json()["party"]
    assert shown["site"]["latitude"] == 12.5
    assert str(HOME_LAT) not in str(shown)
