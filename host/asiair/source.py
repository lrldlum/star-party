"""AsiairSource: discover, watch, pull, reconnect. Read-only on the share."""

from __future__ import annotations

import json
import logging
import threading
import time
import weakref
from pathlib import Path

from host.contracts.asiair import AsiairStatus
from host.contracts.types import PulledFrame, SinkRejected, SinkRetryable
from host.asiair.clock import Clock, RealClock
from host.asiair.config import load_config
from host.asiair.copying import pull_resumable
from host.asiair.discovery import (
    CANNOT_SEE,
    POSSIBLE_ASIAIR,
    DiscoveryEnv,
    RealTransport,
    discover,
    shares_that_count,
)
from host.asiair.names import ASIAIR_SHARES
from host.asiair.smb_io import drop_smb_cache
from host.asiair.errors import SmbLinkError, SmbLoginError, Stopped, as_link
from host.asiair.fits import HEADER_PEEK
from host.asiair.identify import identify
from host.asiair.import_pick import (
    capture_epoch,
    drive_share_names,
    in_target_folder,
    light_folder_names,
    match_target_folder,
    present_drives,
    share_for_drive,
)
from host.asiair.names import is_derived_product, is_light_path
from host.asiair.pick import pick_active_share
from host.asiair.seen import SeenStore
from host.asiair.settle import Deferred, StableFile, wait_until_stable
from host.asiair.share import DirShare, list_candidates, walk_files
from host.asiair import paths as frame_paths
from host.asiair.tuner import ReadTuner

log = logging.getLogger("host.asiair")

# The puller thread is not a daemon: Quit has to be able to join it. A test that
# returns while it is still running makes pytest wait for that thread after the
# summary. Teardown stops everything still in this set.
_LIVE: weakref.WeakSet = weakref.WeakSet()


def _visible_error(reason: str) -> str:
    """What the host page may say. The settle helper's raw reason is not that sentence."""
    if reason == "still being written":
        return "This frame is still being saved. It will be pulled when it is finished."
    return reason


def _public_link_detail(exc: BaseException | str) -> str:
    """What the host page may say. A restart's guest-login miss is not a bad password."""
    if isinstance(exc, SmbLoginError):
        return "It is unreachable."
    text = exc if isinstance(exc, str) else (str(exc).strip() or type(exc).__name__)
    if "smb login failed" in text.lower():
        return "It is unreachable."
    return text or "It is unreachable."

_PAUSE_OK = {"disk_full", "user"}


class _SettleClock:
    def __init__(self, clock: Clock, stop: threading.Event) -> None:
        self._clock = clock
        self._stop = stop

    def now(self) -> float:
        return self._clock.now()

    def sleep(self, seconds: float) -> bool:
        return self._clock.sleep(seconds, self._stop)


class AsiairSourceImpl:
    def __init__(self, config: dict, platform, data_dir: Path, root: Path, transport=None, clock: Clock | None = None) -> None:
        self._cfg = load_config(config)
        self._platform = platform
        self._data_dir = Path(data_dir)
        self._root = Path(root)
        self._transport = transport if transport is not None else RealTransport()
        self._clock = clock if clock is not None else RealClock()
        self._seen = SeenStore(self._root / "asiair-seen.json", self._replace)
        self._status = AsiairStatus()
        self._lock = threading.Lock()
        self._progress = threading.Condition(self._lock)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._sink = None
        self._manual_host: str | None = self._cfg["manual_host"]
        self._conn = None
        self._share = None
        self._share_name: str | None = None
        self._address: str | None = None
        self._port = int(self._cfg["smb_port"])
        self._service_name = ""
        self._via = None
        self._folder_mode = False
        self._connect_time: float | None = None
        self._attempt = 0
        self._ignored: set[str] = set()
        self._counted: set[str] = set()
        self._conflicted: set[str] = set()
        self._conflict_steps: list[dict] = []
        self._discovery_steps: list[dict] = []
        self._retry_at: dict[str, float] = {}
        self._state_log: list[str] = []
        self._host_verified = False
        self._drive: str | None = None
        self._folder: str | None = None
        self._target: str | None = None
        self._party_start: float | None = None
        self._present_drives: list[dict] = []
        self._paths: dict = {}
        self._opened: dict = {}
        self._missing_paths: list[str] = []
        self._active_folder: str | None = None
        self._folder_choices: list[str] = []
        self.status_history: list[AsiairStatus] = []
        _LIVE.add(self)

    # --- contract ----------------------------------------------------------

    def start(self, sink, manual_host: str | None = None) -> None:
        if not self._cfg["enabled"]:
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._sink = sink
        if manual_host is not None:
            self._manual_host = manual_host or None
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="asiair", daemon=False)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread() and thread.is_alive():
            thread.join(timeout=max(0.0, float(timeout)))
        if thread is None or not thread.is_alive():
            self._thread = None
            _LIVE.discard(self)
        self._drop()
        # Disconnect must not leave the badge on Connected. The page hides
        # Connect while the state is "connected", so a stuck state has no way back.
        # Skip the status lock when the worker is still inside it.
        if self._thread is None:
            self._update(
                state="idle",
                current_file=None,
                current_bytes=0,
                current_total=0,
                next_retry_in_s=None,
                reconnect_attempt=0,
            )

    def status(self) -> AsiairStatus:
        with self._lock:
            return self._copy_status()

    def wait_until(self, predicate, timeout: float = 60.0) -> bool:
        """Block until predicate(status) is true or the timeout passes.

        The puller notifies this on every status update, so a test wakes when a
        frame is pulled instead of polling on a fixed clock.
        """
        deadline = time.monotonic() + timeout
        with self._progress:
            while True:
                if predicate(self._copy_status()):
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._progress.wait(remaining)

    def set_import(
        self,
        *,
        drive: str | None,
        folder: str | None,
        target: str | None,
        party_start: float | None,
        paths: dict | None = None,
    ) -> dict:
        """Drive, folder, target, party start, and the per-frame-type folders for this computer's own ASIAIR."""
        with self._lock:
            self._paths = dict(paths or {})
            self._drive = drive or None
            self._folder = folder or None
            self._target = target or None
            self._party_start = float(party_start) if party_start is not None else None
        return self.import_view()

    def import_view(self) -> dict:
        with self._lock:
            drives = [dict(item) for item in self._present_drives]
            drive = self._drive if any(item["id"] == self._drive for item in drives) else None
            if drive is None and len(drives) == 1 and not self._drive:
                drive = drives[0]["id"]
            return {
                "drives": drives,
                "drive": drive,
                "folders": list(self._folder_choices),
                "folder": self._active_folder or self._folder,
                "target": self._target,
                "party_start": self._party_start,
                "paths": dict(self._paths),
                "missing_paths": list(self._missing_paths),
            }

    def browse(self, drive: str, folder: str = "") -> dict:
        """Read-only listing of one folder on one drive of the connected ASIAIR (folders and a FITS count)."""
        from host.asiair.smb_io import SmbSession
        from host.asiair.import_pick import share_for_drive
        from host.asiair.names import is_fits_name
        pick = frame_paths.PICK_DRIVE.get(str(drive or "").lower())
        if pick is None:
            raise ValueError("Choose eMMC, USB, or SD.")
        with self._lock:
            names = list(self._opened)
            address = self._status.address
        share_name = share_for_drive(pick, names)
        if not share_name or not address:
            raise FileNotFoundError("That drive is not on the ASIAIR right now.")
        clean = "/".join(part for part in str(folder or "").replace("\\", "/").split("/") if part)
        if ".." in clean.split("/"):
            raise ValueError("That folder name is not allowed.")
        session = SmbSession(address)
        try:
            entries = session.open_share(share_name).scandir(clean)
        finally:
            session.close()
        dirs = sorted(({"name": e.name, "path": (clean + "/" if clean else "") + e.name} for e in entries
                       if e.is_dir and not e.name.startswith(".")), key=lambda d: d["name"].lower())
        fits = sum(1 for e in entries if not e.is_dir and is_fits_name(e.name))
        return {"drive": drive, "share": share_name, "folder": clean, "dirs": dirs, "fits": fits}

    def pause(self, reason: str = "user") -> None:
        with self._lock:
            self._status.paused_reason = reason if reason in _PAUSE_OK else "user"
            if self._status.paused_reason == "disk_full" and self._status.last_error and "still being saved" in self._status.last_error:
                self._status.last_error = None

    def resume(self) -> None:
        with self._lock:
            self._status.paused_reason = None

    # --- loop --------------------------------------------------------------

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._loop()
                return
            except Stopped:
                return
            except Exception as exc:
                # A dead session must not end the night. Show the error and reconnect.
                log.exception("asiair loop error")
                self._note_link(exc)
                try:
                    self._on_link(_public_link_detail(exc))
                except Stopped:
                    return

    def _loop(self) -> None:
        while not self._stop.is_set():
            if self._paused():
                # Wall-clock wait so a test clock cannot run away while paused, and stop() still wakes us.
                if self._stop.wait(0.05):
                    return
                continue
            try:
                if not self._ensure_connected():
                    continue
                self._update(state="connected", next_retry_in_s=None, last_error=self._status.last_error)
                self._scan()
                self._attempt = 0
                with self._lock:
                    self._status.reconnect_attempt = 0
                if self._clock.sleep(float(self._cfg["scan_interval_s"]), self._stop):
                    return
            except Stopped:
                return
            except SmbLoginError as exc:
                self._note_link(SmbLinkError("It is unreachable."))
                self._on_link("It is unreachable.")
            except SmbLinkError as exc:
                self._note_link(exc)
                self._on_link(_public_link_detail(exc))

    def _ensure_connected(self) -> bool:
        folder = self._cfg["folder_fallback"]
        if folder:
            return self._ensure_folder(Path(folder))
        if self._conn is not None and self._share is not None:
            return True
        self._update(state="searching")
        env = DiscoveryEnv(
            transport=self._transport,
            ssid=self._call(self._platform, "wifi_ssid"),
            gateway=self._call(self._platform, "default_gateway"),
            local_ips=self._lan_ips(),
            manual_host=self._manual_host,
            manual_only=bool(self._cfg["manual_only"]),
            port=int(self._cfg["smb_port"]),
            should_stop=self._stop.is_set,
        )
        result = discover(env)
        self._discovery_steps = list(result.steps)
        self._refresh_steps()
        if result.found is None:
            possible = any(step.get("detail") == POSSIBLE_ASIAIR for step in result.steps)
            self._update(state="error", last_error=POSSIBLE_ASIAIR if possible else CANNOT_SEE, steps=self._status.steps)
            if self._clock.sleep(float(self._cfg["scan_interval_s"]), self._stop):
                raise Stopped()
            return False
        found = result.found
        self._address = found.host
        self._port = found.port
        self._via = found.via
        self._service_name = found.service_name
        self._bind(found.connection)
        if self._connect_time is None:
            self._connect_time = self._clock.now()
        self._update(
            state="connected",
            address=found.host,
            via=found.via,
            share=self._share_name,
            shares=list(found.shares),
            last_error=None,
        )
        return True

    def _ensure_folder(self, folder: Path) -> bool:
        self._folder_mode = True
        if not folder.is_dir():
            self._update(state="error", last_error="That folder is not on this computer.", address=str(folder))
            if self._clock.sleep(float(self._cfg["scan_interval_s"]), self._stop):
                raise Stopped()
            return False
        if self._share is None:
            self._share = DirShare(folder)
            self._share_name = folder.name or str(folder)
            self._address = str(folder)
            self._discovery_steps = [
                {"method": "manual", "host": str(folder), "ok": True, "detail": "folder fallback"}
            ]
            self._refresh_steps()
            if self._connect_time is None:
                self._connect_time = self._clock.now()
        self._update(
            state="connected",
            address=str(folder),
            share=self._share_name,
            shares=[self._share_name] if self._share_name else [],
            last_error=None,
        )
        return True

    def _note_link(self, exc: BaseException) -> None:
        detail = _public_link_detail(exc)
        self._update(state="reconnecting", last_error=f"Lost the connection to the ASIAIR. {detail}")

    def _on_link(self, detail: str = "") -> None:
        """Back off, drop the dead session, then reopen. After three failures, rediscover."""
        self._drop()
        while not self._stop.is_set():
            self._attempt += 1
            backoff = list(self._cfg["backoff_s"])
            delay = backoff[min(self._attempt - 1, len(backoff) - 1)]
            message = "Lost the connection to the ASIAIR."
            shown = _public_link_detail(detail) if detail else ""
            if shown:
                message = f"{message} {shown}"
            self._update(
                state="reconnecting",
                reconnect_attempt=self._attempt,
                next_retry_in_s=delay,
                last_error=message,
            )
            if self._clock.sleep(delay, self._stop):
                raise Stopped()
            self._update(next_retry_in_s=None)
            if self._folder_mode:
                return
            if self._attempt >= 3:
                self._attempt = 0
                with self._lock:
                    self._status.reconnect_attempt = 0
                return
            try:
                conn = self._transport.connect(self._address, self._port)
                self._prime_login(conn)
                self._bind(conn)
            except Exception as exc:
                detail = _public_link_detail(exc)
                self._note_link(SmbLinkError(detail) if isinstance(exc, SmbLoginError) else exc)
                self._drop()
                continue
            return

    def _prime_login(self, conn) -> None:
        """Register the guest session before any path call. A restart otherwise reports a login failure."""
        login = getattr(conn, "_login", None)
        if not callable(login):
            return
        try:
            login()
        except SmbLoginError as exc:
            raise SmbLinkError("It is unreachable.") from exc

    def _bind(self, conn) -> None:
        """Re-list shares. An eMMC-to-USB swap shows up as a different active share."""
        self._prime_login(conn)
        probe = list(dict.fromkeys([*ASIAIR_SHARES, *drive_share_names()]))
        try:
            names = shares_that_count(
                conn,
                probe,
                via=self._via or "",
                host=self._address or "",
                service_name=self._service_name,
                verified=self._host_verified,
            )
        except SmbLoginError as exc:
            raise SmbLinkError("It is unreachable.") from exc
        if not names:
            raise SmbLinkError("Lost the connection to the ASIAIR. No ASIAIR share after reconnect.")
        opened = {name: conn.open_share(name) for name in names}
        self._conn = conn
        self._present_drives = present_drives(names)
        self._opened = opened
        # A lights folder chosen in the setting wins over the party drive; else the party drive; else the newest.
        selected = frame_paths.slot_share(self._paths, "light", names) or share_for_drive(self._drive, names)
        self._missing_paths = frame_paths.missing_slots(self._paths, names)
        self._share_name = selected if selected in opened else pick_active_share(opened)
        self._share = opened[self._share_name]
        self._host_verified = True
        self._update(share=self._share_name, shares=list(names))

    def _scan(self) -> None:
        if not self._folder_mode and self._conn is not None:
            self._bind(self._conn)
        assert self._share is not None and self._share_name is not None
        try:
            files = self._list_files()
        except Exception as exc:
            link = as_link(exc)
            if link is not None:
                raise link
            raise
        files = self._apply_folder(files)
        for item in files:
            if self._stop.is_set():
                raise Stopped()
            if self._paused():
                return
            share_name, item = item
            if share_name == self._share_name:
                self._consider(item)
            else:
                self._consider(item, self._opened.get(share_name), share_name)

    def _list_files(self) -> list:
        """(share name, file) pairs. With no setting this is exactly the old list_candidates walk."""
        active = self._share_name or ""
        if not frame_paths.any_set(self._paths) or self._folder_mode:
            return [(active, item) for item in list_candidates(self._share)]
        out: list = []
        seen: set[str] = set()
        for share_name, root in frame_paths.scan_plan(self._paths, list(self._opened), active):
            share = self._share if share_name == active else self._opened.get(share_name)
            if share is None:
                continue
            for item in walk_files(share, root):
                key = f"{share_name}/{item.path}"
                if key in seen:
                    continue
                seen.add(key)
                out.append((share_name, item))
        return out

    def _apply_folder(self, files):
        """Use Autorun/Light/<target>, or the folder the host picked. No match: offer the folders.

        `files` are (share name, file) pairs. A lights folder from the per-frame-type setting is the choice
        itself: no target matching inside it.
        """
        chosen_root = frame_paths.light_folder(self._paths)
        if chosen_root is not None and not self._folder_mode:
            self._folder_choices = []
            self._active_folder = chosen_root or "/"
            return files
        target = self._target
        chosen = self._folder
        if not target and not chosen:
            self._folder_choices = []
            self._active_folder = None
            return files
        folders = light_folder_names(self._share)
        match = chosen if chosen and chosen in folders else None
        if match is None and target:
            match = match_target_folder(folders, target)
        if match is None:
            self._folder_choices = folders
            self._active_folder = None
            return [pair for pair in files if not is_light_path(pair[1].path)]
        self._folder_choices = []
        self._active_folder = match
        return [
            pair
            for pair in files
            if (not is_light_path(pair[1].path)) or in_target_folder(pair[1].path, match)
        ]

    def _consider(self, item, share=None, share_name: str | None = None) -> None:
        other = share is not None and share_name is not None and share_name != self._share_name
        share = share if share is not None else self._share
        share_name = share_name if share_name is not None else (self._share_name or "")
        remote_key = f"{share_name}/{item.path}"
        party_start = self._party_start
        light = is_light_path(item.path)
        if party_start is not None and light and capture_epoch(item.name, item.mtime_ns) < float(party_start):
            # Older than the party. The same second is kept: ASIAIR filenames only resolve to one second.
            self._ignored.add(remote_key)
            return
        if remote_key in self._ignored:
            return
        # baseline is the backfill skip list. A frame from this party is not skipped for being on it.
        if remote_key in self._seen.baseline and (party_start is None or not light):
            return
        if self._clock.now() < self._retry_at.get(remote_key, 0):
            return
        if self._seen.has_prefilter(share_name, item.path, item.size, item.mtime_ns):
            self._discard(*self._spool_paths(remote_key))
            return
        if is_derived_product(item.path):
            self._ignored.add(remote_key)
            return
        try:
            header = self._peek(share, item.path)
        except FileNotFoundError:
            return
        except SmbLinkError:
            raise
        decision = identify(item.path, header)
        if decision.conflict:
            self._note_conflict(remote_key, decision.header, decision.fallback)
        if decision.frame_type is None:
            self._ignored.add(remote_key)
            return
        if decision.frame_type != "light":
            self._count_once(remote_key, calibration=True)
            self._ignored.add(remote_key)
            return
        if other:
            # Lights are pulled from the lights drive only. A light in a calibration folder on another drive is skipped.
            self._ignored.add(remote_key)
            return
        if party_start is None:
            cutoff = (self._connect_time or self._clock.now()) - float(self._cfg["backfill_minutes"]) * 60
            if (item.mtime_ns / 1e9) < cutoff:
                self._seen.add_baseline(remote_key)
                self._ignored.add(remote_key)
                return
        self._count_once(remote_key, calibration=False)
        outcome = wait_until_stable(
            lambda: self._stat(share, item.path),
            lambda: self._peek(share, item.path),
            polls=int(self._cfg["settle_polls"]),
            interval_s=float(self._cfg["settle_interval_s"]),
            max_wait_s=float(self._cfg["settle_max_wait_s"]),
            clock=_SettleClock(self._clock, self._stop),
            stop=lambda: self._stop.is_set() or self._paused(),
        )
        if isinstance(outcome, Deferred):
            if outcome.reason == "stopped":
                if self._stop.is_set():
                    raise Stopped()
                return
            stalls = getattr(self, "_stalls", None)
            if stalls is None:
                stalls = {}
                self._stalls = stalls
            stalls[remote_key] = stalls.get(remote_key, 0) + 1
            if stalls[remote_key] >= 2:
                self._ignored.add(remote_key)
                return
            self._update(last_error=_visible_error(outcome.reason))
            return
        self._pull(item, outcome, remote_key)

    def _pull(self, item, stable: StableFile, remote_key: str) -> None:
        share_name = self._share_name or ""
        spool, meta = self._spool_paths(remote_key)
        spool.parent.mkdir(parents=True, exist_ok=True)
        if not self._meta_matches(meta, stable, remote_key) and spool.exists():
            spool.unlink()
        self._write_meta(meta, stable, remote_key)
        self._update(current_file=item.name, current_bytes=spool.stat().st_size if spool.exists() else 0, current_total=stable.size)

        def open_remote():
            current = self._share
            if current is None:
                raise SmbLinkError("Lost the connection to the ASIAIR")
            return current.open_rb(item.path)

        def on_progress(got: int, total: int) -> None:
            self._update(current_file=item.name, current_bytes=got, current_total=total)

        def on_reconnect(delay: float, _timeout: bool) -> None:
            self._attempt += 1
            self._update(
                state="reconnecting",
                reconnect_attempt=self._attempt,
                next_retry_in_s=delay,
                last_error="Lost the connection to the ASIAIR. Trying again.",
                current_file=item.name,
            )
            if not self._folder_mode:
                self._reopen()

        def sleep(seconds: float) -> bool:
            stopped = self._clock.sleep(seconds, self._stop)
            self._update(next_retry_in_s=None, state="connected")
            return stopped

        try:
            copied = pull_resumable(
                open_remote,
                spool,
                size=stable.size,
                tuner=ReadTuner(1 << 20),
                backoff_s=list(self._cfg["backoff_s"]),
                sleep=sleep,
                on_reconnect=on_reconnect,
                on_progress=on_progress,
                stop=self._stop.is_set,
            )
        except Stopped:
            raise
        except SmbLinkError:
            raise
        try:
            again = self._stat(self._share, item.path)
        except SmbLinkError:
            raise
        if again.size != stable.size or again.mtime_ns != stable.mtime_ns or spool.stat().st_size != again.size:
            self._discard(spool, meta)
            stalls = getattr(self, "_stalls", None)
            if stalls is None:
                stalls = {}
                self._stalls = stalls
            stalls[remote_key] = stalls.get(remote_key, 0) + 1
            if stalls[remote_key] >= 2:
                self._ignored.add(remote_key)
                return
            self._update(last_error=_visible_error("still being written"), current_file=None, current_bytes=0, current_total=0)
            return
        if self._seen.known_hash(copied.sha256):
            with self._lock:
                self._status.frames_skipped_duplicate += 1
            self._seen.remember(share_name, item.path, stable.size, stable.mtime_ns, copied.sha256)
            self._discard(spool, meta)
            self._update(current_file=None, current_bytes=0, current_total=0)
            return
        frame = PulledFrame(
            local_path=spool,
            name=item.name,
            size=copied.size,
            sha256=copied.sha256,
            frame_type="light",
            remote_key=remote_key,
            mtime=stable.mtime_ns / 1e9,
        )
        with self._lock:
            previous_at = self._status.last_frame_at
            previous_pulled = self._status.frames_pulled
        # Record the count before accept returns, so a waiter cannot observe the frame
        # with frames_pulled still 0, and the status history already contains it.
        self._update(frames_pulled=previous_pulled + 1, last_frame_at=self._clock.now())
        try:
            self._sink.accept(frame)
        except SinkRetryable as exc:
            wait = exc.retry_after_s if exc.retry_after_s is not None else float(self._cfg["backoff_s"][0])
            self._retry_at[remote_key] = self._clock.now() + wait
            self._update(
                frames_pulled=previous_pulled,
                last_frame_at=previous_at,
                last_error=str(exc),
                current_file=item.name,
            )
            return
        except SinkRejected as exc:
            self._seen.remember(share_name, item.path, stable.size, stable.mtime_ns, copied.sha256)
            self._discard(spool, meta)
            self._update(
                frames_pulled=previous_pulled,
                last_frame_at=previous_at,
                last_error=str(exc),
                current_file=None,
                current_bytes=0,
                current_total=0,
            )
            return
        except Exception:
            self._update(frames_pulled=previous_pulled, last_frame_at=previous_at)
            raise
        self._seen.remember(share_name, item.path, stable.size, stable.mtime_ns, copied.sha256)
        self._discard(spool, meta)
        self._update(last_error=None, current_file=None, current_bytes=0, current_total=0, state="connected")

    def _reopen(self) -> None:
        self._drop()
        try:
            self._conn = self._transport.connect(self._address, self._port)
            self._share = self._conn.open_share(self._share_name)
        except SmbLinkError:
            raise
        except Exception as exc:
            link = as_link(exc)
            raise (link if link is not None else SmbLinkError("Lost the connection to the ASIAIR")) from exc

    # --- helpers -----------------------------------------------------------

    def _peek(self, share, path: str) -> bytes:
        try:
            with share.open_rb(path) as handle:
                data = handle.read(HEADER_PEEK)
        except SmbLinkError:
            raise
        except Exception as exc:
            link = as_link(exc)
            if link is not None:
                raise link from exc
            if isinstance(exc, FileNotFoundError):
                raise
            raise
        return data or b""

    def _stat(self, share, path: str):
        try:
            return share.stat(path)
        except SmbLinkError:
            raise
        except Exception as exc:
            link = as_link(exc)
            if link is not None:
                raise link from exc
            raise

    def _note_conflict(self, remote_key: str, header: str | None, fallback: str | None) -> None:
        if remote_key in self._conflicted:
            return
        self._conflicted.add(remote_key)
        log.info("type_conflict %s header=%s path=%s", remote_key, header, fallback)
        self._conflict_steps.append(
            {
                "method": "identify",
                "host": remote_key,
                "ok": True,
                "detail": f"type_conflict header {header} vs path {fallback}",
            }
        )
        self._refresh_steps()

    def _count_once(self, remote_key: str, *, calibration: bool) -> None:
        if remote_key in self._counted:
            return
        self._counted.add(remote_key)
        with self._lock:
            if calibration:
                self._status.frames_skipped_calibration += 1
            else:
                self._status.frames_seen_new += 1

    def _spool_paths(self, remote_key: str) -> tuple[Path, Path]:
        import hashlib

        token = hashlib.sha256(remote_key.encode()).hexdigest()[:32]
        directory = self._data_dir / "spool" / "asiair"
        return directory / f"{token}.part", directory / f"{token}.meta.json"

    def _meta_matches(self, meta: Path, stable: StableFile, remote_key: str) -> bool:
        if not meta.exists():
            return False
        try:
            raw = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        return (
            raw.get("remote_key") == remote_key
            and int(raw.get("size", -1)) == stable.size
            and int(raw.get("mtime_ns", -1)) == stable.mtime_ns
        )

    def _write_meta(self, meta: Path, stable: StableFile, remote_key: str) -> None:
        meta.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {"remote_key": remote_key, "size": stable.size, "mtime_ns": stable.mtime_ns}
        ).encode()
        tmp = meta.with_suffix(".json.tmp")
        tmp.write_bytes(payload)
        self._replace(tmp, meta)

    def _discard(self, spool: Path, meta: Path) -> None:
        for path in (spool, meta):
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    def _drop(self) -> None:
        conn = self._conn
        self._conn = None
        self._share = None
        if not self._folder_mode:
            drop_smb_cache(self._address, self._port)
        if conn is not None and not self._folder_mode:
            closer = getattr(conn, "close", None)
            if closer is not None:
                try:
                    closer()
                except Exception as exc:
                    log.warning("closing the ASIAIR session failed: %s", exc)

    def _paused(self) -> bool:
        with self._lock:
            return self._status.paused_reason is not None

    def _replace(self, src: Path, dst: Path) -> None:
        fn = getattr(self._platform, "atomic_replace", None)
        if callable(fn):
            fn(Path(src), Path(dst))
        else:
            import os

            os.replace(src, dst)

    def _lan_ips(self) -> list[str]:
        try:
            rows = self._platform.lan_addresses() or []
        except Exception:
            return []
        ips = []
        for row in rows:
            ip = getattr(row, "ip", None) or (row.get("ip") if isinstance(row, dict) else None)
            if ip:
                ips.append(str(ip))
        return ips

    def _call(self, obj, name: str):
        fn = getattr(obj, name, None)
        if not callable(fn):
            return None
        try:
            return fn()
        except Exception:
            log.warning("platform.%s failed", name)
            return None

    def _refresh_steps(self) -> None:
        with self._lock:
            self._status.steps = list(self._discovery_steps) + list(self._conflict_steps)

    def _update(self, **fields) -> None:
        with self._lock:
            state = fields.pop("state", None)
            steps = fields.pop("steps", None)
            for key, value in fields.items():
                setattr(self._status, key, value)
            if steps is not None:
                self._status.steps = list(steps)
            if state is not None and self._status.state != state:
                self._status.state = state
                self._state_log.append(state)
            elif state is not None:
                self._status.state = state
            self.status_history.append(self._copy_status())
            self._progress.notify_all()

    def _copy_status(self) -> AsiairStatus:
        src = self._status
        return AsiairStatus(
            state=src.state,
            address=src.address,
            via=src.via,
            share=src.share,
            shares=list(src.shares),
            frames_seen_new=src.frames_seen_new,
            frames_pulled=src.frames_pulled,
            frames_skipped_calibration=src.frames_skipped_calibration,
            frames_skipped_duplicate=src.frames_skipped_duplicate,
            last_frame_at=src.last_frame_at,
            current_file=src.current_file,
            current_bytes=src.current_bytes,
            current_total=src.current_total,
            reconnect_attempt=src.reconnect_attempt,
            next_retry_in_s=src.next_retry_in_s,
            paused_reason=src.paused_reason,
            last_error=src.last_error,
            steps=[dict(step) for step in src.steps],
        )


def stop_live_sources(timeout: float = 2.0) -> None:
    """Stop every puller this process started. Test teardown calls this."""
    for source in list(_LIVE):
        try:
            source.stop(timeout=timeout)
        except Exception:
            log.exception("stopping an ASIAIR puller failed")
    for thread in threading.enumerate():
        if thread is threading.current_thread() or thread.daemon or not thread.is_alive():
            continue
        if thread.name != "asiair":
            continue
        thread.join(timeout=max(0.0, float(timeout)))
