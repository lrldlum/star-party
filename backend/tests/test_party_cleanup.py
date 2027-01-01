"""Empty hosted parties can be deleted; downloads last 48 hours after close."""
from __future__ import annotations

from datetime import timedelta

from app.models import Party, utcnow
from app.party_logic import download_window, downloads_allowed
from test_party_lifecycle import _create
from test_party_multi import env  # noqa: F401


def test_host_can_delete_an_empty_party(env):
    client, _old, auth, _Session, _stacks = env
    party = _create(client, auth)
    gone = client.delete(f"/api/parties/{party['id']}", headers=auth["Justin"])
    assert gone.status_code == 200, gone.text
    missing = client.get(f"/api/parties/{party['id']}", headers=auth["Justin"])
    assert missing.status_code == 404


def test_member_cannot_delete_someone_elses_party(env):
    client, _old, auth, _Session, _stacks = env
    party = _create(client, auth)
    denied = client.delete(f"/api/parties/{party['id']}", headers=auth["Amy"])
    assert denied.status_code == 403


def test_download_window_expires_after_48_hours():
    party = Party(id=1, host_user_id=1, status="closed", night_label="Tonight", vote_closes_at=utcnow())
    party.closed_at = utcnow() - timedelta(hours=10)
    window = download_window(party)
    assert window["downloads_expired"] is False
    assert window["download_hours_left"] >= 37
    party.closed_at = utcnow() - timedelta(hours=49)
    assert downloads_allowed(party) is False
