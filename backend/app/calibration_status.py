"""Calibration status of a member/rig (CDS, Nov 24 2026). Same rule as mobile/src/calibrationStatus.ts.

Only a missing FLAT ever warns ("No flats"). Flats + flat darks without darks or bias (Justin's workflow) is fully
calibrated: missing darks or bias never warn when flats are there. Spec 3.3 banner: shown when a contributor with
>= 10 % of the group minutes has no flats (or no calibration at all)."""
from __future__ import annotations

BANNER_MIN_SHARE = 0.10


def calibration_status(cal: dict | None) -> str:
    c = cal or {}
    if not c.get("flat"):
        return "no_flats" if (c.get("dark") or c.get("bias") or c.get("darkflat")) else "uncalibrated"
    return "calibrated" if (c.get("darkflat") or c.get("dark") or c.get("bias")) else "flats_only"


def warns_no_flats(cal: dict | None) -> bool:
    return calibration_status(cal) in ("no_flats", "uncalibrated")


def banner_members(contrib: list[dict]) -> list[str]:
    """Members the uncalibrated banner names: [{"member", "minutes", "calibration": {...}}] -> member ids."""
    total = sum(float(c.get("minutes") or 0) for c in contrib) or 0.0
    if total <= 0:
        return []
    return [str(c["member"]) for c in contrib
            if float(c.get("minutes") or 0) / total >= BANNER_MIN_SHARE and warns_no_flats(c.get("calibration"))]
