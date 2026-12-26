"""Retry classification and backoff, ported from mobile/src/asiair/uploadQueue.ts.

`classify_upload_error` and `parse_retry_after` follow that file. The sentences
shown to a guest are plain words for a computer, not the phone copy.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable, Optional

MSG_INVITE_DEAD = "This invite is no longer valid. Ask the host for a new link."
MSG_UNKNOWN_INVITE = "Unknown invite"
MSG_ACCESS_ENDED = "The host ended your access"
MSG_DISK_FULL = "The host's disk is full. Ask the host to free space."
MSG_TOO_BIG = "The host rejected this frame because it is too big."
MSG_NOT_FITS = "The host rejected this frame because it is not a FITS, XISF, or 16-bit TIFF light."
MSG_BUSY = "The host is busy. Retrying."
MSG_UNREACHABLE = "The host did not answer. Retrying."
MSG_OFFLINE = "No connection to the host. Uploads resume when the link is back."
MSG_NETWORK = "Network error reaching the host. Retrying."
MSG_TIMEOUT = "The upload timed out. Retrying."
MSG_TLS = "The secure connection to the host failed. Retrying."
MSG_PASTE = "Paste the invite link from the host, or the host address and the invite token."
MSG_BAD_LINK = "That address is not a Star Party host link."
MSG_REJECTED = "The host rejected this frame."
MSG_ASIAIR_MISSING = "ASIAIR connect is not ready in this build yet."

_BASE_DELAY_S = 2.0
_MAX_DELAY_S = 30.0
_RETRY_AFTER_CAP_S = 600.0


@dataclass(frozen=True)
class ClassifiedUploadError:
    kind: str
    message: str
    retry: bool
    raw: str


def classify_upload_error(exc: BaseException, online: Optional[bool] = None) -> ClassifiedUploadError:
    """Port of uploadQueue.ts `classifyUploadError` (kinds and retry bit)."""
    raw = str(exc) if exc is not None else "unknown error"
    folded = raw.lower()

    def out(kind: str, message: str, retry: bool = True) -> ClassifiedUploadError:
        return ClassifiedUploadError(kind, message, retry, raw)

    if re.search(r"cancel|abort", folded):
        return out("cancelled", "Upload cancelled")
    if "stalled" in folded:
        return out("stalled", f"Upload stalled ({raw}); retrying")
    if re.search(r"timeout|timed out|took too long", folded):
        return out("timeout", MSG_TIMEOUT)
    if re.search(r"ssl|tls|certificate", folded):
        return out("tls", MSG_TLS)
    if re.search(r"network|fetch failed|failed to fetch|request failed|err_|econn|enotfound|host|offline|internet|refused|unreachable|reset", folded):
        if online is False:
            return out("offline", MSG_OFFLINE)
        if online is True:
            return out("server_unreachable", MSG_UNREACHABLE)
        return out("network", MSG_NETWORK)
    return out("unknown", f"Upload failed ({raw}); retrying")


def classify_http_status(status: int, detail: object = None) -> ClassifiedUploadError:
    """Port of uploadQueue.ts `classifyHttpStatus` for 408 / 429 / 5xx."""
    text = ""
    if detail:
        text = str(detail)[:120]
    raw = f"HTTP {status}" + (f": {text}" if text else "")
    if status == 429:
        return ClassifiedUploadError("server_unreachable", MSG_BUSY, True, raw)
    if status == 408:
        return ClassifiedUploadError("timeout", MSG_TIMEOUT, True, raw)
    if status == 507:
        return ClassifiedUploadError("server_unreachable", MSG_DISK_FULL, True, raw)
    return ClassifiedUploadError("server_unreachable", MSG_UNREACHABLE, True, raw)


def parse_retry_after(value: Optional[str], now: Optional[float] = None) -> Optional[float]:
    """Retry-After (seconds or an HTTP date), in seconds, capped at 10 minutes.

    Returns None when the header is absent or not a delay we can read.
    """
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return min(_RETRY_AFTER_CAP_S, float(text))
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    current = datetime.fromtimestamp(now if now is not None else datetime.now(timezone.utc).timestamp(), timezone.utc)
    return min(_RETRY_AFTER_CAP_S, max(0.0, (parsed - current).total_seconds()))


def backoff_seconds(attempts: int, random: Optional[Callable[[], float]] = None) -> float:
    """Exponential backoff with 0.75-1.25x jitter. `attempts` is 1 on the first failure."""
    roll = random() if random is not None else __import__("random").random()
    growth = min(_MAX_DELAY_S, _BASE_DELAY_S * 2 ** max(0, attempts - 1))
    return growth * (0.75 + 0.5 * roll)


def guest_message_for_transport(kind: str) -> str:
    if kind == "timeout":
        return MSG_TIMEOUT
    if kind == "tls":
        return MSG_TLS
    if kind == "offline":
        return MSG_OFFLINE
    if kind == "server_unreachable":
        return MSG_UNREACHABLE
    return MSG_NETWORK
