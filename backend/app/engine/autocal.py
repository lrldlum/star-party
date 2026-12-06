"""Synthetic calibration from a member's own lights, when they upload no flats, darks, or bias.

Real frames and library masters always win. Anything this module writes is named ``master_synth_*`` and is
never adopted as a real master (``master_bias``, ``master_dark``, ``master_flat``, ``master_darkflat``).

Phase 1 (this file so far): decide, per member and per rig, whether the lights were dithered, and whether
synthetic calibration is allowed to run. The toggle defaults on when that rig has no real calibration.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

# A dither is a set of distinct sensor positions, not one recenter and not guiding drift.
# Frame-to-frame offsets come from the registration translation (source origin in the reference frame).
DITHER_MIN_FRAMES = 4
DITHER_MEDIAN_SHIFT_PX = 2.0
DITHER_MIN_POSITIONS = 3
DITHER_CLUSTER_PX = 2.0

REAL_MASTER_FILES = ("master_bias.fits", "master_dark.fits", "master_flat.fits", "master_darkflat.fits")
SYNTH_PREFIX = "master_synth_"


def is_synthetic_master(name: str) -> bool:
    """True for files this feature writes. Library reuse must ignore them."""
    return Path(name).name.startswith(SYNTH_PREFIX)


def detect_dither(offsets) -> dict:
    """Classify a time-ordered list of (x, y) registration translations.

    ``dithering`` when there are at least ``DITHER_MIN_FRAMES`` positions, the median frame-to-frame
    shift is at least ``DITHER_MEDIAN_SHIFT_PX``, and those positions fall into at least
    ``DITHER_MIN_POSITIONS`` clusters (points within ``DITHER_CLUSTER_PX`` of a cluster centre are one
    position). Fewer than ``DITHER_MIN_FRAMES`` registrations is ``unknown``. Anything else is
    ``not_dithering`` (a parked mount, guiding drift, or a single recenter).
    """
    pts = [(float(p[0]), float(p[1])) for p in offsets]
    frames = len(pts)
    shifts = [float(np.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])) for i in range(frames - 1)]
    median = float(np.median(shifts)) if shifts else None
    positions = _cluster_count(pts, DITHER_CLUSTER_PX)
    if frames < DITHER_MIN_FRAMES:
        status = "unknown"
    elif median is not None and median >= DITHER_MEDIAN_SHIFT_PX and positions >= DITHER_MIN_POSITIONS:
        status = "dithering"
    else:
        status = "not_dithering"
    return {
        "status": status,
        "median_shift_px": None if median is None else round(median, 4),
        "positions": positions,
        "frames": frames,
    }


def _cluster_count(pts: list[tuple[float, float]], tol: float) -> int:
    """Greedy clusters. A point joins the first cluster whose current centre is within ``tol``."""
    clusters: list[list[tuple[float, float]]] = []
    for p in pts:
        placed = False
        for cluster in clusters:
            cx = sum(q[0] for q in cluster) / len(cluster)
            cy = sum(q[1] for q in cluster) / len(cluster)
            if float(np.hypot(p[0] - cx, p[1] - cy)) <= tol:
                cluster.append(p)
                placed = True
                break
        if not placed:
            clusters.append([p])
    return len(clusters)


def offsets_from_subs(subs: dict, member_id: str, rig: str) -> list[tuple[float, float]]:
    """Registration translations of one member's accepted lights on one rig, oldest first.

    The translation column is where the source origin lands in the reference frame. For one rig the
    scale is ~1 and the rotation is ~0, so the change in that translation is the dither in pixels.
    """
    member_id = str(member_id)
    rows = []
    for sub in (subs or {}).values():
        if str(sub.get("member")) != member_id or sub.get("rig") != rig or sub.get("status") != "accepted":
            continue
        matrix = (sub.get("transform") or {}).get("matrix")
        if not matrix or len(matrix) < 2 or len(matrix[0]) < 3 or len(matrix[1]) < 3:
            continue
        rows.append((str(sub.get("received_at") or ""), float(matrix[0][2]), float(matrix[1][2])))
    rows.sort()
    return [(x, y) for _t, x, y in rows]


def has_real_calibration(folder: Path | None, info: dict | None) -> bool:
    """True when this rig has a real bias, dark, flat, or flat dark (file or recorded master flag)."""
    if any((info or {}).get(k) for k in ("bias", "dark", "flat", "darkflat")):
        return True
    if folder is None:
        return False
    return any((folder / name).is_file() for name in REAL_MASTER_FILES)


def resolve_toggle(enabled, has_real: bool) -> dict:
    """``enabled`` is True (on), False (off), or None (auto: on when there is no real calibration).

    Real calibration wins even when the toggle is forced on. Synthetic files are then not applied.
    """
    if enabled is True:
        toggle = "on"
    elif enabled is False:
        toggle = "off"
    else:
        toggle = "auto"
    if has_real:
        reason, active = "real_calibration", False
    elif enabled is False:
        reason, active = "toggled_off", False
    elif enabled is True:
        reason, active = "toggled_on", True
    else:
        reason, active = "no_real_calibration", True
    return {"toggle": toggle, "active": active, "reason": reason, "has_real": has_real}


def rig_ids(manifest: dict, member_id: str) -> list[str]:
    """Rigs this member has lights, a toggle, or real calibration for."""
    member_id = str(member_id)
    found = set()
    for sub in (manifest.get("subs") or {}).values():
        if str(sub.get("member")) == member_id and sub.get("rig"):
            found.add(str(sub["rig"]))
    for rig in ((manifest.get("autocal") or {}).get(member_id) or {}):
        found.add(str(rig))
    for rig in ((manifest.get("calibration") or {}).get(member_id) or {}):
        found.add(str(rig))
    return sorted(found)


def rig_report(manifest: dict, member_id: str, rig: str, stack_root: Path | None = None) -> dict:
    """One rig's dither status and whether synthetic calibration may run. No pixels are read."""
    member_id = str(member_id)
    subs = manifest.get("subs") or {}
    info = ((manifest.get("calibration") or {}).get(member_id) or {}).get(rig) or {}
    stored = ((manifest.get("autocal") or {}).get(member_id) or {}).get(rig) or {}
    folder = None if stack_root is None else Path(stack_root) / "calib" / member_id / rig
    decision = resolve_toggle(stored.get("enabled", None) if "enabled" in stored else None,
                              has_real_calibration(folder, info))
    dither = detect_dither(offsets_from_subs(subs, member_id, rig))
    synth = stored.get("synthetic") or {}
    return {
        **decision,
        "dither": dither,
        "synthetic": {
            "bias": bool(synth.get("bias")),
            "flat": bool(synth.get("flat")),
            "hot_pixels": int(synth.get("hot_pixels") or 0),
            "warning": synth.get("warning"),
            "flat_mode": synth.get("flat_mode"),
        },
        "notes": list(stored.get("notes") or []),
    }


def autocal_block(manifest: dict, stack_root: Path | None = None) -> dict:
    """member -> rig -> rig_report, for calibration_state and the party payload."""
    members = set()
    for sub in (manifest.get("subs") or {}).values():
        if sub.get("member") is not None:
            members.add(str(sub["member"]))
    for mid in (manifest.get("autocal") or {}):
        members.add(str(mid))
    for mid in (manifest.get("calibration") or {}):
        members.add(str(mid))
    out = {}
    for mid in sorted(members):
        rigs = rig_ids(manifest, mid)
        if rigs:
            out[mid] = {rig: rig_report(manifest, mid, rig, stack_root) for rig in rigs}
    return out


def before_after_state(manifest: dict, stack_root: Path | None = None) -> dict:
    """Whether a before/after preview of synthetic calibration can be shown. The file is written when
    synthetic calibration is first applied (phase 3). The UI is later; the state is here now."""
    info = manifest.get("before_autocal") or {}
    available = bool(stack_root and (Path(stack_root) / "outputs" / "before_autocal.png").is_file())
    return {
        "available": available,
        "version": info.get("version"),
        "member": info.get("member"),
        "rig": info.get("rig"),
        "at": info.get("at"),
        "kinds": list(info.get("kinds") or []),
    }


def member_activity(manifest: dict, member_id: str, stack_root: Path | None = None) -> dict:
    """One line for the party member list: dithering if any of their rigs is, active if any may run."""
    rigs = rig_ids(manifest, member_id)
    if not rigs:
        return {"active": False, "dither": "unknown", "warning": None}
    reports = [rig_report(manifest, member_id, rig, stack_root) for rig in rigs]
    statuses = [r["dither"]["status"] for r in reports]
    if "dithering" in statuses:
        dither = "dithering"
    elif "not_dithering" in statuses:
        dither = "not_dithering"
    else:
        dither = "unknown"
    warning = next((r["synthetic"]["warning"] for r in reports if r["synthetic"].get("warning")), None)
    return {"active": any(r["active"] for r in reports), "dither": dither, "warning": warning}
