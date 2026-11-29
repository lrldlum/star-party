"""In-process FrameSink. Hands a PulledFrame to the same path as upload_sub."""

from __future__ import annotations

import time
from typing import Optional

from host.contracts.types import PulledFrame, SinkRejected, SinkRetryable, SinkStatus

_RETRY = {429, 500, 502, 503, 507}


class LocalIngest:
    def __init__(self, stack_id: str, member: dict, upload=None) -> None:
        self.stack_id = stack_id
        self.member = member
        self._upload = upload or _engine_upload
        self._status = SinkStatus()
        self._seen: set[str] = set()
        self._running = False

    def start(self) -> None:
        self._running = True

    def stop(self) -> None:
        self._running = False

    def status(self) -> SinkStatus:
        return self._status

    def accept(self, frame: PulledFrame) -> None:
        if frame.sha256 in self._seen:
            return
        self._status.uploading = 1
        self._status.bytes_total_current = frame.size
        try:
            self._upload(self.stack_id, self.member, frame)
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            detail = str(getattr(exc, "detail", exc))
            self._status.uploading = 0
            self._status.failed += 1
            self._status.last_error = detail
            if status in _RETRY or status is None and _retryable_text(detail):
                retry = 60.0 if status == 507 else None
                header = getattr(exc, "headers", None) or {}
                if header.get("Retry-After"):
                    try:
                        retry = float(header["Retry-After"])
                    except (TypeError, ValueError):
                        pass
                raise SinkRetryable(detail, retry_after_s=retry) from exc
            raise SinkRejected(detail) from exc
        self._seen.add(frame.sha256)
        self._status.uploading = 0
        self._status.uploaded += 1
        self._status.bytes_sent_current = frame.size
        self._status.last_ok_at = time.time()
        self._status.last_error = None


def _retryable_text(detail: str) -> bool:
    text = detail.lower()
    return "disk is full" in text or "try again" in text


def _engine_upload(stack_id: str, member: dict, frame: PulledFrame) -> None:
    from fastapi import UploadFile

    from app.engine_routes import upload_sub

    with open(frame.local_path, "rb") as handle:
        upload_sub(
            stack_id,
            file=UploadFile(file=handle, filename=frame.name),
            rig=frame.rig or "default",
            rig_id=None,
            frame_type=frame.frame_type,
            upload_id=frame.sha256,
            job_id=None,
            who=member,
        )
