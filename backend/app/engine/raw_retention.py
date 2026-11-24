"""Raw light retention (plan step 12, Justin's rules of Nov 24 2026).

* Every accepted light's raw file is kept in <stack>/raw/<sub>.fits while its party runs, and until
  RAW_KEEP_AFTER_END_HOURS (default 24) after the party ends (Party.closed_at). Then a sweep deletes them.
* Masters are never deleted here: outputs/ (group and per-filter masters), calib/<member>/<rig>/master_*.fits and
  their calibration frames, and anything else in the stack stay.
* Disk guard: while free space on the stacks disk is under RAW_DISK_MIN_FREE_GB (default 15), new raw frames are
  not saved. The light is still calibrated, stacked and counted; only its raw copy is skipped, and the sub records
  ``raw = "skipped_disk_low"`` so the app can say raw downloads are partial.
* A party that is ended and then reopened (closed_at cleared) is not swept; raws already deleted stay deleted.
* Stacks without a party never reach a party end, so their raws are not swept by this rule.
"""
from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

GB = 1024 ** 3


def keep_after_end() -> timedelta:
    return timedelta(hours=float(os.environ.get("RAW_KEEP_AFTER_END_HOURS", "24")))


def min_free_bytes() -> int:
    return int(float(os.environ.get("RAW_DISK_MIN_FREE_GB", "15")) * GB)


def _disk_usage(path: Path):  # monkeypatched in tests
    return shutil.disk_usage(path)


def disk_state(path: Path) -> dict:
    """{"low": bool, "free_bytes", "min_free_bytes"} for the filesystem holding ``path``."""
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        free = int(_disk_usage(p).free)
    except OSError:
        return {"low": False, "free_bytes": None, "min_free_bytes": min_free_bytes()}
    floor = min_free_bytes()
    return {"low": free < floor, "free_bytes": free, "min_free_bytes": floor}


def purge_at(closed_at: datetime | None) -> datetime | None:
    if closed_at is None:
        return None
    if closed_at.tzinfo is None:
        closed_at = closed_at.replace(tzinfo=timezone.utc)
    return closed_at + keep_after_end()


def due(closed_at: datetime | None, now: datetime | None = None) -> bool:
    at = purge_at(closed_at)
    return at is not None and (now or datetime.now(timezone.utc)) >= at


def purge_stack_raws(stack_dir: Path, now: datetime | None = None) -> dict:
    """Delete the raw light files of one stack (only <stack>/raw/*.fits) under the stack lock and mark the subs.
    Returns {"files", "bytes"}."""
    from .session import StackSession
    s = StackSession(Path(stack_dir))
    files = 0
    size = 0
    with s._locked():
        raw = s.root / "raw"
        for f in sorted(raw.glob("*.fits")) if raw.exists() else []:
            try:
                size += f.stat().st_size
                f.unlink()
                files += 1
            except OSError:
                continue
        for sub in s.m["subs"].values():
            if sub.get("raw") == "kept" or (sub.get("raw") is None and sub.get("status") == "accepted"):
                sub["raw"] = "purged"
        s.m["raw_purged_at"] = (now or datetime.now(timezone.utc)).isoformat()
        s.m["raw_purged"] = {"files": files, "bytes": size}
    return {"files": files, "bytes": size}


def sweep(db, stacks_root: Path, now: datetime | None = None) -> list[dict]:
    """Purge raws of every party stack whose party ended more than RAW_KEEP_AFTER_END_HOURS ago."""
    from ..models import Party
    now = now or datetime.now(timezone.utc)
    out = []
    root = Path(stacks_root)
    for d in sorted(root.iterdir()) if root.exists() else []:
        mf = d / "manifest.json"
        if not mf.exists():
            continue
        try:
            m = json.loads(mf.read_text())
        except ValueError:
            continue
        pid = m.get("party_id")
        if not pid:
            continue
        if not (d / "raw").exists() or not any((d / "raw").glob("*.fits")):
            continue
        party = db.get(Party, int(pid))
        if party is None or party.status != "closed" or not due(party.closed_at, now):
            continue
        res = purge_stack_raws(d, now)
        out.append({"stack": d.name, "party_id": pid, **res})
    return out


def summary(m: dict, closed_at: datetime | None = None, party_closed: bool = False) -> dict:
    """What the app shows about raw subs for one stack manifest."""
    acc = [s for s in (m.get("subs") or {}).values() if s.get("status") == "accepted"]
    purged = bool(m.get("raw_purged_at"))
    kept = sum(1 for s in acc if s.get("raw") == "kept") if not purged else 0
    skipped = sum(1 for s in acc if s.get("raw") == "skipped_disk_low")
    at = purge_at(closed_at) if party_closed else None
    if purged:
        state = "deleted"
    elif skipped:
        state = "partial"
    elif kept:
        state = "kept"
    else:
        state = "none"
    return {"state": state, "accepted": len(acc), "kept": kept, "skipped_disk_low": skipped,
            "purge_at": at.isoformat() if at and not purged else None, "purged_at": m.get("raw_purged_at"),
            "disk_low": bool((m.get("raw_guard") or {}).get("low")),
            "keep_after_end_hours": keep_after_end().total_seconds() / 3600}
