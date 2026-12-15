"""A host restart on US Eastern must not move the party start later by the UTC offset.

The database stores naive UTC. Reading it as local time made 03:38Z look like 08:38Z,
and the ASIAIR puller then dropped every real frame taken in between.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def test_party_start_survives_a_restart_in_us_eastern(tmp_path: Path):
    root = tmp_path / "home"
    data = root / "data"
    (data / "db").mkdir(parents=True)
    (data / "stacks").mkdir()
    script = root / "reload_party.py"
    script.write_text(_CHILD, encoding="utf-8")
    env = os.environ.copy()
    env.update(
        {
            "TZ": "America/New_York",
            "HOST_MODE": "1",
            "JWT_SECRET": "unit-test-secret-not-the-default",
            "DATABASE_URL": "sqlite:///" + str((data / "db" / "host.sqlite").resolve()),
            "DATA_DIR": str(data.resolve()),
            "STACKS_DIR": str((data / "stacks").resolve()),
            "STORAGE_BACKEND": "local",
            "STACK_BACKEND": "cpu",
            "STACK_FAKE_CUPY": "1",
            "STARPARTY_PLATFORM": "fake",
            "PYTHONPATH": os.pathsep.join([str(REPO), str(REPO / "backend"), env.get("PYTHONPATH", "")]),
            "STARPARTY_TZ_ROOT": str(root),
        }
    )
    run = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(REPO),
        env=env,
        text=True,
        capture_output=True,
        timeout=120,
    )
    assert run.returncode == 0, run.stdout + "\n" + run.stderr
    report = json.loads(run.stdout.strip().splitlines()[-1])
    assert report["shifted"] is True
    assert report["reloaded"] == report["expected"]
    assert report["pulled"] == [report["after"]]
    assert report["idle_closed"] is True
    assert report["purge_hours"] == 24


_CHILD = textwrap.dedent(
    '''
    import json
    import os
    import time
    from datetime import datetime, timedelta, timezone
    from pathlib import Path

    time.tzset()
    root = Path(os.environ["STARPARTY_TZ_ROOT"])
    naive = datetime(2026, 12, 15, 3, 38, 0)
    expected = naive.replace(tzinfo=timezone.utc).timestamp()
    shifted = naive.timestamp() != expected

    from app.config import get_settings
    get_settings.cache_clear()
    from sqlalchemy import text

    from app.db import init_db, session
    from app.engine.raw_retention import purge_at
    from app.models import Party
    from app.party_logic import IDLE_END_HOURS, auto_end_if_idle, last_activity
    from host.asiair import create_source
    from host.asiair.discovery import ASIAIR_GATEWAY
    from host.asiair.share import DirShare
    from host.asiair.tests.support import FAST, FakeClock, FakePlatform, FakeTransport, HostBox, MemorySink, wait_until, write_fits
    from host.core.app import _party_epoch
    from host.core.invite_store import SqliteInviteStore

    init_db()
    store = SqliteInviteStore()
    created = store.ensure_party("Orion night", "M42")
    db = session()
    try:
        db.execute(text("UPDATE parties SET created_at = '2026-12-15 03:38:00' WHERE id = :id"), {"id": created["id"]})
        db.commit()
        db.expire_all()
        party = db.get(Party, created["id"])
        stored = party.created_at
        activity = last_activity(party, {})
        purge = purge_at(naive)
    finally:
        db.close()

    reloaded = store.latest_open_party()["created_at"]
    via_puller = _party_epoch(stored)
    assert reloaded == expected, (reloaded, expected, stored)
    assert via_puller == expected
    assert abs(activity.timestamp() - expected) < 1
    assert abs((purge - naive.replace(tzinfo=timezone.utc)).total_seconds() - 24 * 3600) < 1

    def name_at(epoch):
        wall = datetime.fromtimestamp(epoch)
        return f"Light_M42_60.0s_Bin1_2600MC_gain100_{wall:%Y%m%d-%H%M%S}_0.0deg_-10.0C_0001.fit"

    share = root / "emmc"
    after_name = name_at(expected + 120)
    before_name = name_at(expected - 3600).replace("_0001.fit", "_0002.fit")
    write_fits(share / "Autorun/Light/M42" / after_name, image_type="Light", naxis1=8, naxis2=8, pattern=1)
    write_fits(share / "Autorun/Light/M42" / before_name, image_type="Light", naxis1=8, naxis2=8, pattern=2)
    source = create_source(
        dict(FAST),
        FakePlatform(ssid="ASIAIR_TEST"),
        root / "data",
        root,
        transport=FakeTransport({ASIAIR_GATEWAY: HostBox({"EMMC Images": DirShare(share)})}),
        clock=FakeClock(),
    )
    source.set_import(drive="onboard", folder=None, target="M42", party_start=reloaded)
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) >= 1, timeout=15, detail="frame after the party start was not pulled")
        names = sorted(frame.name for frame in sink.frames)
    finally:
        source.stop()
    assert names == [after_name], names

    db = session()
    try:
        party = db.get(Party, created["id"])
        now = datetime.fromtimestamp(expected, tz=timezone.utc) + timedelta(hours=IDLE_END_HOURS, minutes=1)
        closed = auto_end_if_idle(db, party, {}, now)
    finally:
        db.close()

    print(json.dumps({
        "shifted": shifted,
        "expected": expected,
        "reloaded": reloaded,
        "after": after_name,
        "pulled": names,
        "idle_closed": closed,
        "purge_hours": 24,
    }))
    '''
)
