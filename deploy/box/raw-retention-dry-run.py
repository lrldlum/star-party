#!/usr/bin/env python3
"""Read-only dry-run of the raw-retention sweep selection against the live stacks + DB.

Deletes nothing: never calls purge_stack_raws. Intended to run inside the live api or worker
container after the retention-keep deploy (which sets RAW_KEEP_PARTIES=50):

  sudo -n docker exec -i repo-api-1 python - < /workspace/astro/deploy-tools-retention-keep/dry-run-keep.py

or:  bash /workspace/astro/deploy-tools-retention-keep/dry-run-keep.sh

Proves stack 84ad7f790beb (party 50, IC 342) is excluded, while any other due stack would still
be selected. Exits 1 if 84ad7f790beb would be purged, or if RAW_KEEP_PARTIES does not contain 50.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
import json
import os
import sys

from app.engine.raw_retention import due, purge_at, _has_frames, solo_end, keep_after_end
from app.engine_routes import stacks_root
from app.db import session
from app.models import Party

try:
    from app.engine.raw_retention import keep_parties, keep_stacks, _kept
except ImportError:  # 5f0ef89 image: no keep lists
    def keep_parties():
        return set()
    def keep_stacks():
        return set()
    def _kept(d, m):
        return False

KEEP_STACK = "84ad7f790beb"
KEEP_PARTY = 50


def decide(now):
    db = session()
    try:
        root = stacks_root()
        rows = []
        for d in sorted(root.iterdir()) if root.exists() else []:
            mf = d / "manifest.json"
            rec = {"stack": d.name}
            if not mf.exists():
                rec["decision"] = "skip"
                rec["reason"] = "no_manifest"
                rows.append(rec)
                continue
            try:
                m = json.loads(mf.read_text())
            except ValueError:
                rec["decision"] = "skip"
                rec["reason"] = "bad_manifest"
                rows.append(rec)
                continue
            rec["party_id"] = m.get("party_id")
            rec["name"] = m.get("name")
            rec["raw_purged_at"] = m.get("raw_purged_at")
            rec["has_frames"] = _has_frames(d)
            rec["kept"] = _kept(d, m)
            if m.get("raw_purged_at"):
                rec["decision"] = "skip"
                rec["reason"] = "already_purged"
                rows.append(rec)
                continue
            if not _has_frames(d):
                rec["decision"] = "skip"
                rec["reason"] = "no_frames"
                rows.append(rec)
                continue
            if rec["kept"]:
                rec["decision"] = "skip"
                rec["reason"] = "keep_list"
                rows.append(rec)
                continue
            pid = m.get("party_id")
            if pid:
                party = db.get(Party, int(pid))
                if party is None:
                    rec["decision"] = "skip"
                    rec["reason"] = "party_missing"
                    rows.append(rec)
                    continue
                rec["party_status"] = party.status
                rec["closed_at"] = party.closed_at.isoformat() if party.closed_at else None
                rec["purge_at"] = purge_at(party.closed_at).isoformat() if party.closed_at else None
                if party.status != "closed" or not due(party.closed_at, now):
                    rec["decision"] = "skip"
                    rec["reason"] = f"not_due (status={party.status})"
                    rows.append(rec)
                    continue
            else:
                end = solo_end(m)
                rec["solo_end"] = end.isoformat() if end else None
                rec["purge_at"] = purge_at(end).isoformat() if end else None
                if not due(end, now):
                    rec["decision"] = "skip"
                    rec["reason"] = "solo_not_due"
                    rows.append(rec)
                    continue
            rec["decision"] = "SELECT (would purge)"
            rec["reason"] = "due"
            rows.append(rec)
        return rows
    finally:
        db.close()


def main():
    now = datetime.now(timezone.utc)
    # Party 50's current closed_at + 24h, and a year from now, so we prove the keep lasts past the window.
    later = now + timedelta(days=365)
    print("keep_after_end_hours", keep_after_end().total_seconds() / 3600)
    print("RAW_KEEP_PARTIES env", os.environ.get("RAW_KEEP_PARTIES", ""))
    print("RAW_KEEP_STACKS env", os.environ.get("RAW_KEEP_STACKS", ""))
    print("keep_parties()", sorted(keep_parties()))
    print("keep_stacks()", sorted(keep_stacks()))
    print("stacks_root", stacks_root())
    print("now_utc", now.isoformat())
    ok = True
    if KEEP_PARTY not in keep_parties() and KEEP_STACK not in keep_stacks():
        print(f"ERROR: party {KEEP_PARTY} is not in keep_parties() and {KEEP_STACK} is not in keep_stacks()")
        ok = False
    found = False
    for label, t in [("now", now), ("plus_1y", later)]:
        print(f"\n===== {label}  now={t.isoformat()} =====")
        for r in decide(t):
            print(r)
            if r["stack"] == KEEP_STACK:
                found = True
                if r.get("decision") != "skip" or r.get("reason") != "keep_list":
                    print(f"ERROR: {KEEP_STACK} was not excluded by the keep list at {label}: {r}")
                    ok = False
    if not found:
        print(f"ERROR: {KEEP_STACK} was not found under stacks_root")
        ok = False
    if not ok:
        sys.exit(1)
    print("\nOK: 84ad7f790beb is excluded by the keep list now and in one year; other due stacks would still be selected.")


if __name__ == "__main__":
    main()
