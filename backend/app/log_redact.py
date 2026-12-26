"""Redact login tokens from process logs, especially uvicorn access lines."""

from __future__ import annotations

import logging
import re

_TOKEN_QS = re.compile(r"([?&]token=)[^&\s\"'\\]+", re.IGNORECASE)
_BEARER = re.compile(r"(Bearer\s+)\S+", re.IGNORECASE)
_JWT = re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
_SPECTATOR = re.compile(r"(/(?:watch|spectate|api/spectate)/)[A-Za-z0-9_-]+", re.IGNORECASE)


def redact(text: str) -> str:
    text = _TOKEN_QS.sub(r"\1[redacted]", text)
    text = _BEARER.sub(r"\1[redacted]", text)
    text = _SPECTATOR.sub(r"\1[redacted]", text)
    return _JWT.sub("[redacted]", text)


def _redact_value(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, tuple):
        return tuple(_redact_value(item) for item in value)
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _redact_value(item) for key, item in value.items()}
    return value


class RedactSecretsFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str) and record.args and redact(record.msg) != record.msg:
            # The template itself matches (e.g. "?token=%s"): redacting it alone would eat the "%s", and the
            # mismatch made logging print the raw, unredacted args in its "Logging error" dump. Format, then redact.
            try:
                record.msg, record.args = redact(record.getMessage()), None
                return True
            except Exception:
                pass
        # Usual case: redact args one by one, keeping them a tuple (uvicorn's access formatter unpacks them).
        if record.args:
            record.args = _redact_value(record.args)
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        return True


def install_log_redaction() -> None:
    filt = RedactSecretsFilter()
    for name in (None, "uvicorn", "uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(name)
        if not any(isinstance(existing, RedactSecretsFilter) for existing in logger.filters):
            logger.addFilter(filt)


def configure_app_logging() -> None:
    """Give the app's "stacktogether.*" loggers a handler (QA mem-fixes P3-4: memory deferrals, engine warnings and
    worker messages were dropped at the default WARNING/last-resort level). Idempotent; LOG_LEVEL (default INFO)
    sets the level. The handler carries the secret-redaction filter, because logger filters do not apply to
    records propagated from child loggers."""
    import os
    import sys

    app_log = logging.getLogger("stacktogether")
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    app_log.setLevel(getattr(logging, level, logging.INFO))
    for existing in app_log.handlers:
        if getattr(existing, "_stacktogether", False):
            # Capture and desktop launchers can replace stderr after import.
            # setStream flushes the old stream, which may already be closed.
            stream = getattr(existing, "stream", None)
            if stream is not sys.stderr or getattr(stream, "closed", False):
                existing.acquire()
                try:
                    existing.stream = sys.stderr
                finally:
                    existing.release()
            return
    h = logging.StreamHandler(sys.stderr)
    h._stacktogether = True
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    h.addFilter(RedactSecretsFilter())
    app_log.addHandler(h)
    app_log.propagate = False  # one copy per record even if something configures the root logger too
