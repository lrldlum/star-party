"""Raw light retention (plan step 12, Justin's rules of Nov 24 2026).

* Every accepted light's raw file is kept in <stack>/raw/<sub>.fits while its party runs, and until
  RAW_KEEP_AFTER_END_HOURS (default 24) after the party ends (Party.closed_at). Then a sweep deletes them.
* Masters are never deleted here: outputs/ (group and per-filter masters), calib/<member>/<rig>/master_*.fits and
  their calibration frames, and anything else in the stack stay.
* Disk guard: while free space on the stacks disk is under RAW_DISK_MIN_FREE_GB (default 15), new raw frames are
  not saved. The light is still calibrated, stacked and counted; only its raw copy is skipped, and the sub records
  ``raw = "skipped_disk_low"`` so the app can say raw downloads are partial.
* A party that is ended and then reopened (closed_at cleared) is not swept; raws already deleted stay deleted.

Gaps closed (Justin, Nov 24 2026 22:44 UTC):
* Calibration raw frames (calib/<member>/<rig>/raw/<kind>/*.fits) and the per-sub caches (cache/*.npy|npz: the
  registered frames, Live view previews and running sums; the hidden master/hot-pixel caches next to the masters;
  tmp/) follow the same rule. Kept: outputs/ (group and per-filter masters), calib/**/master_*.fits with a
  provenance.json written first (so the masters are still matched by the library), reference_*.
* Solo stacks (no party) get the same rule measured from the solo session end = the last upload to the stack
  (a light or calibration frame; the stack creation time if there is none): deleted 1 day after that.
* RAW_KEEP_PARTIES (comma-separated party ids) and RAW_KEEP_STACKS (comma-separated stack directory names) are
  never purged. Everything else still follows the 1-day rule. Unset or empty means no exemptions.
* Once the frames are cleared the stack is read-only for pixels: re-stacking, re-calibration and new lights are
  refused with FRAMES_CLEARED (the masters stay downloadable). ``frames_cleared(m)`` tells the app.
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


def keep_parties() -> set[int]:
    """Party ids in RAW_KEEP_PARTIES (comma-separated) whose raws the sweep must never delete."""
    return {int(x) for x in os.environ.get("RAW_KEEP_PARTIES", "").split(",") if x.strip().isdigit()}


def keep_stacks() -> set[str]:
    """Stack ids in RAW_KEEP_STACKS (comma-separated) whose raws the sweep must never delete."""
    return {x.strip() for x in os.environ.get("RAW_KEEP_STACKS", "").split(",") if x.strip()}


def _kept(stack_dir: Path, m: dict) -> bool:
    if Path(stack_dir).name in keep_stacks():
        return True
    pid = m.get("party_id")
    return pid is not None and int(pid) in keep_parties()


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


FRAMES_CLEARED = ("This session's raw frames were deleted 1 day after it ended. The masters are kept and can "
                  "still be downloaded, but it can't be re-stacked or re-calibrated.")  # == StackSession's


def frames_cleared(m: dict) -> bool:
    return bool(m.get("raw_purged_at"))


def _purge_files(paths) -> tuple[int, int]:
    files = size = 0
    for f in paths:
        try:
            if not f.is_file():
                continue
            n = f.stat().st_size
            f.unlink()
            files += 1
            size += n
        except OSError:
            continue
    return files, size


def _calib_folders(root: Path):
    calib = root / "calib"
    return [rig for member in sorted(calib.iterdir()) if member.is_dir()
            for rig in sorted(member.iterdir()) if rig.is_dir()] if calib.exists() else []


def purge_stack_raws(stack_dir: Path, now: datetime | None = None) -> dict:
    """Delete one stack's raw lights, calibration raw frames and caches under the stack lock; keep every master.
    Returns {"files", "bytes", "lights", "calib_frames", "cache_files"}."""
    from .master_library import provenance
    from .session import StackSession
    s = StackSession(Path(stack_dir))
    root = s.root
    with s._locked():
        raw = root / "raw"
        lights = _purge_files(sorted(raw.glob("*.fits")) if raw.exists() else [])
        cal_paths = []
        for folder in _calib_folders(root):
            # the library matches masters by what they were built from: record it before the frames go
            prov = provenance(folder)
            if prov:
                tmp = folder / "provenance.json.tmp"
                tmp.write_text(json.dumps(prov, indent=1, default=str))
                os.replace(tmp, folder / "provenance.json")
            if (folder / "raw").exists():
                cal_paths += sorted(p for p in (folder / "raw").rglob("*") if p.suffix.lower() in (".fits", ".fit", ".fts"))
            cal_paths += sorted(folder.glob(".*.npy"))  # hidden master / hot-pixel caches (rebuilt on demand)
        calib = _purge_files(cal_paths)
        cache = root / "cache"
        cache_paths = sorted(p for p in cache.iterdir() if p.suffix in (".npy", ".npz")) if cache.exists() else []
        tmpd = root / "tmp"
        cache_paths += sorted(p for p in tmpd.rglob("*") if p.is_file()) if tmpd.exists() else []
        caches = _purge_files(cache_paths)
        for sub in s.m["subs"].values():
            if sub.get("raw") == "kept" or (sub.get("raw") is None and sub.get("status") == "accepted"):
                sub["raw"] = "purged"
        for rigs in (s.m.get("calibration") or {}).values():
            for info in rigs.values():
                info["frames_purged"] = True  # its masters stay; rebuilding from these frames is no longer possible
        s.m["raw_purged_at"] = (now or datetime.now(timezone.utc)).isoformat()
        out = {"files": lights[0] + calib[0] + caches[0], "bytes": lights[1] + calib[1] + caches[1],
               "lights": lights[0], "calib_frames": calib[0], "cache_files": caches[0]}
        s.m["raw_purged"] = out
        s._event("frames_cleared", files=out["files"], bytes=out["bytes"])
    return out


def _parse(ts) -> datetime | None:
    if not ts:
        return None
    try:
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def solo_end(m: dict) -> datetime | None:
    """A solo stack's session end: its last upload (a light or a calibration frame), else when it was created."""
    times = [_parse(s.get("received_at")) for s in (m.get("subs") or {}).values()]
    times += [_parse(i.get("updated_at")) for rigs in (m.get("calibration") or {}).values() for i in rigs.values()]
    times = [t for t in times if t]
    return max(times) if times else _parse(m.get("created_at"))


def _has_frames(d: Path) -> bool:
    if (d / "raw").exists() and any((d / "raw").glob("*.fits")):
        return True
    if (d / "cache").exists() and any(p.suffix in (".npy", ".npz") for p in (d / "cache").iterdir()):
        return True
    return any((f / "raw").exists() and any((f / "raw").rglob("*.fits")) for f in _calib_folders(d))


def sweep(db, stacks_root: Path, now: datetime | None = None) -> list[dict]:
    """Purge the frames of every party stack whose party ended more than RAW_KEEP_AFTER_END_HOURS ago, and of every
    solo stack whose last upload is that old. Stacks listed in RAW_KEEP_STACKS, or whose party is in
    RAW_KEEP_PARTIES, are never purged."""
    import os
    if os.environ.get("HOST_MODE") == "1":
        # Host mode keeps every frame until the person deletes it. No sweep, no automatic deletion.
        return []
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
        if m.get("raw_purged_at") or not _has_frames(d):
            continue
        if _kept(d, m):
            continue
        pid = m.get("party_id")
        if pid:
            party = db.get(Party, int(pid))
            if party is None or party.status != "closed" or not due(party.closed_at, now):
                continue
        elif not due(solo_end(m), now):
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
    solo = not m.get("party_id")
    at = purge_at(closed_at) if party_closed else (purge_at(solo_end(m)) if solo else None)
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
            "disk_low": bool((m.get("raw_guard") or {}).get("low")), "solo": solo,
            "frames_cleared": purged, "cleared": m.get("raw_purged") if purged else None,
            "can_recalibrate": not purged and kept > 0,
            "keep_after_end_hours": keep_after_end().total_seconds() / 3600}
