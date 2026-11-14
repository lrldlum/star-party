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
    init_db()
    ensure_bucket()
    ensure_indexes(settings.index_dir)
    log.info("worker ready, indexes in %s", settings.index_dir)
    last_retain = 0.0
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
            if now - last_retain > 600:
                removed = retain_old_subs(db)
                if removed:
                    log.info("retention removed %s raw subs", removed)
                last_retain = now
        finally:
            db.close()


if __name__ == "__main__":
    main()
