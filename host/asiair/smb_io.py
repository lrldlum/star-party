"""The only module that calls smbclient.

Guest logon is register_session. File operations are scandir and open_file(mode="rb").
smbclient.stat is not used: its compound query resets the impacket test server, and the
directory listing already carries size and mtime.
"""

from __future__ import annotations

from concurrent.futures import Future
import logging
import socket
import threading

import smbclient
from smbprotocol.exceptions import SMBAuthenticationError
from smbprotocol.header import NtStatus

from host.asiair.errors import SmbLinkError, SmbLoginError, SmbTimeoutError, is_missing, raise_translated
from host.asiair.share import DirEnt, ShareStat, safe_relative

log = logging.getLogger("host.asiair")

# A 1 MiB read that never returns used to sit until smbprotocol's 10 minute echo.
# On the TUF a 52 MB sub stopped at exactly 6 MiB (six 1 MiB reads) and a direct
# read was still waiting after 15 minutes, while a directory listing took 1.3 s.
READ_STALL_S = 12.0
CLOSE_S = 0.5
SESSION_S = 12.0


def bounded(call, seconds, operation):
    """Never wait for an SMB worker after its deadline, including at shutdown."""
    result = Future()

    def run():
        try:
            result.set_result(call())
        except BaseException as exc:
            result.set_exception(exc)

    worker = threading.Thread(target=run, name="asiair-" + operation, daemon=True)
    worker.start()
    worker.join(seconds)
    if not result.done():
        raise SmbTimeoutError(f"ASIAIR {operation} timed out")
    return result.result()


def close_bounded(close):
    try:
        bounded(close, CLOSE_S, "close")
    except Exception as exc:
        log.warning("ASIAIR close failed (%s)", type(exc).__name__)


def _unc(host: str, share: str, path: str) -> str:
    rel = safe_relative(path).replace("/", "\\")
    root = f"\\\\{host}\\{share}"
    return root if not rel else root + "\\" + rel


def drop_smb_cache(host: str | None, port: int, cache: dict | None = None) -> None:
    """Forget a dead session. An RST leaves the pool pointing at a closed socket."""
    delete = getattr(smbclient, "delete_session", None)
    if delete is not None and host:
        try:
            delete(host, port=port, connection_cache=cache, timeout=CLOSE_S)
        except Exception as exc:
            log.warning("SMB session drop failed: %s", exc)
    reset = getattr(smbclient, "reset_connection_cache", None)
    if reset is None:
        return
    try:
        reset(fail_on_error=False)
    except TypeError:
        try:
            reset()
        except Exception as exc:
            log.warning("SMB cache reset failed: %s", exc)
    except Exception as exc:
        log.warning("SMB cache reset failed: %s", exc)


def guest_login_options(*, require_secure_negotiate: bool = False) -> dict:
    """Guest has no signing key. Secure negotiate stays off unless a caller turns it on."""
    return {
        "username": "guest",
        "password": "",
        "require_signing": False,
        "auth_protocol": "ntlm",
        "require_secure_negotiate": bool(require_secure_negotiate),
    }


def apply_guest_negotiate(require_secure_negotiate: bool):
    """Turn the guest secure-negotiate option on or off for the next SMB call.

    smbclient 1.15+ stores this on the ClientConfig singleton and reads it again
    when a tree connects, which is after register_session returns. The supported
    call is ``ClientConfig(require_secure_negotiate=False)``. A test double that
    has no such parameter gets the flag on the class, which is what a later
    ``ClientConfig()`` reads. The previous value is returned so the caller can
    put it back after that call.
    """
    config_cls = getattr(smbclient, "ClientConfig", None)
    if not isinstance(config_cls, type):
        return None
    value = bool(require_secure_negotiate)
    try:
        previous = getattr(config_cls(), "require_secure_negotiate", True)
    except Exception:
        previous = getattr(config_cls, "require_secure_negotiate", True)
    try:
        config_cls(require_secure_negotiate=value)
    except TypeError:
        setattr(config_cls, "require_secure_negotiate", value)
    return previous


def restore_guest_negotiate(previous) -> None:
    if isinstance(previous, bool):
        apply_guest_negotiate(previous)


class SmbSession:
    """One guest session. Closing it drops the cached connection."""

    def __init__(self, host: str, port: int = 445) -> None:
        self.host = host
        self.port = port
        self._cache: dict = {}
        self._ready = False

    def kwargs(self) -> dict:
        return {
            "username": "guest",
            "password": "",
            "port": self.port,
            "require_signing": False,
            "auth_protocol": "ntlm",
            "connection_cache": self._cache,
            "connection_timeout": 8,
        }

    def _call_register(self, register, options: dict) -> None:
        base = {
            "username": options["username"],
            "password": options["password"],
            "port": self.port,
            "require_signing": options["require_signing"],
            "auth_protocol": options["auth_protocol"],
            "connection_cache": self._cache,
            "connection_timeout": 8,
        }
        try:
            register(self.host, require_secure_negotiate=options["require_secure_negotiate"], **base)
        except TypeError as exc:
            if "require_secure_negotiate" not in str(exc):
                raise
            register(self.host, **base)

    def _login(self) -> None:
        if self._ready:
            return
        options = guest_login_options(require_secure_negotiate=False)
        previous = apply_guest_negotiate(options["require_secure_negotiate"])
        register = getattr(smbclient, "register_session", None)
        try:
            if register is None:
                self._ready = True
                return
            try:
                bounded(lambda: self._call_register(register, options), SESSION_S, "login")
            except SMBAuthenticationError as exc:
                raise SmbLoginError("SMB login failed") from exc
            except Exception as exc:
                if getattr(exc, "ntstatus", None) == NtStatus.STATUS_LOGON_FAILURE:
                    raise SmbLoginError("SMB login failed") from exc
                link = exc
                try:
                    raise_translated(exc)
                except SmbLoginError:
                    raise
                except FileNotFoundError:
                    raise SmbLoginError("SMB login failed") from link
                except SmbLinkError:
                    raise
            self._ready = True
        finally:
            restore_guest_negotiate(previous)

    def close(self) -> None:
        cache = self._cache
        self._cache = {}
        self._ready = False

        def disconnect():
            # Do not send SMB LOGOFF or wait for a reply from a dead device.
            for conn in list(cache.values()):
                conn.disconnect(close=False, timeout=CLOSE_S)

        if cache:
            close_bounded(disconnect)

    def matching_shares(self, names: list[str]) -> list[str]:
        self._login()
        found: list[str] = []
        for name in names:
            try:
                SmbShare(self, name).scandir("")
            except SmbLoginError:
                raise
            except FileNotFoundError:
                continue
            except SmbLinkError:
                if found:
                    return found
                raise
            else:
                found.append(name)
        return found

    def open_share(self, name: str) -> "SmbShare":
        self._login()
        return SmbShare(self, name)


class SmbShare:
    def __init__(self, session: SmbSession, name: str) -> None:
        self._session = session
        self.name = name

    def _path(self, path: str) -> str:
        return _unc(self._session.host, self.name, path)

    def stat(self, path: str) -> ShareStat:
        rel = safe_relative(path)
        if not rel:
            self.scandir("")
            return ShareStat(size=0, mtime_ns=0, is_dir=True)
        parent, _, name = rel.rpartition("/")
        for entry in self.scandir(parent):
            if entry.name == name:
                return entry_to_stat(entry)
        raise FileNotFoundError(path)

    def scandir(self, path: str) -> list[DirEnt]:
        self._session._login()
        previous = apply_guest_negotiate(False)
        try:
            return bounded(lambda: self._list(path), SESSION_S, "listing")
        finally:
            restore_guest_negotiate(previous)

    def _list(self, path):
        try:
            handle = smbclient.scandir(self._path(path), **self._session.kwargs())
            out: list[DirEnt] = []
            try:
                for entry in handle:
                    out.append(_dirent(entry))
            finally:
                closer = getattr(handle, "close", None)
                if closer is not None:
                    closer()
            return out
        except (SmbLinkError, SmbLoginError, FileNotFoundError):
            raise
        except Exception as exc:
            raise_translated(exc)
            raise

    def open_rb(self, path: str):
        self._session._login()
        previous = apply_guest_negotiate(False)
        try:
            raw = bounded(lambda: smbclient.open_file(
                self._path(path),
                mode="rb",
                share_access="rwd",
                buffering=0,
                **self._session.kwargs(),
            ), SESSION_S, "open")
        except Exception as exc:
            raise_translated(exc)
            raise
        finally:
            restore_guest_negotiate(previous)
        return DeadlineReader(raw, READ_STALL_S)


def _abort_smb_socket(raw) -> None:
    """Unblock a read that is waiting forever inside smbprotocol."""
    fd = getattr(raw, "fd", None)
    conn = getattr(fd, "connection", None)
    transport = getattr(conn, "transport", None)
    sock = getattr(transport, "_sock", None)
    if sock is None:
        return
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class DeadlineReader:
    """Read-only file whose read() fails if the ASIAIR sends nothing.

    The underlying SMB2 READ has no timeout of its own. Closing the socket is
    what makes that wait return, so the puller can resume the bytes it has.
    """

    def __init__(self, raw, timeout_s: float = READ_STALL_S):
        self.raw = raw
        self.timeout_s = float(timeout_s)

    def seek(self, off, whence=0):
        return self.raw.seek(off, whence)

    def tell(self):
        return self.raw.tell()

    def read(self, n=-1):
        box: dict = {}

        def run() -> None:
            try:
                box["data"] = self.raw.read(n)
            except BaseException as exc:  # noqa: BLE001
                box["exc"] = exc

        thread = threading.Thread(target=run, name="smb-read", daemon=True)
        thread.start()
        thread.join(self.timeout_s)
        if thread.is_alive():
            _abort_smb_socket(self.raw)
            thread.join(2)
            log.warning("SMB read stalled for %.0fs (asked for %s bytes)", self.timeout_s, n)
            raise SmbTimeoutError("The ASIAIR stopped sending this frame. Star Party will resume it.")
        if "exc" in box:
            raise box["exc"]
        return box.get("data", b"")

    def close(self) -> None:
        closer = getattr(self.raw, "close", None)
        if closer is not None:
            close_bounded(closer)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def entry_to_stat(entry: DirEnt) -> ShareStat:
    return ShareStat(size=entry.size, mtime_ns=entry.mtime_ns, is_dir=entry.is_dir)


def _dirent(entry) -> DirEnt:
    info = getattr(entry, "_dir_info", None)
    if info is None:
        st = entry.stat()
        return DirEnt(
            name=entry.name,
            is_dir=bool(entry.is_dir()),
            is_link=bool(getattr(entry, "is_symlink", lambda: False)()),
            size=int(st.st_size),
            mtime_ns=int(getattr(st, "st_mtime_ns", 0) or 0),
        )
    attrs = int(getattr(info, "file_attributes", 0) or 0)
    when = getattr(info, "last_write_time", None)
    if hasattr(when, "timestamp"):
        mtime_ns = int(when.timestamp() * 1_000_000_000)
    else:
        mtime_ns = 0
    return DirEnt(
        name=entry.name,
        is_dir=bool(attrs & 0x10),
        is_link=bool(attrs & 0x400),
        size=int(getattr(info, "end_of_file", 0) or 0),
        mtime_ns=mtime_ns,
    )
