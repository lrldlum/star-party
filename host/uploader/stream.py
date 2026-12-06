"""Stream one frame with the host API in DESIGN.md 3.6.

POST /api/stacks/{id}/subs/stream, PUT 4 MiB chunks with Upload-Offset, POST complete.
A 409 `{"offset": n}` continues from n. `restart: true` is sent only when the
server says its stored size disagrees with this file.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote

from host.uploader.retry import (
    MSG_DISK_FULL,
    MSG_NOT_FITS,
    MSG_REJECTED,
    MSG_TOO_BIG,
    classify_http_status,
    guest_message_for_transport,
    parse_retry_after,
)
from host.uploader.transport import TransportError, http_exchange

CHUNK_BYTES = 4 * 1024 * 1024


@dataclass
class StreamOutcome:
    kind: str
    message: str = ""
    retry_after_s: Optional[float] = None
    body_bytes_sent: int = 0
    failed_body_bytes: int = 0
    resume_offset: Optional[int] = None
    restart_flags: list[bool] = field(default_factory=list)


ProgressFn = Callable[[int, int], None]


def upload_stream(
    *,
    base_url: str,
    device_token: str,
    stack_id: str,
    upload_id: str,
    filename: str,
    frame_type: str,
    rig: str,
    path: Path,
    size: int,
    timeout: float,
    on_progress: Optional[ProgressFn] = None,
) -> StreamOutcome:
    """Upload `path`. Network failures come back as kind='retry' (the queue probes and resumes)."""
    if not _safe_id(stack_id):
        return StreamOutcome("rejected", MSG_REJECTED)
    auth = {"Authorization": f"Bearer {device_token}"}
    sent = 0
    failed = 0
    flags: list[bool] = []
    restart = False
    start_payload: dict = {}
    for _round in range(2):
        flags.append(restart)
        try:
            result = http_exchange(
                base_url,
                "POST",
                f"/api/stacks/{quote(stack_id)}/subs/stream",
                headers={**auth, "Content-Type": "application/json"},
                body=_start_body(upload_id, filename, size, rig, frame_type, restart),
                timeout=timeout,
            )
        except TransportError as exc:
            return _retry(exc, sent + exc.body_bytes_sent, failed + exc.body_bytes_sent, flags, None)
        sent += result.body_bytes_sent
        payload = result.json()
        decision = _decide(result.status, result.headers, payload, size)
        if decision.kind == "disagree" and not restart:
            restart = True
            continue
        if decision.kind != "ok":
            decision.body_bytes_sent = sent
            decision.failed_body_bytes = failed
            decision.restart_flags = flags
            return decision
        start_payload = payload
        offset = int(payload.get("offset") or 0)
        if offset > size and not restart:
            restart = True
            continue
        break
    else:
        return StreamOutcome("retry", guest_message_for_transport("network"), body_bytes_sent=sent, restart_flags=flags)

    token = str(start_payload.get("token") or "")
    offset = int(start_payload.get("offset") or 0)
    if not token:
        return StreamOutcome("retry", guest_message_for_transport("network"), body_bytes_sent=sent, restart_flags=flags)
    if offset > size:
        return StreamOutcome("rejected", MSG_REJECTED, body_bytes_sent=sent, restart_flags=flags)
    resume_at = offset if offset > 0 else None
    if on_progress is not None:
        on_progress(offset, size)

    while offset < size:
        with open(path, "rb") as handle:
            handle.seek(offset)
            chunk = handle.read(min(CHUNK_BYTES, size - offset))
        if not chunk:
            return StreamOutcome("rejected", "The frame is shorter than expected. It was not sent.", body_bytes_sent=sent, restart_flags=flags)
        try:
            result = http_exchange(
                base_url,
                "PUT",
                f"/api/stacks/{quote(stack_id)}/subs/stream/{quote(token)}",
                headers={**auth, "Content-Type": "application/octet-stream", "Upload-Offset": str(offset)},
                body=chunk,
                timeout=timeout,
            )
        except TransportError as exc:
            failed += exc.body_bytes_sent
            return _retry(exc, sent + exc.body_bytes_sent, failed, flags, resume_at if resume_at is not None else offset)
        sent += result.body_bytes_sent
        payload = result.json()
        if result.status == 409 and "offset" in payload:
            offset = int(payload["offset"])
            if resume_at is None and offset > 0:
                resume_at = offset
            if on_progress is not None:
                on_progress(min(offset, size), size)
            continue
        decision = _decide(result.status, result.headers, payload, size)
        if decision.kind != "ok":
            decision.body_bytes_sent = sent
            decision.failed_body_bytes = failed
            decision.restart_flags = flags
            decision.resume_offset = resume_at
            return decision
        offset = int(payload.get("offset", offset + len(chunk)))
        if on_progress is not None:
            on_progress(min(offset, size), size)

    try:
        result = http_exchange(
            base_url,
            "POST",
            f"/api/stacks/{quote(stack_id)}/subs/stream/{quote(token)}/complete",
            headers=auth,
            body=b"",
            timeout=timeout,
        )
    except TransportError as exc:
        return _retry(exc, sent, failed, flags, resume_at)
    sent += result.body_bytes_sent
    payload = result.json()
    if 200 <= result.status < 300:
        return StreamOutcome("done", "", body_bytes_sent=sent, failed_body_bytes=failed, resume_offset=resume_at, restart_flags=flags)
    if result.status == 409:
        return StreamOutcome(
            "retry",
            guest_message_for_transport("network"),
            body_bytes_sent=sent,
            failed_body_bytes=failed,
            resume_offset=resume_at,
            restart_flags=flags,
        )
    decision = _decide(result.status, result.headers, payload, size)
    decision.body_bytes_sent = sent
    decision.failed_body_bytes = failed
    decision.restart_flags = flags
    decision.resume_offset = resume_at
    return decision


def probe_health(base_url: str, timeout: float) -> tuple[bool, Optional[float]]:
    """GET /host/api/health. Returns (ok, retry_after_s from a 429/503 probe)."""
    try:
        result = http_exchange(base_url, "GET", "/host/api/health", timeout=timeout)
    except TransportError:
        return False, None
    if result.status == 200:
        return True, None
    retry_after = parse_retry_after(result.headers.get("retry-after"))
    return False, retry_after


def _start_body(upload_id: str, filename: str, size: int, rig: str, frame_type: str, restart: bool) -> bytes:
    import json
    return json.dumps({
        "upload_id": upload_id,
        "filename": filename,
        "size": size,
        "rig": rig or "default",
        "frame_type": frame_type or "light",
        "restart": restart,
    }).encode("utf-8")


def _decide(status: int, headers: dict[str, str], payload: dict, size: int) -> StreamOutcome:
    retry_after = parse_retry_after(headers.get("retry-after"))
    if status == 401:
        from host.uploader.retry import MSG_ACCESS_ENDED
        return StreamOutcome("halt", MSG_ACCESS_ENDED)
    if status == 410:
        from host.uploader.retry import MSG_INVITE_DEAD
        return StreamOutcome("halt", MSG_INVITE_DEAD)
    if status in (413, 415):
        return StreamOutcome("rejected", MSG_TOO_BIG if status == 413 else MSG_NOT_FITS)
    if status == 507:
        return StreamOutcome("disk_full", MSG_DISK_FULL, 60.0)
    if status == 409 and "stored_size" in payload and int(payload["stored_size"]) != size:
        return StreamOutcome("disagree")
    if 200 <= status < 300:
        return StreamOutcome("ok")
    if status in (408, 429) or status >= 500:
        classified = classify_http_status(status, payload.get("detail"))
        return StreamOutcome("retry", classified.message, retry_after)
    if status == 409:
        return StreamOutcome("retry", guest_message_for_transport("network"), retry_after)
    return StreamOutcome("rejected", MSG_REJECTED)


def _retry(exc: TransportError, sent: int, failed: int, flags: list[bool], resume_offset: Optional[int]) -> StreamOutcome:
    import re
    from host.uploader.retry import MSG_OFFLINE, MSG_TIMEOUT, classify_upload_error
    classified = classify_upload_error(exc, online=True)
    reset_after_send = sent > 0 and re.search(r"reset|broken pipe|connection aborted", str(exc).lower())
    if classified.kind == "timeout" or reset_after_send:
        message = MSG_TIMEOUT
    elif classified.kind == "tls":
        message = guest_message_for_transport("tls")
    elif sent == 0:
        message = MSG_OFFLINE
    else:
        message = classified.message
    return StreamOutcome(
        "retry",
        message,
        body_bytes_sent=sent,
        failed_body_bytes=failed,
        resume_offset=resume_offset,
        restart_flags=flags,
    )


def _safe_id(stack_id: str) -> bool:
    import re
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{1,128}", stack_id or ""))
