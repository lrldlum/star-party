"""Link and login failures. Nothing here touches a share."""

from __future__ import annotations

import errno

from smbprotocol.exceptions import SMBAuthenticationError, SMBConnectionClosed, SMBException
from smbprotocol.header import NtStatus


class SmbLinkError(OSError):
    """The ASIAIR connection dropped or timed out. Safe to retry."""


class SmbTimeoutError(SmbLinkError):
    """A read made no progress. The caller may use a smaller chunk."""


class SmbLoginError(OSError):
    """Guest SMB login was refused."""


class Stopped(Exception):
    """stop() was requested."""


_MISSING = {
    NtStatus.STATUS_OBJECT_NAME_NOT_FOUND,
    NtStatus.STATUS_OBJECT_PATH_NOT_FOUND,
    NtStatus.STATUS_OBJECT_PATH_INVALID,
    NtStatus.STATUS_OBJECT_NAME_INVALID,
    NtStatus.STATUS_NO_SUCH_FILE,
    NtStatus.STATUS_BAD_NETWORK_NAME,
    NtStatus.STATUS_NOT_FOUND,
    NtStatus.STATUS_NOT_A_DIRECTORY,
}

_LINK_ERRNO = {
    errno.ETIMEDOUT,
    errno.ECONNRESET,
    errno.EPIPE,
    errno.EHOSTUNREACH,
    errno.ENETUNREACH,
    errno.ECONNREFUSED,
    errno.ECONNABORTED,
    errno.ENETDOWN,
    errno.EHOSTDOWN,
}


def is_missing(exc: BaseException) -> bool:
    nt = getattr(exc, "ntstatus", None)
    if nt in _MISSING:
        return True
    if isinstance(exc, FileNotFoundError):
        return True
    return getattr(exc, "errno", None) == errno.ENOENT


def as_link(exc: BaseException) -> SmbLinkError | None:
    """Return a link error when `exc` means the session died. Otherwise None."""
    if isinstance(exc, SmbLinkError):
        return exc
    if isinstance(exc, SmbLoginError):
        return None
    if is_missing(exc):
        return None
    if isinstance(exc, SMBAuthenticationError):
        return None
    if isinstance(exc, TimeoutError):
        return SmbTimeoutError("SMB read timed out")
    if isinstance(exc, (SMBConnectionClosed, ConnectionError, BrokenPipeError)):
        return SmbLinkError("Lost the connection to the ASIAIR")
    err = getattr(exc, "errno", None)
    if err in _LINK_ERRNO:
        return SmbLinkError("Lost the connection to the ASIAIR")
    if isinstance(exc, SMBException):
        return SmbLinkError("Lost the connection to the ASIAIR")
    if isinstance(exc, OSError) and err in (None, 0):
        # smbclient maps an unknown NT status to errno 0. A dropped share looks like that;
        # a normal path error has ENOENT and was handled above.
        nt = getattr(exc, "ntstatus", None)
        if nt not in (None, NtStatus.STATUS_SUCCESS) and nt not in _MISSING:
            return SmbLinkError("Lost the connection to the ASIAIR")
    return None


def raise_translated(exc: BaseException) -> None:
    """Re-raise `exc` as FileNotFoundError, SmbLoginError, or SmbLinkError."""
    if isinstance(exc, (SmbLinkError, SmbLoginError, FileNotFoundError, Stopped)):
        raise exc
    if isinstance(exc, SMBAuthenticationError) or getattr(exc, "ntstatus", None) == NtStatus.STATUS_LOGON_FAILURE:
        raise SmbLoginError("SMB login failed") from exc
    if is_missing(exc):
        raise FileNotFoundError(getattr(exc, "filename", "") or "missing") from exc
    link = as_link(exc)
    if link is not None:
        raise link from exc
    if isinstance(exc, OSError) and getattr(exc, "errno", None) in (errno.EACCES, errno.EPERM):
        raise SmbLoginError("SMB login failed") from exc
    raise SmbLinkError("Lost the connection to the ASIAIR") from exc
