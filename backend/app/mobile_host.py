"""Mobile Host (2-Person): a phone-coordinated Star Party with no Windows host daemon.

Two friends in the field can create, invite, upload (ASIAIR or camera-roll/file),
and watch a live preview stack through the Star Party backend. The party is
capped at two members and stacks at preview resolution so a phone-sized session
stays memory-safe. Larger parties and full-resolution raw stacking stay on a
PC or GPU host.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

HOST_MODE_PC = "pc"
HOST_MODE_MOBILE_2P = "mobile_2p"
HOST_MODES = (HOST_MODE_PC, HOST_MODE_MOBILE_2P)

MOBILE_2P_MAX_MEMBERS = 2
MOBILE_2P_MAX_RIGS = 2
MOBILE_2P_MAX_SPECTATORS = 0
MOBILE_2P_PREVIEW_EDGE = 800
MOBILE_2P_BIN_FACTOR = 2
MOBILE_2P_FULL_RESTACK_LIMIT = 8

PC_HOST_NOTE = (
    "PC or GPU hosting is for larger parties and full-resolution raw stacking."
)
MOBILE_2P_STACK_NOTE = (
    "Mobile Host stacks a live preview at reduced resolution. "
    + PC_HOST_NOTE
)
MOBILE_2P_CAP_MESSAGE = (
    "This Mobile Host (2-Person) party is limited to 2 people. "
    "A third person cannot join. " + PC_HOST_NOTE
)
MOBILE_2P_LOCK_MESSAGE = (
    "Mobile Host (2-Person) stays capped at 2 members. " + PC_HOST_NOTE
)


def normalize_host_mode(value: str | None) -> str:
    text = (value or HOST_MODE_PC).strip().lower().replace("-", "_")
    aliases = {
        "mobile": HOST_MODE_MOBILE_2P,
        "mobile2p": HOST_MODE_MOBILE_2P,
        "iphone": HOST_MODE_MOBILE_2P,
        "phone": HOST_MODE_MOBILE_2P,
        "desktop": HOST_MODE_PC,
        "windows": HOST_MODE_PC,
        "gpu": HOST_MODE_PC,
    }
    text = aliases.get(text, text)
    if text not in HOST_MODES:
        raise ValueError("Host mode is pc or mobile_2p.")
    return text


def host_mode_of(party) -> str:
    raw = getattr(party, "host_mode", None) or HOST_MODE_PC
    try:
        return normalize_host_mode(str(raw))
    except ValueError:
        return HOST_MODE_PC


def is_mobile_2p(party) -> bool:
    return host_mode_of(party) == HOST_MODE_MOBILE_2P


def member_cap_of(party) -> int | None:
    """Hard member cap. None means the party uses the usual imaging-rig capacity."""
    if is_mobile_2p(party):
        return MOBILE_2P_MAX_MEMBERS
    raw = getattr(party, "max_members", None)
    if raw is None:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def apply_mobile_2p(party) -> None:
    """Force the 2-person mobile constraints. Call after any access fields."""
    party.host_mode = HOST_MODE_MOBILE_2P
    party.max_members = MOBILE_2P_MAX_MEMBERS
    party.max_rigs = MOBILE_2P_MAX_RIGS
    party.max_spectators = MOBILE_2P_MAX_SPECTATORS
    party.waitlist_enabled = False


def live_params_for_party(party) -> dict:
    """Preview-resolution, memory-safe live params for a mobile_2p stack."""
    if party is None or not is_mobile_2p(party):
        return {}
    return {
        "defer_full_outputs": True,
        "preview_only": True,
        "preview_edge": MOBILE_2P_PREVIEW_EDGE,
        "bin_factor": MOBILE_2P_BIN_FACTOR,
        "full_restack_limit": MOBILE_2P_FULL_RESTACK_LIMIT,
        "write_outputs": True,
    }


def stacking_payload(party) -> dict:
    if is_mobile_2p(party):
        return {
            "mode": "preview",
            "preview_edge": MOBILE_2P_PREVIEW_EDGE,
            "bin_factor": MOBILE_2P_BIN_FACTOR,
            "full_res_raw": False,
            "note": MOBILE_2P_STACK_NOTE,
        }
    return {
        "mode": "full",
        "preview_edge": 1200,
        "bin_factor": 1,
        "full_res_raw": True,
        "note": PC_HOST_NOTE,
    }


def party_mode_fields(party) -> dict:
    mode = host_mode_of(party)
    cap = member_cap_of(party)
    return {
        "host_mode": mode,
        "max_members": cap,
        "stacking": stacking_payload(party),
    }


def assert_member_slot(db: Session, party, *, already_active: bool = False) -> None:
    """Reject a join that would exceed the mobile 2-person cap."""
    if already_active:
        return
    cap = member_cap_of(party)
    if cap is None:
        return
    from .party_logic import member_count

    if member_count(db, party) >= cap:
        raise ValueError(MOBILE_2P_CAP_MESSAGE if is_mobile_2p(party) else f"This party is full ({cap} members).")


def refuse_mobile_2p_capacity_edit(party, fields: dict) -> None:
    """Hosts cannot raise the 2-person cap or turn waitlist/spectators back on."""
    if not is_mobile_2p(party):
        return
    if "max_rigs" in fields and fields["max_rigs"] is not None and int(fields["max_rigs"]) > MOBILE_2P_MAX_RIGS:
        raise ValueError(MOBILE_2P_LOCK_MESSAGE)
    if "max_spectators" in fields and fields["max_spectators"] is not None and int(fields["max_spectators"]) > 0:
        raise ValueError(MOBILE_2P_LOCK_MESSAGE)
    if fields.get("waitlist_enabled"):
        raise ValueError(MOBILE_2P_LOCK_MESSAGE)
