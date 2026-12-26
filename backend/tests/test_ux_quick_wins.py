"""UX quick wins: framing-lock chat text, rejection labels, telemetry reasons."""

from __future__ import annotations

from app.party_access import framing_lock_chat_body
from app.reject_reasons import human_reject_reason, rejection_record


FRAMING = (
    "Framing lock v1 (suggested settings, not a command): NGC 2244 · "
    "RA 97.900° Dec +4.900° · rotation 0.0°. The ASIAIR stays read-only."
)


def test_framing_lock_chat_body_keeps_the_full_announcement():
    body = framing_lock_chat_body(1, "NGC 2244", 97.9, 4.9, 0.0)
    assert body == FRAMING
    assert body.startswith("Framing lock v1")
    assert "rotation 0.0°" in body
    assert body.endswith("The ASIAIR stays read-only.")
    assert not body.startswith("rotation")


def test_human_reject_reason_covers_the_live_labels():
    assert human_reject_reason("trailed or elongated stars (eccentricity 0.72)") == "trailed stars"
    assert human_reject_reason("too few stars (4)") == "too few stars"
    assert human_reject_reason("this frame is of a different target (1.80° from NGC 2244)") == "different target"
    assert human_reject_reason("no plate-solve or FITS coordinates") == "no coordinates"
    assert human_reject_reason("coordinates_missing") == "no coordinates"


def test_rejection_record_skips_accepted_lights_and_keeps_the_member():
    accepted = rejection_record({"status": "accepted", "member": "1", "reason": None}, "Alex")
    assert accepted is None
    rejected = rejection_record(
        {"status": "rejected", "member": "sam", "filename": "Light_trail.fits", "reason": "trailed stars"},
        "Sam",
    )
    assert rejected["name"] == "Sam"
    assert rejected["label"] == "trailed stars"
    assert rejected["file"] == "Light_trail.fits"
