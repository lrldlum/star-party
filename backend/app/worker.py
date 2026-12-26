"""Background worker: plate-solve uploads and restack targets."""

from __future__ import annotations

import logging
import time

from .db import init_db, session
from .pipeline.indexes import ensure_indexes
from .processing import claim_job, retain_old_subs, run_job
from .storage import ensure_bucket
from .config import get_settings

log = logging.getLogger("stacktogether.worker")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    from .engine import gpu
    log.info("stack backend: %s", gpu.startup_check())  # raises for STACK_BACKEND=cuda without a usable GPU
    init_db()
    ensure_bucket()
    ensure_indexes(settings.index_dir)
    log.info("worker ready, indexes in %s", settings.index_dir)
    last_retain = 0.0
    last_alerts = 0.0
    while True:
        db = session()
        try:
            job = claim_job(db)
            if job is not None:
                log.info("job %s %s", job.id, job.kind)
                run_job(db, job)
            else:
                time.sleep(0.4)
            now = time.time()
            if now - last_alerts > 60:
                try:
                    from .club_alerts import dispatch_club_alerts
                    sent = dispatch_club_alerts(db)
                    if sent["reminders"] or sent["stalls"]:
                        log.info("club alerts reminders=%s stalls=%s", sent["reminders"], sent["stalls"])
                except Exception:
                    log.exception("club alert sweep failed")
                last_alerts = now
            if now - last_retain > 600:
                removed = retain_old_subs(db)
                if removed:
                    log.info("retention removed %s raw subs", removed)
                try:  # raw light subs of party stacks: deleted 1 day after the party ends (plan step 12)
                    from .engine.raw_retention import sweep
                    from .engine_routes import stacks_root
                    for r in sweep(db, stacks_root()):
                        log.info("raw retention: stack %s (party %s) cleared %s files (raw lights, calibration frames, caches), %.1f MB",
                                 r["stack"], r["party_id"], r["files"], r["bytes"] / 1e6)
                except Exception:
                    log.exception("raw retention sweep failed")
                last_retain = now
        finally:
            db.close()


if __name__ == "__main__":
    main()
