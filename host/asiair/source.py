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
from host.core.local_paths import local_error, local_path
from host.asiair.copying import pull_resumable
from host.asiair.discovery import (
    CANNOT_SEE,
    POSSIBLE_ASIAIR,
    DiscoveryEnv,
    RealTransport,
    discover,
    shares_that_count,
    split_host,
)
from host.asiair.names import ASIAIR_SHARES
from host.asiair.smb_io import bounded, close_bounded, drop_smb_cache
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
from host.asiair.share import DirShare, list_candidates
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


def _link_message(detail: str) -> str:
    prefix = "Lost the connection to the ASIAIR"
    return f"{prefix}. {detail.removeprefix(prefix).lstrip('. ')}".rstrip()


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
        self._data_dir = local_path(data_dir)
        self._root = local_path(root)
        self._transport = transport if transport is not None else RealTransport()
        self._clock = clock if clock is not None else RealClock()
        self._seen = SeenStore(self._root / "asiair-seen.json", self._replace)
        self._status = AsiairStatus()
        self._lock = threading.Lock()
        self._progress = threading.Condition(self._lock)
        self._stop = threading.Event()
        # Set by stop() and by retarget(): wakes the idle waits without ending the worker.
        self._wake = threading.Event()
        self._retarget_to: str | None = None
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
        self._reconnect_index = 0
        self._address_plan = None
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
        self._active_folder: str | None = None
        self._folder_choices: list[str] = []
        self.status_history: list[AsiairStatus] = []
        _LIVE.add(self)

    # --- contract ----------------------------------------------------------

    def start(self, sink, manual_host: str | None = None) -> None:
        if not self._cfg["enabled"]:
            return
        if self._thread is not None and self._thread.is_alive():
            if not self._stop.is_set():
                return
            # A stop() is still winding down (the worker is inside a slow probe). Wait for it
            # rather than returning with no worker, then start the new one.
            self._thread.join(timeout=25.0)
            if self._thread.is_alive():
                return
        self._sink = sink
        if manual_host is not None:
            self._manual_host = manual_host or None
        self._retarget_to = None
        self._stop.clear()
        self._wake.clear()
        self._thread = threading.Thread(target=self._run, name="asiair", daemon=False)
        self._thread.start()

    def is_running(self) -> bool:
        thread = self._thread
        return bool(thread is not None and thread.is_alive() and not self._stop.is_set())

    def retarget(self, host: str) -> str:
        """Point a running puller at another ASIAIR without stopping its worker.

        Returns "stopped" (no live worker: call start), "kept" (already connected to that address) or
        "retargeted" / "switching" (the worker adopts it at its next idle point; a pull in progress
        finishes first).
        """
        host = (host or "").strip()
        with self._lock:
            if not host or not self.is_running():
                return "stopped"
            if self._conn is not None and self._address == host and self._retarget_to is None:
                return "kept"
            switching = self._conn is not None
            self._retarget_to = host
        self._wake.set()
        return "switching" if switching else "retargeted"

    def _apply_retarget(self) -> None:
        with self._lock:
            host, self._retarget_to = self._retarget_to, None
        if not host:
            return
        self._manual_host = host
        if self._conn is not None and self._address != host:
            self._drop()
            self._host_verified = False
        # The badge shows the address we are moving to, not the one we just left.
        self._update(state="searching", address=host, last_error=None)

    def _nap(self, seconds: float) -> bool:
        """Idle wait that a retarget can cut short. True only when stop() was requested."""
        if self._retarget_to is not None:
            return self._stop.is_set()
        woke = self._clock.sleep(seconds, self._wake)
        if woke and not self._stop.is_set():
            self._wake.clear()
            return False
        return bool(woke and self._stop.is_set())

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        self._wake.set()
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
    ) -> dict:
        """Drive, folder, target, and party start for this computer's own ASIAIR."""
        with self._lock:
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
            }

    def calibration_share(self, drive: str):
        """Only the connected ASIAIR's discovered drive IDs may be browsed."""
        with self._lock:
            if self._status.state != "connected" or self._share is None:
                raise RuntimeError("Connect to the ASIAIR first.")
            if not drive and (self._folder_mode or not self._present_drives):
                return self._share
            conn = self._conn
            name = next((d["share"] for d in self._present_drives if d["id"] == drive), None)
        if not conn or not name:
            raise ValueError("Choose a listed ASIAIR drive.")
        return conn.open_share(name)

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
            self._apply_retarget()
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
                self._address_plan = None
                self._attempt = 0
                self._reconnect_index = 0
                with self._lock:
                    self._status.reconnect_attempt = 0
                if self._nap(float(self._cfg["scan_interval_s"])):
                    return
            except Stopped:
                return
            except SmbLoginError as exc:
                self._note_link(SmbLinkError("It is unreachable."))
                self._on_link("It is unreachable.")
            except SmbLinkError as exc:
                self._note_link(exc)
                self._on_link(_public_link_detail(exc))
            except OSError as exc:
                link = as_link(exc)
                if link is not None:
                    self._on_link(_public_link_detail(link))
                else:
                    self._local_failure(exc, self._status.current_file or self._data_dir)

    def _local_failure(self, exc: OSError, fallback: str | Path) -> None:
        self._update(last_error=local_error(exc, fallback), next_retry_in_s=None, reconnect_attempt=0)
        if self._nap(max(1.0, float(self._cfg["scan_interval_s"]))):
            raise Stopped()

    def _ensure_connected(self) -> bool:
        folder = self._cfg["folder_fallback"]
        if folder:
            return self._ensure_folder(Path(folder))
        if self._conn is not None and self._share is not None:
            return True
        if not self._cfg["manual_only"] and self._connect_located():
            return True
        self._update(state="searching", address=(self._manual_host or self._address))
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
        if self._cfg.get("share_names"):
            env.share_names = list(self._cfg["share_names"])
        if self._cfg.get("mdns_names"):
            env.mdns_names = list(self._cfg["mdns_names"])
        result = discover(env)
        self._discovery_steps = list(result.steps)
        self._refresh_steps()
        if result.found is None:
            possible = any(step.get("detail") == POSSIBLE_ASIAIR for step in result.steps)
            self._update(state="error", last_error=POSSIBLE_ASIAIR if possible else self._cannot_see(), steps=self._status.steps)
            if self._nap(float(self._cfg["scan_interval_s"])):
                raise Stopped()
            return False
        found = result.found
        self._address = found.host
        self._remember_link(found.host)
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
        self._update(state="reconnecting", last_error=_link_message(detail))

    def _party_open(self) -> bool:
        return self._party_start is not None

    def _backoff_delay(self) -> float:
        """Wait before the next try. While a party is open the wait never exceeds 30 s."""
        backoff = [float(item) for item in self._cfg["backoff_s"]] or [1.0]
        delay = backoff[min(max(self._attempt, 1) - 1, len(backoff) - 1)]
        if self._party_open():
            delay = min(delay, 30.0)
        return delay

    def _connect_located(self) -> bool:
        """Try the saved order before the wide search. No locator means no extra probes."""
        if not callable(getattr(self, "_locate", None)):
            return False
        for host in self._iter_addresses():
            if self._stop.is_set():
                raise Stopped()
            self._update(state="searching", address=host)
            try:
                self._conn = self._transport.connect(host, self._port)
                self._bind(self._conn)
            except Stopped:
                raise
            except Exception:
                self._drop()
                continue
            self._address = host
            self._remember_link(host)
            self._via = "resolved"
            if self._connect_time is None:
                self._connect_time = self._clock.now()
            self._address_plan = None
            self._update(
                state="connected",
                address=host,
                via=self._via,
                share=self._share_name,
                last_error=None,
            )
            return True
        return False

    def _iter_addresses(self):
        """IPv4 addresses to reconnect to. Never the name asiair.local.

        A locator yields the last saved IP first, then a resolved mDNS address,
        the MAC's current IP, a confirmed subnet hit, and the hotspot gateway.
        Each step runs only after the previous address failed, so a scan does
        not delay the first retry.
        """
        from host.asiair.locate import ipv4

        yielded = False
        hook = getattr(self, "_locate", None)
        if callable(hook):
            try:
                found = hook()
            except Exception:
                found = []
            for item in found:
                host = ipv4(item)
                if host:
                    yielded = True
                    yield host
        if yielded:
            return
        saved = None
        try:
            from host.asiair.windows_equipment import last_device

            device = last_device(self._root)
            saved = device["host"] if device else None
        except Exception:
            saved = None
        host = ipv4(saved) or ipv4(self._manual_host) or ipv4(self._address)
        if host:
            yield host

    def _take_address(self) -> str | None:
        """Next IPv4 to try. A plan survives a failed session so the following step can run."""
        # A pin supersedes even a partially consumed discovery plan.
        if self._manual_host or self._cfg["manual_only"]:
            self._address_plan = None
            if self._manual_host:
                host, self._port = split_host(self._manual_host, int(self._cfg["smb_port"]))
                return host
            return self._address
        # Resolve lazily. A slow name lookup must not hold up future attempts.
        # Keep a timed-out iterator private to its worker.
        plan, self._address_plan = self._address_plan, None

        def advance():
            if plan is not None:
                candidate = next(plan, None)
                if candidate:
                    return candidate, plan
            fresh = self._iter_addresses()
            return next(fresh, None), fresh

        candidate, self._address_plan = bounded(advance, 20, "discovery")
        return candidate

    def _remember_link(self, host: str) -> None:
        """Save the IP that just worked, and its MAC when the neighbor table has one."""
        from host.asiair.locate import mac_for_ip, parse_neighbors
        from host.asiair.windows_equipment import last_device, remember_device

        previous = {}
        try:
            previous = last_device(self._root) or {}
        except Exception:
            previous = {}
        mac = previous.get("mac") if previous.get("host") == host else None
        reader = getattr(self, "_neighbor_text", None)
        if callable(reader):
            try:
                found = mac_for_ip(parse_neighbors(reader() or ""), host)
            except Exception:
                found = None
            if found:
                mac = found
        try:
            remember_device(self._root, {"host": host, "mac": mac} if mac else {"host": host})
        except Exception:
            return

    def _on_link(self, detail: str = "", *, resume=False) -> None:
        """One wait and one ordered candidate per attempt, including mid-file."""
        self._drop()
        while not self._stop.is_set():
            self._attempt += 1
            delay = self._backoff_delay()
            message = _link_message(_public_link_detail(detail) if detail else "")
            self._update(
                state="reconnecting",
                reconnect_attempt=self._attempt,
                next_retry_in_s=delay or None,
                last_error=message,
            )
            while delay > 0 and self._retarget_to is None:
                tick = min(delay, 1.0)
                if self._nap(tick):
                    raise Stopped()
                delay -= tick
                self._update(next_retry_in_s=delay or None)
            if self._retarget_to is not None or self._folder_mode:
                return
            log.info("ASIAIR reconnect attempt %d", self._attempt)
            try:
                target = self._take_address()
                if not target:
                    if not resume:
                        return
                    raise SmbLinkError("No ASIAIR address yet.")
                self._update(address=target)
                self._conn = self._transport.connect(target, self._port)
                if resume:
                    self._prime_login(self._conn)
                    self._share = self._conn.open_share(self._share_name)
                else:
                    self._bind(self._conn)
                self._address = target
                self._remember_link(target)
                self._update(state="connected", address=target, next_retry_in_s=None, last_error=None)
                return
            except Stopped:
                raise
            except Exception as exc:
                log.warning("ASIAIR reconnect attempt %d failed (%s)", self._attempt, type(exc).__name__)
                detail = _public_link_detail(exc)
                self._drop()
        raise Stopped()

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
        shares = list(self._cfg.get("share_names") or ASIAIR_SHARES)
        probe = list(dict.fromkeys([*shares, *drive_share_names()]))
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
        selected = share_for_drive(self._drive, names)
        self._share_name = selected if selected in opened else pick_active_share(opened, self._cfg.get("light_roots"))
        self._share = opened[self._share_name]
        self._host_verified = True
        self._update(share=self._share_name, shares=list(names))

    def _scan(self) -> None:
        if not self._folder_mode and self._conn is not None:
            self._bind(self._conn)
        assert self._share is not None and self._share_name is not None
        try:
            files = list_candidates(self._share, self._cfg.get("light_roots"))
        except Exception as exc:
            link = as_link(exc)
            if link is not None:
                raise link
            raise
        # The address answered a real listing, so the next drop starts again at this IP.
        self._address_plan = None
        files = self._apply_folder(files)
        for item in files:
            if self._stop.is_set():
                raise Stopped()
            if self._paused():
                return
            self._consider(item)

    def _apply_folder(self, files):
        """Use Autorun/Light/<target>, or the folder the host picked. No match: offer the folders."""
        target = self._target
        chosen = self._folder
        if not target and not chosen:
            self._folder_choices = []
            self._active_folder = None
            return files
        folders = light_folder_names(self._share, self._cfg.get("light_roots"))
        match = chosen if chosen and chosen in folders else None
        if match is None and target:
            match = match_target_folder(folders, target)
        if match is None:
            self._folder_choices = folders
            self._active_folder = None
            return [item for item in files if not is_light_path(item.path)]
        self._folder_choices = []
        self._active_folder = match
        return [
            item
            for item in files
            if (not is_light_path(item.path)) or in_target_folder(item.path, match)
        ]

    def _consider(self, item) -> None:
        share = self._share
        share_name = self._share_name or ""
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
            self._note_read_progress(item.name, got, total)

        def retry(seconds: float) -> bool:
            if self._folder_mode:
                return self._nap(seconds)
            self._reopen()
            if self._retarget_to is not None:
                raise SmbLinkError("ASIAIR address changed")
            return self._stop.is_set()

        try:
            copied = pull_resumable(
                open_remote,
                spool,
                size=stable.size,
                tuner=ReadTuner(1 << 20),
                backoff_s=list(self._cfg["backoff_s"]),
                sleep=retry,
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
            while True:
                try:
                    self._sink.accept(frame)
                    break
                except (SmbLinkError, SmbLoginError):
                    raise
                except OSError as exc:
                    if as_link(exc) is not None:
                        raise
                    self._update(frames_pulled=previous_pulled, last_frame_at=previous_at)
                    self._local_failure(exc, frame.name)
                    if self._retarget_to is not None or self._paused():
                        return
                    self._update(frames_pulled=previous_pulled + 1, last_frame_at=self._clock.now())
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

    def _note_read_progress(self, name: str, got: int, total: int) -> None:
        """Bytes arrived. A resumed read that moves starts the next drop at the base delay."""
        self._update(current_file=name, current_bytes=got, current_total=total)
        if got > 0 and self._attempt:
            self._attempt = 0
            self._update(reconnect_attempt=0, next_retry_in_s=None)

    def _reopen(self) -> None:
        """Reconnect and keep the spool. The next read continues from the last byte."""
        self._on_link(resume=True)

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
        except (FileNotFoundError, json.JSONDecodeError):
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
        if self._folder_mode:
            return
        closer = getattr(conn, "close", None)
        if closer is not None:
            close_bounded(closer)
        elif conn is None:
            host, port = self._address, self._port
            close_bounded(lambda: drop_smb_cache(host, port))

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

    def _cannot_see(self) -> str:
        name = self._cfg.get("device_name")
        if not name or str(self._cfg.get("ecosystem") or "asiair") == "asiair":
            return CANNOT_SEE
        return f"Cannot see a {name} on this network. Check the address or join its Wi-Fi."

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
            previous = self._status.state
            pulled = self._status.frames_pulled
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
            if state and state != previous:
                log.info(
                    "asiair %s -> %s target=%s pulled=%s",
                    previous,
                    state,
                    self._status.address,
                    self._status.frames_pulled,
                )
            elif self._status.frames_pulled != pulled:
                log.info("asiair stored a frame total=%s", self._status.frames_pulled)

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
