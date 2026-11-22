"""QA e8cd59c server fixes: a cancelled/replaced copy job's streams and uploads are refused (409) and its half-sent
streams dropped (P1-A); upload_id kept up to 128 chars (P3)."""

from __future__ import annotations

from app import engine_routes
from engine_helpers import justin_rig, write_lights
from test_ingest_async import client  # noqa: F401  (fixture)
from test_stack_api import H


def _stack(client):  # noqa: F811
    return client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]


def test_cancelled_job_streams_get_409_and_are_dropped_other_jobs_unaffected(client, tmp_path):  # noqa: F811
    sid = _stack(client)
    a, b = write_lights(tmp_path / "l", justin_rig(), 2)
    data_a = a.read_bytes()
    start = lambda p, job: client.post(f"/api/stacks/{sid}/subs/stream", headers=H("justin"), json={  # noqa: E731
        "upload_id": "x" * 110 + p.name, "filename": p.name, "size": p.stat().st_size, "rig": "asiair", "job_id": job})
    r = start(a, "job-old")
    tok = r.json()["token"]
    url = f"/api/stacks/{sid}/subs/stream/{tok}"
    half = len(data_a) // 2
    assert client.put(url, content=data_a[:half], headers={**H("justin"), "Upload-Offset": "0"}).status_code == 200
    # Replace on the phone: the old job is cancelled on the server
    c = client.post(f"/api/stacks/{sid}/jobs/job-old/cancel", json={"reason": "replaced"}, headers=H("justin"))
    assert c.status_code == 200 and c.json()["streams_dropped"] == 1
    assert client.put(url, content=data_a[half:], headers={**H("justin"), "Upload-Offset": str(half)}).status_code in (404, 409)
    assert client.post(f"{url}/complete", headers=H("justin")).status_code in (404, 409)
    assert start(a, "job-old").status_code == 409
    with open(a, "rb") as fh:  # plain multipart from the old job too
        assert client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair", "job_id": "job-old"},
                           files={"file": (a.name, fh, "application/fits")}, headers=H("justin")).status_code == 409
    # the new job streams and lands normally; its upload_id is kept whole (128)
    r2 = start(b, "job-new")
    tok2 = r2.json()["token"]
    url2 = f"/api/stacks/{sid}/subs/stream/{tok2}"
    assert client.put(url2, content=b.read_bytes(), headers={**H("justin"), "Upload-Offset": "0"}).status_code == 200
    done = client.post(f"{url2}/complete", headers=H("justin"))
    assert done.status_code in (200, 202), done.text
    engine_routes.wait_ingest()
    subs = engine_routes._open(sid).m["subs"].values()
    assert [x["filename"] for x in subs] == [b.name]
    assert [x["upload_id"] for x in subs] == [("x" * 110 + b.name)[:128]]
    engine_routes.wait_integrations()


def test_cancel_is_per_member_and_validates_the_id(client):  # noqa: F811
    sid = _stack(client)
    assert client.post(f"/api/stacks/{sid}/jobs/bad id!/cancel", headers=H("justin")).status_code in (404, 422)
    assert client.post(f"/api/stacks/{sid}/jobs/job-1/cancel", headers=H("justin")).status_code == 200
    assert engine_routes._job_cancelled(sid, "justin", "job-1") or any(
        engine_routes._job_cancelled(sid, k, "job-1") for k in ("1", "justin"))
    assert not engine_routes._job_cancelled(sid, "someone-else", "job-1")
