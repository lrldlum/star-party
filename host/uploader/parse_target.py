"""Turn one pasted field into an UploadTarget.

Accepts an invite link (`http://192.168.1.20:8741/join?invite=spi_...` or the
quick-tunnel form) or `address token`.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit

from host.contracts.uploader import UploadTarget
from host.uploader.retry import MSG_BAD_LINK, MSG_PASTE

_TOKEN = re.compile(r"^spi_[A-Za-z0-9_-]{32}$")


class TargetParseError(ValueError):
    pass


def parse_target(text: str) -> UploadTarget:
    raw = (text or "").strip()
    if not raw:
        raise TargetParseError(MSG_PASTE)
    if "invite=" in raw:
        return _from_invite_url(raw.split()[0])
    parts = raw.split()
    if len(parts) == 2:
        return UploadTarget(_normalize_base(parts[0]), _check_token(parts[1]))
    if len(parts) == 1 and parts[0].startswith(("http://", "https://")):
        raise TargetParseError(MSG_PASTE)
    raise TargetParseError(MSG_PASTE)


def parse_address_and_token(address: str, token: str) -> UploadTarget:
    return UploadTarget(_normalize_base(address.strip()), _check_token(token.strip()))


def _from_invite_url(url: str) -> UploadTarget:
    base = _normalize_base(url)
    query = parse_qs(urlsplit(url.strip()).query)
    values = query.get("invite") or []
    if not values:
        raise TargetParseError(MSG_PASTE)
    return UploadTarget(base, _check_token(values[0]))


def _normalize_base(text: str) -> str:
    raw = text.strip()
    if not raw:
        raise TargetParseError(MSG_PASTE)
    if "://" not in raw:
        raw = "http://" + raw
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise TargetParseError(MSG_BAD_LINK)
    if parts.username or parts.password:
        raise TargetParseError(MSG_BAD_LINK)
    return f"{parts.scheme}://{parts.netloc}"


def _check_token(token: str) -> str:
    if not _TOKEN.fullmatch(token):
        raise TargetParseError(MSG_PASTE)
    return token
