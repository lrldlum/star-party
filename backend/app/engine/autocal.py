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
    """Classify a time-ordered list of sensor-center shifts, in pixels.

    ``dithering`` when there are at least ``DITHER_MIN_FRAMES`` lights and at least
    ``DITHER_MIN_POSITIONS`` places, separated by at least ``DITHER_MEDIAN_SHIFT_PX``.
    ASIAIR often dithers a few pixels and then sits for several frames, so the median
    step between neighbours can be ~0. Those dwells still count: the positions are taken
    over the whole set. A run of large steps (a dither every frame) counts too.
    Guiding drift is a walk of sub-threshold steps, so it stays ``not_dithering``, as does
    one recenter (only two places). Fewer than ``DITHER_MIN_FRAMES`` registrations is ``unknown``.
    """
    pts = [(float(p[0]), float(p[1])) for p in offsets]
    frames = len(pts)
    shifts = [float(np.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])) for i in range(frames - 1)]
    median = float(np.median(shifts)) if shifts else None
    positions, spread = _cluster_spread(pts, DITHER_CLUSTER_PX)
    jumps = sum(1 for step in shifts if step >= DITHER_MEDIAN_SHIFT_PX)
    # A steady walk (2 px every frame, always the same way) has many places and a large
    # median step, but it never turns around or comes back. That is guiding drift, not a dither.
    wandered = _turns_or_revisits(pts)
    settled = (positions >= DITHER_MIN_POSITIONS and spread >= DITHER_MEDIAN_SHIFT_PX
               and jumps >= max(2, positions - 1) and wandered)
    every_frame = (median is not None and median >= DITHER_MEDIAN_SHIFT_PX
                   and positions >= DITHER_MIN_POSITIONS and wandered)
    if frames < DITHER_MIN_FRAMES:
        status = "unknown"
    elif settled or every_frame:
        status = "dithering"
    else:
        status = "not_dithering"
    return {
        "status": status,
        "median_shift_px": None if median is None else round(median, 4),
        "positions": positions,
        "spread_px": round(spread, 4),
        "frames": frames,
    }


def sensor_shift(matrix, width: int | None = None, height: int | None = None) -> tuple[float, float]:
    """Where the sensor center lands, relative to itself, under an align.py transform.

    The translation column is where the origin lands. On a 6248×4176 frame a fraction of a
    degree of rotation swings that origin by many pixels while the center, which is what a
    dither moves, has barely moved. When the frame size is known the center is used.
    """
    a, b, tx = (float(matrix[0][0]), float(matrix[0][1]), float(matrix[0][2]))
    c, d, ty = (float(matrix[1][0]), float(matrix[1][1]), float(matrix[1][2]))
    if width and height and int(width) > 1 and int(height) > 1:
        cx, cy = (int(width) - 1) / 2.0, (int(height) - 1) / 2.0
        return (a * cx + b * cy + tx - cx, c * cx + d * cy + ty - cy)
    return (tx, ty)


def _turns_or_revisits(pts: list[tuple[float, float]]) -> bool:
    """True when the track changes direction, or a later frame returns to an earlier place.

    A colinear monotonic walk (every step the same way) is not a dither, even when each
    step is several pixels. Sub-pixel steps are ignored so a dwell's guiding noise does
    not look like a turn.
    """
    steps = []
    for i in range(len(pts) - 1):
        dx = pts[i + 1][0] - pts[i][0]
        dy = pts[i + 1][1] - pts[i][1]
        if dx * dx + dy * dy >= 0.25:
            steps.append((dx, dy))
    for a, b in zip(steps, steps[1:]):
        na = (a[0] * a[0] + a[1] * a[1]) ** 0.5
        nb = (b[0] * b[0] + b[1] * b[1]) ** 0.5
        if na < 1e-9 or nb < 1e-9:
            continue
        if (a[0] * b[0] + a[1] * b[1]) / (na * nb) < 0.5:
            return True
    for i in range(2, len(pts)):
        p = pts[i]
        for q in pts[:i - 1]:
            if (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 <= DITHER_CLUSTER_PX ** 2:
                return True
    return False


def _cluster_spread(pts: list[tuple[float, float]], tol: float) -> tuple[int, float]:
    """Greedy clusters, and the distance between the two farthest centres (0 if one place)."""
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
    centers = [(sum(q[0] for q in cluster) / len(cluster), sum(q[1] for q in cluster) / len(cluster))
               for cluster in clusters]
    spread = 0.0
    for i, a in enumerate(centers):
        for b in centers[i + 1:]:
            spread = max(spread, float(np.hypot(a[0] - b[0], a[1] - b[1])))
    return len(clusters), spread


def offsets_from_subs(subs: dict, member_id: str, rig: str) -> list[tuple[float, float]]:
    """Sensor-center shifts of one member's accepted lights on one rig, oldest first.

    align.py stores an affine that maps source pixels onto the reference. The shift used here is
    where the sensor center moves (``sensor_shift``), not the origin, so a small rotation of a
    6248×4176 frame is not mistaken for a dither. Without a frame size the translation column is used.
    """
    member_id = str(member_id)
    rows = []
    for sub in (subs or {}).values():
        if str(sub.get("member")) != member_id or sub.get("rig") != rig or sub.get("status") != "accepted":
            continue
        matrix = (sub.get("transform") or {}).get("matrix")
        if not matrix or len(matrix) < 2 or len(matrix[0]) < 3 or len(matrix[1]) < 3:
            continue
        header = sub.get("header") or {}
        dx, dy = sensor_shift(matrix, header.get("width"), header.get("height"))
        rows.append((str(sub.get("received_at") or ""), dx, dy))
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
