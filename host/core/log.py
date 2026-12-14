"""Redacting log file under <root>/logs/host.log. 5 files x 5 MB."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_TOKEN = re.compile(r"spi_[A-Za-z0-9_-]{8,}|#key=\S+|Bearer\s+\S+", re.IGNORECASE)


class RedactFilter(logging.Filter):
    def __init__(self, secrets: list[str]) -> None:
        super().__init__()
        self._secrets = [item for item in secrets if item]

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        for secret in self._secrets:
            if secret in message:
                message = message.replace(secret, "[redacted]")
        message = _TOKEN.sub("[redacted]", message)
        record.msg = message
        record.args = ()
        return True


def configure_host_log(logs_dir: Path, secrets: list[str]) -> logging.Logger:
    logs_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("starparty.host")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    logger.propagate = False
    handler = RotatingFileHandler(
        logs_dir / "host.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    handler.addFilter(RedactFilter(secrets))
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(handler)
    # The ASIAIR puller logs as host.asiair. One file handler on "host" is what
    # actually shows up in host.log; the puller used to leave that file almost empty.
    host_log = logging.getLogger("host")
    host_log.setLevel(logging.INFO)
    if handler not in host_log.handlers:
        host_log.addHandler(handler)
    host_log.propagate = False
    return logger
