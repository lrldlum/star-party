"""Access-log redaction must never leave a raw JWT or Bearer token in the record."""

import logging

from app.log_redact import RedactSecretsFilter, redact


def test_redact_query_token_and_bearer():
    sample = 'GET /ws/parties/3?token=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.aaa.bbb HTTP/1.1'
    out = redact(sample)
    assert "token=[redacted]" in out
    assert "eyJ" not in out
    assert "aaa.bbb" not in out
    bearer = redact("Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.aaa.bbb")
    assert "Bearer [redacted]" in bearer
    assert "eyJ" not in bearer
    watch = redact("GET /watch/sps_abcdefghijklmnopqrstuvwxyz123456 HTTP/1.1")
    assert "sps_abcdefghijklmnopqrstuvwxyz123456" not in watch
    assert "/watch/[redacted]" in watch


def test_access_filter_redacts_logger_args():
    filt = RedactSecretsFilter()
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname="",
        lineno=0,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1", "GET", "/ws/parties/3?token=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.aaa.bbb", "1.1", 101),
        exc_info=None,
    )
    assert filt.filter(record) is True
    rendered = record.getMessage()
    assert "token=[redacted]" in rendered
    assert "eyJ" not in rendered
    assert "aaa.bbb" not in rendered
