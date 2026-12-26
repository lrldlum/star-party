"""Host-controlled, unguessable, read-only spectator links for a live party.

The public watch page and JSON API show the evolving stack, target, integration
time, frame count, and contributor names/rigs. They never include site
coordinates, emails, tokens, LAN addresses, or write controls.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Party

TOKEN_PREFIX = "sps_"
TOKEN_BODY_LEN = 32
TOKEN_RE = re.compile(r"^sps_[A-Za-z0-9_-]{32}$")

# Keys that must never appear in a public spectator payload.
PRIVATE_KEYS = frozenset({
    "latitude", "longitude", "lat", "lon", "email", "password", "password_hash",
    "token", "spectator_token", "spectator_token_hash", "invite_token",
    "authorization", "cookie", "jwt", "site", "site_name", "location",
    "viewer_location", "elevation_m", "lan", "lan_ip", "ip", "address",
    "stack_id", "engine_stack_id", "preview_token", "member_id", "user_id",
    "photo", "photo_url", "bortle_latitude", "bortle_longitude",
})


def new_token() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    body = "".join(secrets.choice(alphabet) for _ in range(TOKEN_BODY_LEN))
    token = TOKEN_PREFIX + body
    if not TOKEN_RE.match(token):
        raise RuntimeError("spectator token format")
    return token


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def looks_like_token(token: str | None) -> bool:
    return bool(token) and bool(TOKEN_RE.match(token or ""))


def party_for_token(db: Session, token: str | None) -> Party | None:
    """Return the party for a live spectator token. Unknown and revoked tokens are the same miss."""
    if not looks_like_token(token):
        return None
    digest = token_hash(token or "")
    party = db.scalar(select(Party).where(Party.spectator_token_hash == digest))
    if party is None or not party.spectator_token_hash:
        return None
    if not hmac.compare_digest(party.spectator_token_hash, digest):
        return None
    stored = party.spectator_token or ""
    if stored and not hmac.compare_digest(stored, token or ""):
        return None
    return party


def enable_link(party: Party) -> str:
    """Create a token if the party does not already have one. Returns the plaintext token."""
    if party.spectator_token and party.spectator_token_hash:
        return party.spectator_token
    token = new_token()
    party.spectator_token = token
    party.spectator_token_hash = token_hash(token)
    return token


def revoke_link(party: Party) -> None:
    party.spectator_token = None
    party.spectator_token_hash = None


def rotate_link(party: Party) -> str:
    """Issue a fresh token so previously printed QR codes stop working."""
    revoke_link(party)
    return enable_link(party)


def host_status(party: Party, base_url: str) -> dict:
    enabled = bool(party.spectator_token_hash and party.spectator_token)
    payload = {"enabled": enabled}
    if enabled:
        token = party.spectator_token or ""
        payload["token"] = token
        payload["path"] = f"/watch/{token}"
        payload["url"] = f"{base_url.rstrip('/')}/watch/{token}"
    return payload


def format_integration(seconds: float | int | None) -> str:
    total = max(0, int(seconds or 0))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def _rig_label(member: dict) -> str | None:
    rig = member.get("rig") if isinstance(member.get("rig"), dict) else None
    if not rig:
        return None
    name = (rig.get("name") or "").strip()
    camera = (rig.get("camera") or "").strip()
    scope = (rig.get("telescope") or "").strip()
    parts = [part for part in (name, camera, scope) if part]
    # Keep the first distinct labels so a rig named after its camera is not repeated.
    seen: list[str] = []
    for part in parts:
        if part not in seen:
            seen.append(part)
    return " · ".join(seen) or None


def _contributors(db: Session, party: Party) -> list[dict]:
    from .party_logic import party_members

    rows = []
    for member in party_members(db, party):
        name = (member.get("display_name") or "").strip() or "Member"
        rows.append({"name": name, "rig": _rig_label(member)})
    return rows


def _stack_numbers(party: Party) -> dict:
    from .party_logic import party_stack_summary
    from .party_telemetry import member_payload

    stack = None
    try:
        stack = party_stack_summary(None, party.id)
    except Exception:
        stack = None
    telemetry = {}
    try:
        telemetry = member_payload(party) or {}
    except Exception:
        telemetry = {}
    totals = telemetry.get("totals") or {}
    preview = telemetry.get("preview") or {}
    accepted = int((stack or {}).get("accepted_count") or totals.get("frames_accepted") or 0)
    received = int((stack or {}).get("received_count") or totals.get("frames_received") or accepted)
    exposure = float((stack or {}).get("total_exposure") or totals.get("integration_s") or 0)
    version = int((stack or {}).get("preview_version") or preview.get("version") or 0)
    has_preview = bool((stack or {}).get("preview_url") or preview.get("updated_at") or version)
    return {
        "accepted": accepted,
        "received": received,
        "exposure": exposure,
        "version": version,
        "has_preview": has_preview,
        "updated_at": (stack or {}).get("preview_updated_at") or preview.get("updated_at"),
        "stack_id": (stack or {}).get("engine_stack_id") or (telemetry.get("party") or {}).get("stack_id"),
    }


def public_payload(db: Session, party: Party, token: str) -> dict:
    from .party_logic import party_name, party_target_label

    numbers = _stack_numbers(party)
    status = party.status or "open"
    if status == "open":
        status = "live"
    has_preview = bool(numbers["has_preview"] and numbers["stack_id"] and preview_file(party))
    payload = {
        "read_only": True,
        "party_name": party_name(db, party),
        "target_name": party_target_label(db, party) or party.target_label,
        "status": status,
        "live": status == "live",
        "integration_s": numbers["exposure"],
        "integration_label": format_integration(numbers["exposure"]),
        "frame_count": numbers["accepted"],
        "accepted_count": numbers["accepted"],
        "received_count": numbers["received"],
        "has_preview": has_preview,
        "preview_version": numbers["version"] or None,
        "preview_updated_at": numbers["updated_at"],
        "contributors": _contributors(db, party),
        "pins": _public_pins(db, party),
        "latest_accepted": _public_latest(party),
        "red_light": {
            "supported": True,
            "storage_key": "sp-night",
            "zero_login": True,
        },
        "zero_login": True,
    }
    from .spectator_facts import target_facts

    payload["target_facts"] = target_facts(
        payload.get("target_name"),
        frame_count=numbers["accepted"],
        integration_label=payload["integration_label"],
    )
    _assert_public(payload)
    return payload


def _public_pins(db: Session, party: Party) -> list[dict]:
    from .party_pins import public_pins

    try:
        return public_pins(db, party)
    except Exception:
        return []


def _public_latest(party: Party) -> dict | None:
    from .latest_accepted import public_latest_accepted
    from .party_logic import party_stack_summary

    try:
        stack = party_stack_summary(None, party.id) or {}
    except Exception:
        return None
    return public_latest_accepted(stack.get("latest_accepted"))


def preview_file(party: Party) -> tuple[Path, str] | None:
    """Latest live preview bytes for this party, without exposing the stack id."""
    numbers = _stack_numbers(party)
    stack_id = numbers.get("stack_id")
    if not stack_id:
        return None
    try:
        from .engine_routes import _ID, stacks_root
    except Exception:
        return None
    if not _ID.match(str(stack_id)):
        return None
    root = stacks_root() / str(stack_id)
    outputs = root / "outputs"
    for name, media in (
        ("display_preview.jpg", "image/jpeg"),
        ("live_preview.jpg", "image/jpeg"),
        ("preview.png", "image/png"),
        ("display_preview.png", "image/png"),
    ):
        path = outputs / name
        if path.is_file():
            return path, media
    return None


def _assert_public(node, path: str = "") -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            lowered = str(key).lower()
            if lowered in PRIVATE_KEYS or "token" in lowered or "email" in lowered:
                raise RuntimeError(f"spectator payload leaked {path + key}")
            _assert_public(value, path + str(key) + ".")
    elif isinstance(node, list):
        for index, item in enumerate(node):
            _assert_public(item, f"{path}{index}.")
    elif isinstance(node, str):
        lowered = node.lower()
        if "@" in node and "." in node.split("@")[-1]:
            raise RuntimeError("spectator payload leaked an email")
        if "sps_" in lowered:
            raise RuntimeError("spectator payload leaked a token")
