# Star Party Host App: design (P0) and CONTRACTS

Status: P0 design, v1. Written 2026-11-28 by the Game Development Lead (GDL). Owner of this file: GDL. Agents code against
section 3 (CONTRACTS) from day one. A contract change is a PR that edits this file and `host/contracts/` together, titled
`CONTRACT CHANGE: ...`, and every other agent rebases onto it.

Justin's words: "Make me a program for star party that runs on windows. Use cuda and local storage."
Later scope changes from Justin (all in force): Windows alpha targets ONLY his ASUS TUF Gaming A15 (64 GB, NVIDIA laptop GPU;
the RTX 5090 PC and the CUDA 12.8/sm_120 check are dropped); fast early alpha; ASIAIR auto-connect and pull like the phone app;
a guest uploader; a Mac host app (M1, 16 GB) as a parallel lane; no iPhone/Android build of any kind (phone changes are on hold).

## 0. Summary

One program the host runs on their own PC/Mac. It is the existing Star Party API in single-host mode, the existing stacker
(CUDA on Windows, CPU everywhere, Metal on Mac later), the existing web viewer, and a new host page. All uploads, frames and
stacks live in one local folder. Frames come in two ways: the host pulls them straight off its own ASIAIR over SMB
(read-only, auto-discovered like the phone app), or guests run the same zip in "uploader mode" on a laptop beside their
ASIAIR and send frames to the host over the LAN or a Cloudflare quick tunnel. Nothing central changes; the live server and
app.polaroystarparty.com are never touched.

Repo: https://github.com/lrldlum/star-party (PRIVATE). `main` = cuda-stacker@0517182 + `.gitignore` (history is a
straight line; live commit 0cede70 is an ancestor). Integration branch: `host-app-alpha`.

## 1. What exists today (measured from the code at 0517182)

| Area | Fact (file) | Host-app consequence |
|---|---|---|
| Party stacking engine | `backend/app/engine/*.py`, 8,777 lines, files + numpy, `StackSession` per stack folder (`engine/session.py`, 2,321 lines). Engine HTTP: `backend/app/engine_routes.py` 2,331 lines, prefix `/api/stacks`. Uploads land in `<stacks_root>/<id>/incoming`. | Carries over unchanged except Windows fixes below. |
| Database | SQLAlchemy 2, Postgres (`psycopg`), `db.py` runs 11 `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` and `CREATE INDEX IF NOT EXISTS` statements; `processing.py:claim_job` uses `FOR UPDATE SKIP LOCKED` and `NOW()`. Tests already use sqlite (`tests/conftest.py` refuses non-sqlite). | CHANGE: host mode uses SQLite (`db.py` becomes dialect-aware). The legacy job queue (`processing.py`, `worker.py`, `pipeline/`) is NOT run in host mode. |
| Object storage | `storage.py` is 3 functions (`put_bytes`, `get_bytes`, `delete_key`) + `ensure_bucket` over boto3/MinIO. Callers: `main.py` (5 call sites), `processing.py`, `rig_photos.py`, `admin_routes.py`. | CHANGE: add a local-filesystem backend behind the same 4 function names (`STORAGE_BACKEND=local`). Callers do not change. |
| Auth | `security.py`: bcrypt + JWT (`HS256`, secret from `JWT_SECRET`, default `dev-only-change-me`), device tokens (`Device.token_hash`), `resolve_user`. `POST /api/auth/signup` is open to anyone. CORS `allow_origins=["*"]`. Party numbers are sequential integers. Invites do not exist (the phone "invite" is only text containing the party number). | CHANGE/NEW: random per-install JWT secret, signup closed, invites, CORS locked down, host admin key. |
| Windows blockers | `engine/session.py:28 import fcntl` (flock in `_locked`, lines ~391-449); `engine/heavy.py:available_mb` reads `/proc/meminfo` (returns inf elsewhere); `engine/session.py:_anon_memmap` (TemporaryFile + np.memmap); `os.replace` over open files raises PermissionError on Windows; default `DATA_DIR=/tmp/stacktogether`. `os.nice`, `O_DIRECTORY` are already guarded. | CHANGE: go through `Platform.file_lock`, `Platform.available_memory_bytes`, `Platform.atomic_replace`. macOS has fcntl, so only Windows needs the lock port. |
| Plate solving | `pipeline/platesolve.py` shells out to `solve-field` (astrometry.net, Linux). The party engine does not call it (only `pipeline/platesolve.py` and `pipeline/indexes.py` use subprocess). | Not shipped. Host mode never imports `pipeline/`. |
| CUDA | `engine/gpu.py`, `STACK_BACKEND=cpu|cuda|auto`, CuPy xp-pattern; `tests/fake_cupy` + `STACK_FAKE_CUPY=1`. Windows bench kit: `backend/tools/cuda_bench/{setup.bat,setup.ps1,run_benchmark.bat,requirements-win.txt}`, pins `cupy-cuda12x[ctk]==14.2.0`, `cuda-toolkit==12.9.2`, numpy 2.1.3, scipy 1.18.1, astropy 8.0.2, sep 1.4.1. | Carries over unchanged; the host zip reuses the bench kit's setup approach. Real-GPU numbers only exist once Justin runs the bench; nothing has run on a real GPU yet. |
| Web viewer | `backend/app/webapp.py` serves the Expo web export (`backend/app/static/webapp`, 6.3 MB) for `/`, `/login`, `/signup`, `/party/...` with a same-origin marker; it works on any host/IP with no code change. The web UI can pick files and upload (`mobile/app/(tabs)/capture.tsx`, DocumentPicker + `fetch`). | Carries over. |
| ASIAIR logic | Phone app: `mobile/src/asiair/{discovery,sync,watch,uploadQueue,streamUpload,names,listing,connection,fits}.ts` (2,859 lines). Desktop bridge: `bridge/stacktogether_bridge/` (336 lines: `watch.py`, `cli.py`, `config.py`, `upload.py`), uses `smbclient`, guest login, `mode="rb"`; it talks to the legacy `/api/uploads`, reads whole files into memory and has no tests. | PORT the logic of the TS files to Python on the bridge's smbprotocol/smbclient stack (never the Windows SMB client). Upload through the engine's resumable stream API, not `/api/uploads`. |
| Resumable upload API | `engine_routes.py`: `POST /api/stacks/{id}/subs/stream` (json `upload_id, filename, size, rig, rig_id, frame_type, restart, job_id`), `PUT .../stream/{token}` (header `Upload-Offset`, 409 + server offset on mismatch), `POST .../stream/{token}/complete`; `STREAM_MAX_BYTES=400 MB`; `upload_id` is the server-side idempotency key (max 128 chars). Multipart fallback `POST /api/stacks/{id}/subs`. | The uploader and the host's own ingest use these as they are. |
| Tests | `backend/tests/` 60 files, sqlite, session-temp `DATA_DIR`, auto cleanup; `mobile/test/asiair*.test.ts`, `smbResilience`, `queueProbe` are the behaviour specs to port. | Reuse the harness. |

Not in the pushed repo (excluded on purpose): the ZWO/Sky-Watcher default-rig photos (branch `default-rig-picture`, never merged),
all unmerged work branches, `data/`, FITS, IPAs/APKs, keystores, tunnel credentials. See section 12.

## 2. Product scope

### P1-lite (the alpha: Windows Fri Dec 4, Mac signed CPU Sun Dec 6, Metal Mon Dec 7)
KEEP: local API in single-host mode; CUDA stacking with CPU fallback (`STACK_BACKEND=auto`); all data in one local folder with a
disk cap from config; the web viewer; the host page; LAN mode reached by IP with the address + QR on the start page; a bundled
cloudflared quick tunnel as an on/off option; ASIAIR auto-connect and auto-pull (host side); the guest uploader (same zip,
uploader mode); the security basics in section 8; CI build + CPU smoke test; a portable zip (Windows `setup.bat` +
`start_host.bat`; Mac `.app`).

### P2 (cut from the alpha, later phases)
Tray app; Inno Setup installer; auto-update; Windows code signing (a purchase, needs Justin's OK); mDNS names for the host;
crash reporting; disk-cap UI; the phone-app host-address field / invite deep link (NO mobile build of any kind until Justin
says so); any central/directory service; named or per-host tunnels and DNS (need Justin's OK); Linux; calibration-frame
ingest from the ASIAIR (lights only in the alpha); a `pull tonight's older frames` button.

## 3. CONTRACTS

Everything an agent needs to code against another agent's work without waiting for it. Code blocks are normative: `core`
copies them verbatim into `host/contracts/` in its first PR (target Mon Nov 30), and nobody edits them except by a
`CONTRACT CHANGE` PR. `API_VERSION = 1`.

### 3.1 Folder layout (repo)

```
backend/                      existing server + engine (shared)
bridge/                       existing read-only bridge (reference; the asiair agent ports it, does not edit it)
host/                         NEW. Python package root; add the repo's host/ parent to PYTHONPATH ("import host.core")
  __init__.py
  contracts/                  OWNER core. Frozen interfaces + dataclasses (3.4). Importable by everyone.
  core/                       OWNER core. Host app, API, storage, auth, invites, config, disk cap, stubs, entry points
  asiair/                     OWNER asiair. AsiairSource implementation (discovery, SMB, watch, pull, seen-store)
  uploader/                   OWNER uploader. Uploader implementation + uploader-mode entry + status page
  network/                    OWNER network. LAN bind, address/QR, cloudflared quick-tunnel manager
  web/                        OWNER webui. Host page static files (served by core at /host/)
  platform/                   OWNER win-pkg (windows.py, __init__ factory) and mac-pkg (macos.py); `fake.py` + contract tests: core
  tests/                      each owner puts tests in host/<area>/tests/; cross-area tests in host/tests/ (core)
packaging/windows/            OWNER win-pkg (setup.bat, setup.ps1, start_host.bat, start_uploader.bat, build script, README)
packaging/mac/                OWNER mac-pkg
.github/workflows/windows.yml OWNER win-pkg
.github/workflows/mac.yml     OWNER mac-pkg
.github/workflows/ci.yml      OWNER core (Linux unit tests)
backend/app/engine/{gpu,align,debayer,integrate}.py, backend/tests/fake_*  OWNER metal (stacker backend only)
backend/app/engine/{session,heavy}.py, backend/app/{db,storage,config,security,main,webapp}.py  OWNER core (host-mode changes only, behind HOST_MODE)
docs/host-app/                OWNER GDL (DESIGN.md); briefs in docs/host-app/briefs/
```

### 3.2 Runtime folders (on the host machine)

Root (`STARPARTY_HOME`; env var overrides everything):
- Windows: `%LOCALAPPDATA%\StarPartyHost` (e.g. `C:\Users\<you>\AppData\Local\StarPartyHost`)
- macOS: `~/Library/Application Support/StarPartyHost`
- Linux/tests: `~/.local/share/StarPartyHost`

```
<root>/config.json            non-secret settings (3.5). Created with defaults on first start.
<root>/secrets.json           host_key, jwt_secret (random, 32 bytes urlsafe each). Never logged, never in config.json.
<root>/logs/host.log          rotating, 5 x 5 MB, secrets and invite tokens redacted
<root>/uploader/              uploader-mode state: config.json, secrets.json (device token), sent-sha256.txt, queue.json
<root>/asiair-seen.json       AsiairSource seen-store (3.4)
<data_dir>/                   default <root>/data; config `data_dir` may point at another drive
   db/host.sqlite             users, parties, devices, invites
   objects/                   local storage backend (storage.py keys -> files; rig photos etc.)
   stacks/<stack_id>/         engine stacks (incoming/, cache/, outputs/ ...), exactly as the server writes them
   spool/asiair/              frames pulled from an ASIAIR before they are accepted by the sink (deleted by the app once accepted)
   cache/
```
All writes by the app go under `<root>` or `<data_dir>`. Nothing else on the disk is written (the only exception is the
OS temp folder for transient files, which must be inside `<data_dir>/spool` or `<root>` when the app can choose).

### 3.3 Network, ports and binding (exact)

- Default port **8741**. One port for everything: API, viewer, host page. Precedence, highest first:
  1. environment variable `STARPARTY_PORT` (empty or whitespace is ignored)
  2. `config.json` field `port`
  3. **8741**
  An invalid `STARPARTY_PORT` is an error. It does not fall through to 8741, so a bad override cannot land on the default port.
  An invalid `port` in the config file falls back to 8741 with a log line (3.5).
- If that port is already in use, the app exits within 5 seconds. It does not hang, and it does not try another port.
  The message is: `Port <n> is in use. Set STARPARTY_PORT or change the port in config.json.`
- `port_fallback` in config defaults to **false**. When it is **true** it applies to whatever source set the port, including
  `STARPARTY_PORT`. The window is `port+1` through `port+10` (the requested port is tried first). The chosen port is
  reported on the console, in `GET /health` as `network.port` (the same handler as `GET /host/api/health`), in `GET /host/api/status` as `network.port`,
  and on the start page (`GET /host/`). If all 11 are busy, the app still exits within 5 seconds and the message names
  `STARPARTY_PORT` and `config.json`. The app never silently picks another port.
- Port `0` means the OS picks a free port (tests and tools). It is not the installed default. Fallback is not applied to port 0.
  Tests must not bind **8741** (it is already in use on the QA machine); they use port 0 or another free port.
- Default bind: **`127.0.0.1:8741` only**.
- LAN mode ON adds exactly one more socket: **`<chosen LAN IPv4>:8741`** (same port). Never `0.0.0.0`, never IPv6, never
  a public interface address. The chosen address is one of `Platform.lan_addresses()` (private ranges only:
  10/8, 172.16/12, 192.168/16, 169.254/16 excluded unless it is the only one and the user picks it).
  LAN mode OFF closes that socket again without restarting the app.
- Quick tunnel (when ON): `cloudflared tunnel --no-autoupdate --url http://127.0.0.1:<port> --metrics 127.0.0.1:<metrics>`.
  The metrics port is config `tunnel.metrics_port`. Unset (`null`) means ephemeral: the OS picks a free port on `127.0.0.1`.
  The status key is `tunnel.metrics_port` (null while it is still ephemeral and not bound). The public URL is parsed from
  cloudflared's output with `https://[a-z0-9-]+\.trycloudflare\.com`.
- ASIAIR SMB port, highest first: `STARPARTY_ASIAIR_SMB_PORT`, then config `asiair.smb_port`, then **445**.
- Uploader status port, highest first: `STARPARTY_UPLOADER_PORT`, then config `status_port` (or `uploader.status_port`), then **8742**.
- IMPORTANT: tunnel traffic reaches the app from `127.0.0.1`. So loopback is NOT trusted. Host-admin routes (`/host/api/*`
  except the public ones in 3.6) reject any request that carries `Cf-Connecting-Ip`, `Cf-Ray`, `Cf-Visitor` or
  `X-Forwarded-For`, or whose `Host` header is not one of: `127.0.0.1:<port>`, `localhost:<port>`, `<lan ip>:<port>` (only in
  LAN mode). Every other route needs a valid token (section 8). The tunnel hostname is an allowed `Host` only for the
  non-admin routes.
- No UPnP, no router port mapping, no firewall rule creation, no registry keys, no services, no scheduled tasks, ever
  (section 8, "No system changes").
- Uploader mode binds nothing except its status page on **`127.0.0.1`**. Default port **8742**. Precedence, highest first:
  1. environment variable `STARPARTY_UPLOADER_PORT` (empty or whitespace is ignored)
  2. config `uploader.status_port`
  3. **8742**
  An invalid `STARPARTY_UPLOADER_PORT` is an error. It does not fall through to 8742.
  If that port is already in use, the uploader exits within 5 seconds. It does not hang, and it does not try another port.
  The message is: `Port <n> is in use. Set STARPARTY_UPLOADER_PORT or change status_port in config.json.`
  Port `0` lets the OS pick a free port. Tests must not bind **8741** or **8742**.

### 3.4 Python interfaces (`host/contracts/`)

```python
# host/contracts/__init__.py
API_VERSION = 1

# host/contracts/types.py
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, ContextManager, Literal, Optional, Protocol

FrameType = Literal["light", "flat", "dark", "bias", "darkflat"]
DiscoveryVia = Literal["manual", "hotspot", "bonjour", "mdns", "gateway", "subnet"]

@dataclass(frozen=True)
class PulledFrame:
    """One finished frame, copied off the ASIAIR into the spool (or a local folder), whole and hashed."""
    local_path: Path          # under <data_dir>/spool/asiair/ (or the folder-ingest source for local mode, read-only)
    name: str                 # original file name
    size: int
    sha256: str               # hex of the full content. THE dedupe key.
    frame_type: FrameType     # decided by 3.9 (lights only reach the sink in the alpha)
    remote_key: str           # "<share>/<relative path>" or the local path; display + prefilter only
    mtime: float              # remote mtime, seconds since epoch
    rig: str = "default"

class SinkError(Exception):
    """Base. Never carries a secret."""
class SinkRetryable(SinkError):
    """Network down, server busy, 5xx, 429, disk full on host: try again later. `retry_after_s` may be set."""
    def __init__(self, msg: str, retry_after_s: float | None = None): super().__init__(msg); self.retry_after_s = retry_after_s
class SinkRejected(SinkError):
    """Permanent for this frame (not FITS, too big, party closed, invite revoked): do not retry; show msg."""

@dataclass
class SinkStatus:
    queued: int = 0
    uploading: int = 0
    uploaded: int = 0             # distinct sha256 accepted this install (survives restart via the sent-store)
    failed: int = 0
    bytes_sent_current: int = 0
    bytes_total_current: int = 0
    last_ok_at: Optional[float] = None
    last_error: Optional[str] = None   # plain words, no secrets
    paused_reason: Optional[Literal["disk_full", "server_unreachable", "invite_invalid", "user"]] = None

class FrameSink(Protocol):
    """Where pulled frames go. Two implementations: core.LocalIngest (host, in-process engine call) and
    uploader.HttpUploader (guest, HTTP to a host). Both: idempotent per sha256, a second accept() of the same sha256 is a no-op."""
    def accept(self, frame: PulledFrame) -> None: ...          # may block or enqueue; raises SinkRetryable/SinkRejected
    def status(self) -> SinkStatus: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...

# host/contracts/asiair.py
@dataclass
class AsiairStatus:
    state: Literal["idle", "searching", "connected", "reconnecting", "error"] = "idle"
    address: Optional[str] = None            # "10.0.0.1" or "192.168.1.50"
    via: Optional[DiscoveryVia] = None
    share: Optional[str] = None              # the active share, e.g. "EMMC Images"
    shares: list[str] = field(default_factory=list)
    frames_seen_new: int = 0                 # new lights detected this session
    frames_pulled: int = 0                   # lights copied off the ASIAIR this session
    frames_skipped_calibration: int = 0
    frames_skipped_duplicate: int = 0
    last_frame_at: Optional[float] = None    # when the last frame was pulled (epoch s)
    current_file: Optional[str] = None
    current_bytes: int = 0
    current_total: int = 0
    reconnect_attempt: int = 0
    next_retry_in_s: Optional[float] = None
    paused_reason: Optional[Literal["disk_full", "user"]] = None
    last_error: Optional[str] = None         # plain words: "Cannot see an ASIAIR on this network. Join its Wi-Fi (ASIAIR_...) or check the address."
    steps: list[dict] = field(default_factory=list)  # last discovery steps: {"method","host","ok","detail"}

class AsiairSource(Protocol):
    """Read-only. Implementations may only read: no write/delete/rename/mkdir/marker/settings call on the share (section 8)."""
    def start(self, sink: FrameSink, manual_host: Optional[str] = None) -> None: ...   # "Connect to ASIAIR": discover, pick share, watch, pull, reconnect forever until stop()
    def stop(self) -> None: ...
    def status(self) -> AsiairStatus: ...
    def pause(self, reason: str = "user") -> None: ...    # core calls pause("disk_full")/resume() on the cap
    def resume(self) -> None: ...

# host/contracts/network.py
@dataclass
class LanInfo:
    enabled: bool = False
    addresses: list[str] = field(default_factory=list)   # candidates (private IPv4)
    chosen: Optional[str] = None
    url: Optional[str] = None                            # "http://192.168.1.20:8741"
@dataclass
class TunnelInfo:
    state: Literal["off", "starting", "up", "error"] = "off"
    url: Optional[str] = None                            # "https://xxxx.trycloudflare.com"
    error: Optional[str] = None
    restarts: int = 0

class NetworkManager(Protocol):
    def bind_addresses(self) -> list[tuple[str, int]]: ...                  # always includes ("127.0.0.1", port)
    def set_lan_mode(self, enabled: bool, address: Optional[str] = None) -> LanInfo: ...
    def lan_info(self) -> LanInfo: ...
    def start_tunnel(self) -> TunnelInfo: ...                                # non-blocking; state "starting" until URL parsed
    def stop_tunnel(self) -> TunnelInfo: ...
    def tunnel_info(self) -> TunnelInfo: ...
    def invite_links(self, token: str) -> dict[str, Optional[str]]: ...      # {"lan": "...|None", "tunnel": "...|None"}: f"{base}/join?invite={token}"
    def qr_svg(self, text: str) -> str: ...                                  # self-contained SVG, no network, no PIL dependency required

# host/contracts/uploader.py
@dataclass(frozen=True)
class UploadTarget:
    base_url: str          # "http://192.168.1.20:8741" or "https://xxxx.trycloudflare.com"
    invite_token: str      # "spi_..." (3.7); redeemed once for a device token
class Uploader(FrameSink, Protocol):
    def configure(self, target: UploadTarget) -> None: ...                   # redeems the invite (POST /host/api/public/redeem), stores the device token under <root>/uploader/
    def target(self) -> Optional[UploadTarget]: ...
    def retry_failed(self) -> None: ...

# host/contracts/platform.py
@dataclass(frozen=True)
class LanAddress:
    ip: str; iface: str; netmask: str; is_private: bool
@dataclass(frozen=True)
class DownloadSpec:
    url: str; sha256: str; archive: Literal["none", "tgz", "zip"]; member: Optional[str]; filename: str

class SleepGuard(Protocol):
    def release(self) -> None: ...

PLATFORM_API_VERSION = 1
class Platform(Protocol):
    name: Literal["windows", "macos", "linux"]
    def root_dir(self) -> Path: ...                         # 3.2 default, honouring STARPARTY_HOME
    def logs_dir(self) -> Path: ...
    def cloudflared_path(self) -> Optional[Path]: ...       # <app>/bin/cloudflared(.exe) if present; None if not installed
    def cloudflared_download(self) -> DownloadSpec: ...     # pinned release + sha256; used by setup scripts, never at runtime without the user pressing the tunnel toggle
    def prevent_sleep(self, reason: str) -> SleepGuard: ... # Windows SetThreadExecutionState; macOS `caffeinate -i -w <pid>`
    def lan_addresses(self) -> list[LanAddress]: ...
    def default_gateway(self) -> Optional[str]: ...
    def wifi_ssid(self) -> Optional[str]: ...               # None when unknown (no admin rights, no Wi-Fi)
    def firewall_hint(self, port: int) -> Optional[str]: ... # plain text shown on the host page; NEVER changes the firewall
    def local_network_hint(self) -> Optional[str]: ...      # macOS Local Network permission text, else None
    def open_browser(self, url: str) -> None: ...
    def free_disk_bytes(self, path: Path) -> int: ...
    def available_memory_bytes(self) -> Optional[int]: ...
    def file_lock(self, path: Path) -> ContextManager[None]: ...   # cross-process exclusive lock (replaces fcntl.flock)
    def atomic_replace(self, src: Path, dst: Path) -> None: ...    # os.replace with retry on Windows PermissionError (5 x 100 ms)
    def default_max_concurrent_stacks(self) -> int: ...             # Windows: 2; macOS (16 GB unified): 1
    def gpu_backends(self) -> list[str]: ...                        # preference order for STACK_BACKEND=auto: windows ["cuda","cpu"]; macos ["metal","cpu"]

# factory: host/platform/__init__.py  ->  get_platform() -> Platform   (selects by sys.platform; env STARPARTY_PLATFORM=fake in tests)
```
`host/platform/fake.py` (core) is the reference implementation for tests; `host/tests/test_platform_contract.py` (core) is
parametrized over every implementation. A real implementation must pass it on its own OS in CI.

### 3.13 Entry points and factories (so packages plug in without importing each other)

Each owner exposes ONE factory in its package `__init__.py`; `core` calls it and falls back to its own stub (`host/core/stubs.py`) when
the import or the call raises `ImportError`/`NotImplementedError` (so `core` works before the others land, and `HOST_STUBS=1`
forces all stubs for UI and QA work).

```python
host.asiair.create_source(config: dict, platform: Platform, data_dir: Path, root: Path) -> AsiairSource      # config = the "asiair" block of 3.5
host.network.create_manager(config: dict, platform: Platform, port: int) -> NetworkManager                    # config = whole config.json
host.uploader.create_uploader(root: Path, platform: Platform, config: dict) -> Uploader                        # root = <root>/uploader
host.platform.get_platform() -> Platform
```
Processes: `python -m host.core.run` (host mode; reads `<root>/config.json`; flags `--root PATH`, `--no-browser`, `--stubs`);
`python -m host.uploader.run` (uploader mode: its status page on 127.0.0.1, port from `STARPARTY_UPLOADER_PORT` else `uploader.status_port` else 8742, `--root PATH`, `--no-browser`). Both print the
URL and keep the console open; Ctrl-C stops cleanly. Environment: `STARPARTY_HOME` (root), `STARPARTY_PLATFORM=fake` (tests),
`HOST_MODE=1` (set by `host.core.run`, switches the backend into host mode), `STACK_BACKEND` (from config).
Python 3.12; dependencies pinned in `host/requirements-host.txt` (core owns; OS-specific extras in `packaging/<os>/requirements-*.txt`).

### 3.5 Config schema (`<root>/config.json`, JSON, `schema_version: 1`)

```json
{
  "schema_version": 1,
  "port": 8741,
  "port_fallback": false,
  "data_dir": null,
  "disk_cap_gb": 100,
  "min_free_gb": 5,
  "lan_mode": false,
  "lan_address": null,
  "tunnel": {"enabled": false, "metrics_port": null},
  "stack_backend": "auto",
  "max_concurrent_stacks": null,
  "party": {"name": null, "target": null},
  "asiair": {
    "enabled": true,
    "manual_host": null,
    "scan_interval_s": 12,
    "settle_polls": 3,
    "settle_interval_s": 2.0,
    "settle_max_wait_s": 120,
    "backfill_minutes": 10,
    "folder_fallback": null,
    "smb_port": null,
    "backoff_s": [1, 2, 4, 8, 16, 30, 60]
  },
  "limits": {"max_upload_mb": 400, "allowed_ext": [".fit", ".fits", ".fts"], "member_uploads_per_min": 60, "invite_default_ttl_min": 240, "invite_max_ttl_min": 10080, "invite_default_max_uses": 10, "guest_session_days": 7},
  "uploader": {"target": null, "source": "asiair", "folder": null, "status_port": null}
}
```
Rules: unknown keys are kept and ignored; invalid values fall back to the default with a log line; `disk_cap_gb: 0` = no
cap (still honours `min_free_gb`); `max_concurrent_stacks: null` = `Platform.default_max_concurrent_stacks()`;
`stack_backend` is passed as `STACK_BACKEND`; `folder_fallback` is the advanced local folder/USB path (read-only).
`port_fallback` defaults to false (3.3) and is not a host-page key. The
file is written atomically; the host page may change only `lan_mode`, `lan_address`, `tunnel.enabled`, `party`, `asiair.manual_host`, `asiair.enabled`.

### 3.6 HTTP API

JSON everywhere; errors are `{"detail": "plain words"}` (FastAPI style) with the status codes below. Base = any of the bind
addresses on port 8741. "Admin" = host admin auth (cookie `sp_host` or `Authorization: Bearer <host_key>`, section 8) and the
tunnel-header/`Host` checks of 3.3. "Public" = no auth, rate limited **per invite or device token** (30 req/min) with a **global ceiling of 300 req/min** (429 + `Retry-After`). A request with no token is keyed by address: on the tunnel listener (loopback, with `Cf-Connecting-IP`) that header is the key, and on the LAN listener the client IP is the key, so tunnel guests do not share `127.0.0.1`. Redeem is 10/min per invite token with a global ceiling of 100/min.
"Member" = existing token auth (`Authorization: Bearer <device token or JWT>` or cookie `st_session`).

| Method + path | Auth | Request | Response |
|---|---|---|---|
| `GET /health` | public | - | Same handler as `GET /host/api/health`. `{"ok": true, "app": "starparty-host", "version": "0.1.0", "api_version": 1, "mode": "host", "network": {"port": 8741}}`. `network.port` is the bound port. |
| `GET /host/api/health` | public | - | Same handler as `GET /health`, including `network.port`. |
| `POST /host/api/session` | public (3 failures/min per IP) | `{"key": "<host_key>"}` | 200 sets `sp_host` cookie (HttpOnly, SameSite=Strict, Path=/host, 12 h) + `{"ok": true}`; 401 bad key |
| `POST /host/api/logout` | admin | - | `{"ok": true}` |
| `GET /host/api/status` | admin | - | HostStatus (below) |
| `GET /host/api/party` | admin | - | `{"party": {"id": 1, "name": "...", "stack_id": "ab12...", "target": "M42", "status": "open", "members": 3}\|null}` |
| `PUT /host/api/party` | admin | `{"name": "Friday party", "target": "M42"}` (creates the host party + stack if none) | same as GET |
| `POST /host/api/party/end` | admin | - | `{"ok": true}` (party closes; invites stop working) |
| `POST /host/api/asiair/connect` | admin | `{"manual_host": null\|"10.0.0.1"}` | 202 + AsiairStatus |
| `POST /host/api/asiair/disconnect` | admin | - | AsiairStatus |
| `GET /host/api/asiair` | admin | - | AsiairStatus |
| `POST /host/api/network/lan` | admin | `{"enabled": true, "address": null\|"192.168.1.20"}` | `{"lan": LanInfo}` (409 + reason if no private address) |
| `POST /host/api/network/tunnel` | admin | `{"enabled": true}` | `{"tunnel": TunnelInfo}` (202 while starting) |
| `GET /host/api/qr?text=...` | admin | text <= 512 chars | `image/svg+xml` |
| `POST /host/api/invites` | admin | `{"label": "Sam", "ttl_minutes": 240, "max_uses": 10}` (all optional) | 201 `{"id": "inv_...", "token": "spi_...", "label": "Sam", "expires_at": "2026-12-04T23:10:00Z", "max_uses": 10, "uses": 0, "links": {"lan": "...\|null", "tunnel": "...\|null"}}`. The token is returned ONLY here. |
| `GET /host/api/invites` | admin | - | `{"invites": [{"id", "label", "created_at", "expires_at", "max_uses", "uses", "revoked": false, "state": "active\|expired\|revoked\|exhausted", "revoke_url": "/host/api/invites/inv_..."}]}` (no tokens). `revoke_url` is the button hook. |
| `DELETE /host/api/invites/{id}` | admin | - | `{"ok": true}`; the invite and every device token created from it stop working at once. The host page calls `starpartyHost.revokeInvite(id)`, which sends this DELETE with the `sp_host` cookie. |
| `GET /join?invite=<token>` | public | - | HTML page with a Join button. Does not redeem, so a link-preview bot does not use a slot. |
| `POST /join` | public | form `invite` | redeems for a browser guest: sets `st_session` cookie, 302 to `/party/<party_id>` (the existing viewer). 410 page "This invite is no longer valid" if not valid. |
| `POST /host/api/public/redeem` | public (10/min per invite token, global ceiling 100/min) | `{"token": "spi_...", "device_name": "Sam's laptop"}` | 200 `{"token": "<device token>", "user": {"id": 2, "display_name": "Sam's laptop"}, "party_id": 1, "stack_id": "ab12...", "expires_at": "..."}`; 404 unknown token; 410 expired/revoked/exhausted/party ended (same generic message for all four, `reason` field carries which: `expired\|revoked\|exhausted\|party_ended`) |
| `GET /host/` | none (static page; it asks for the host key) | - | the host page (`host/web/static/index.html`) |
| `GET /api/health` | public | - | existing |
| Existing, UNCHANGED, Member auth: `GET /api/stacks`, `GET /api/stacks/{id}`, `GET /api/stacks/{id}/live/preview.jpg`, `/live/full.jpg`, `/outputs/{kind}`, `GET /api/parties`, `GET /api/parties/{id}`, `POST /api/parties/{id}/join`, `POST /api/stacks/{id}/subs` (multipart `file, rig, frame_type, upload_id`), `POST /api/stacks/{id}/subs/stream`, `PUT /api/stacks/{id}/subs/stream/{token}` (`Upload-Offset`), `POST /api/stacks/{id}/subs/stream/{token}/complete`, `/ws/parties/{id}` | Member | per `docs/STAR_PARTY.md`, `engine_routes.py` | as today |
| Disabled in host mode (404): `POST /api/auth/signup`, `/api/pair*`, admin routes (`/api/admin/*`), legacy `/api/uploads*`, `/api/targets*` pipeline routes | - | - | - |

**Uploads (what the uploader and the host's own ingest use):** `upload_id` = the frame's `sha256` hex (64 chars). Flow:
`POST /api/stacks/{stack_id}/subs/stream` `{"upload_id": "<sha256>", "filename": "...", "size": N, "rig": "default", "frame_type": "light"}`
returns `{"token", "offset", "size"}` (offset > 0 = resume); then `PUT .../stream/{token}` with header `Upload-Offset: <offset>` and a body chunk
(chunk size 4 MiB; 409 with `{"offset": n}` means continue from n); then `POST .../complete`. A second upload with the same
`upload_id` is folded into one sub by the server. Limits on the host: size 1 B..`limits.max_upload_mb`
(413), first block must be a FITS header `SIMPLE  =` (415), extension in `limits.allowed_ext` (415), disk cap (507, below).

HostStatus (`GET /host/api/status`):
```json
{
  "version": "0.1.0", "api_version": 1, "uptime_s": 1234, "mode": "host",
  "party": {"id": 1, "name": "Friday party", "stack_id": "ab12cd34ef56", "status": "open", "members": 3},
  "backend": {"requested": "auto", "active": "cuda", "gpu_name": "NVIDIA GeForce RTX 4060 Laptop GPU", "reason": null, "max_concurrent_stacks": 2},
  "storage": {"data_dir": "C:\\Users\\x\\AppData\\Local\\StarPartyHost\\data", "used_bytes": 1234567890, "cap_bytes": 107374182400, "free_bytes": 500000000000, "full": false, "full_reason": null},
  "network": {"port": 8741, "lan": {"enabled": true, "addresses": ["192.168.1.20"], "chosen": "192.168.1.20", "url": "http://192.168.1.20:8741"},
              "tunnel": {"state": "up", "url": "https://abc-def.trycloudflare.com", "error": null, "restarts": 0, "metrics_port": null},
              "hints": {"firewall": "Windows may ask to allow Star Party Host on private networks. Click Allow access.", "local_network": null}},
  "asiair": { "...AsiairStatus as in 3.4..." },
  "ingest": {"frames_pulled": 12, "frames_uploaded": 12, "frames_received_from_guests": 30, "last_frame_at": 1796350000.0, "queue": 0, "paused_reason": null, "last_error": null},
  "stacks": [{"stack_id": "ab12cd34ef56", "party_id": 1, "subs": 42, "preview_url": "/api/stacks/ab12cd34ef56/live/preview.jpg"}]
}
```
`backend.active` is `cpu|cuda|metal`; `reason` is why a requested GPU is not in use (plain words). Timestamps are epoch seconds in
`ingest`/`asiair`, ISO-8601 UTC strings in `invites`.
`network.port` is the port that was actually bound (console, `GET /health` and `GET /host/api/health` field `network.port`, status, and the start page). With `port_fallback: true` it may be higher than the requested port, including when `STARPARTY_PORT` set that port (3.3). `tunnel.metrics_port` is null when the metrics port is ephemeral.

### 3.7 Invite tokens (exact)

- Format: `spi_` + base64url (no padding) of 24 random bytes = 36 chars total, e.g. `spi_Zk3x...`. Generated with `secrets.token_bytes(24)`.
- Stored only as `sha256(token)` hex plus metadata (`id`, `label`, `party_id`, `created_at`, `expires_at`, `max_uses`, `uses`, `revoked_at`). Never logged.
- Expiry uses `expires_at` only: `expires_at = created_at + ttl_minutes`; default 240 min, minimum 5, maximum 10,080 (7 days); out of range is a 422. A redeem is expired when `now >= expires_at`. Tests set the clock with `STARPARTY_TEST_NOW` (ISO-8601). That value is honored only when `STARPARTY_TEST_MODE=1`; otherwise it is ignored.
- `max_uses` default 10, range 1..100. `uses` increments on each successful redeem; at `uses == max_uses` the invite is `exhausted`.
- Revocation: `DELETE /host/api/invites/{id}` (host key: `Authorization: Bearer <host_key>` or the `sp_host` cookie) sets `revoked_at`; effective immediately for new redeems AND it revokes the device tokens issued from it (the guest's next request gets 401). The host page button hook is `starpartyHost.revokeInvite(id)` and each list row's `revoke_url` is that same path. Ending the party (`POST /host/api/party/end`) behaves like revoking all invites of that party.
- A redeem creates a local guest user (`display_name` = `device_name`, `share_consent=true`; `users.email` is a non-login placeholder because the column is required), a `Device` token (256-bit `secrets.token_urlsafe(32)`, stored hashed) that expires after `guest_session_days` (7), and joins the party. Redeeming does not extend the invite's own expiry.
- Host mode (`HOST_MODE=1` and a sqlite `DATABASE_URL`) writes that invite, the device token hash, and revocations into sqlite. The engine stream auth reads `devices.token_hash`, so a guest can stream a FITS with no extra insert. Invites, device tokens and revocations survive a process restart. Without those env vars the book stays in memory (unit tests).
- Failure responses are the generic text "This invite is no longer valid" for expired/revoked/exhausted/party-ended (HTTP 410), "Unknown invite" (404) for a token that never existed; same timing for both.

### 3.8 Dedupe (exact)

- Dedupe key = **sha256 of the full file content** (hex, lowercase). File name, size and mtime are only a cheap pre-filter: a remote entry with the same
  `(share, path, size, mtime_ns)` as a known entry is skipped without being read; a different size or mtime is re-read and hashed; if the hash is already
  known it is counted in `frames_skipped_duplicate` and never copied to the sink.
- AsiairSource seen-store `<root>/asiair-seen.json`: `{"by_key": {"<share>/<path>|<size>|<mtime_ns>": "<sha256>"}, "baseline": ["<remote_key>", ...]}`, written atomically after each frame.
- Uploader sent-store `<root>/uploader/sent-sha256.txt`: append-only, `fsync` after each line, **written only after the host answered `complete` with 2xx**. Each line is `host<TAB>party_id<TAB>sha256` (QA F-06), so the same frame can be sent to a different host or party. A bare sha256 line from an older file is migrated onto the saved session's host and party id. Loaded into a set at start (not re-read per file).
- Server side: `upload_id = sha256`, so a retry after a lost `complete` response is folded into the same sub.

### 3.9 Light identification (exact)

For a candidate file (path is share-relative with `/`; the header is read with a read-only open of the first 5,760 bytes = 2 FITS blocks, before the full pull):

1. **Never a frame (skip, header ignored):** extension not `.fit/.fits/.fts`; name starts with `.`; any path segment (case-insensitive) in `{preview, previews, stack, stacked, master, masters}` or the name starts with `preview`, `stacked`, `stack_`, `master`. (Derived products, not captures. Same as `names.ts` SKIP rules.)
2. **Header decides when it is recognized.** `IMAGETYP` (or `FRAME`) case-insensitive, trimmed: starts with `light` -> light; `dark flat`/`flat dark` -> darkflat; `dark` -> dark; `flat` -> flat; `bias` or `offset` -> bias; starts with `master` -> skip; anything else (`Snapshot`, `Preview`, empty, missing, unreadable header) -> not recognized, go to 3.
3. **Fallback = the folder and name rules** of `mobile/src/asiair/names.ts` (`isLightPath`, `calibrationKindOf`), which are a superset of `bridge/.../watch.py:is_light_name`: skip folders `dark, darks, flat, flats, bias, biases, darkflat(s), flatdark(s), dark flats, flat darks`; skip name prefixes `dark, flat, bias, darkflat, flatdark`; everything else with a FITS extension is a light.
4. **Conflict (header says light, folder or name says calibration, or the reverse): the header wins.** Record `type_conflict` once per file in the log and the status `steps`. A conflict never causes a delete or any write to the ASIAIR.
5. In the alpha only `frame_type == "light"` reaches the sink; calibration frames are counted in `frames_skipped_calibration`.
6. Roots watched (read-only): `Autorun/Light`, `Plan/Light`, `Plan` under the active share (as `bridge/watch.py:iter_share` and `names.ts:LIGHT_ROOTS`), `Autorun/Light` first.

### 3.10 Partial-file rule (exact)

A file is pulled only when ALL hold, checked by polling its `stat` (read-only):
- size > 0 and **size and mtime identical on `settle_polls` = 3 consecutive observations spaced `settle_interval_s` = 2.0 s apart** (i.e. unchanged across a 4 s window; counters reset on any change);
- size is a whole number of 2,880-byte FITS blocks;
- when the header parses, size equals what the header promises (NAXIS x BITPIX/8, padded to 2,880) (`mobile/src/asiair/fits.ts:expectedFitsSize`);
- after the copy, the local size equals the remote size and the remote `stat` is unchanged (else discard the spool file and retry next scan).
Note: a frame is still partial until **3 polls 2.0 s apart** show the same size and mtime, `size % 2880 == 0`, and (when the header parses) the size equals the header-promised size.
If it is still changing after `settle_max_wait_s` = 120 s it is deferred (status says "still being written") and checked again on the next scan (`scan_interval_s` = 12 s). Baseline: at the first connect of a party, frames already on the share with `mtime < connect_time - backfill_minutes (10 min)` are recorded as `baseline` (never pulled); newer ones are pulled. Resume after a link drop re-reads the partial spool file from the byte already held when remote size+mtime are unchanged, else starts over.

### 3.11 Disk cap and disk-full behaviour (exact)

`used_bytes` = size of `<data_dir>` (recomputed at most every 30 s; incremental on writes), `cap_bytes = disk_cap_gb * 2^30` (0 = none), `free_bytes` from `Platform.free_disk_bytes(data_dir)`.
`storage.full = (cap_bytes > 0 and used_bytes >= cap_bytes) or free_bytes < min_free_gb * 2^30` (min_free_gb default 5).
When full: (1) `AsiairSource.pause("disk_full")` (nothing more is pulled; frames stay unseen on the ASIAIR and are pulled when space returns); (2) uploads from guests get **507** `{"detail": "The host's disk is full. Ask the host to free space."}` and the uploader pauses with `paused_reason="disk_full"` and retries every 60 s; (3) HostStatus `storage.full=true`, `full_reason`, `ingest.paused_reason="disk_full"`, `ingest.last_error` plain words; (4) **nothing is deleted** (no stacks, frames, caches, spool). Host mode DISABLES the 1-day raw-light retention (`engine/raw_retention.py`) and every other automatic deletion of user data. (5) The check re-runs every 30 s; ingest resumes on its own when space is available or the cap is raised in config (reloaded on change). Stacking of frames already received continues.

### 3.13 Connection admission

One policy, in `host/core/http_limits.py` (who may connect) and `host/core/upload_guard.py` (how long a body may run). The server speaks HTTP with `HeaderWatchProtocol` only. httptools is not the HTTP implementation.

| Class | Ceiling or share | Body clock and size | Evicted |
| --- | --- | --- | --- |
| host-loopback | Not in the per-address cap. Counts toward the open-file budget (soft `NOFILE` minus 64, minus the ingest reserve of `INGEST_WORKERS × 4 + 8` for spool, sqlite and logs). Reserve `min(16, budget/8)` so this computer's page can connect. | Host pool 8. Idle 30 s (re-armed on each chunk), total `max(30 min, size/16 KiB/s)`, minimum rate. | Last. Not closed to admit tunnel traffic. |
| signed guest | A token that has been checked, not merely present. The check is one cached hash lookup against the invite book, or one local JWT HMAC, done once per connection or request head and never per body chunk. A junk or unknown bearer is unsigned. The same rule covers HTTP and websockets (header, cookie, or the first auth frame). Tunnel HTTP ceiling is the file budget minus the host reserve (`STARPARTY_TUNNEL_CONN_CAP` overrides). Signed share plans for 48 guests times 3 HTTP connections (poll, upload, keep-alive). Signed upload body slots are a separate pool of about 48, capped at a quarter of the open-file budget. Inside that pool one token may hold about 4 uploads, including across many addresses, and one invite's tokens together leave one guest's slots free so the invite cannot own the pool. A venue Wi-Fi is one address, so signed uploads do not use the per-address cap. Unsigned traffic still does (about 16). A ceiling under 16 keeps half. A frame answered 202 is kept until it is stacked or quarantined for a content reason. EMFILE, ENFILE, ENOSPC and a locked or unopenable database leave the file and retry it with a bounded backoff, including after a restart. Low fd headroom is 503 with Retry-After before the body is read. `unable to open database file` and EMFILE are 503, never 500. | The normal upload clock. No 64 KiB cap. A small body must move about 96 bytes per 30 s, so one late burst cannot buy a second window. | An idle keep-alive, and only after every unsigned and unclassified connection is gone. Oldest last activity first, not open time. |
| redeem | `POST /host/api/public/redeem` only. Its own small connection share (about 4) and its own body slots. It does not take the signed-guest reserve. A ceiling under 16 still allows one. A repeat from the same device token, cookie, or client id replaces that guest's token instead of minting another. New redeems allow a burst of about 32, then about 4 a minute, per address and per invite. | About 1 KiB (a real body is about 120 bytes) and a 10 s clock. | Before a signed guest. A new redeem replaces the oldest redeem, so a flood cannot hold the share. |
| unsigned / unclassified | Every other tunnel connection, including a bearer that did not validate, from the moment it is accepted. What is left of the tunnel ceiling after the signed share and the redeem share. | 45 s total. 64 KiB. The phone and the web app split a diag batch under that, so a long batch is several posts instead of a 413. | First. Oldest last activity. An in-flight body is not closed to free a slot; a new one past the share is answered 503, not 500. |
| websocket pending | Upgrade with no validated token yet. Not a signed guest and not part of the unsigned HTTP share. Pending cap 64, and 8 per non-loopback address. The tunnel is one loopback peer, so the total cap is what bounds it. The party handler enforces the 4 s sign-in window after the frame is decoded. | No body. | Not closed to admit HTTP. A full pending pool closes the oldest pending socket, never a signed one. Closed when the window ends or the token is not valid. |
| websocket signed | Token validated from the header, the cookie, or the first `{type:"auth", token}` frame before it counts as a guest. Cap from the file budget, at least 40. One live socket per token; a new socket for that token replaces the old one. | No body. The header timer is cancelled before the protocol switch, so the socket is not cut at 10 s. | Not closed to admit unsigned HTTP or a pending flood. |

### 3.12 Merge order and branches

Integration branch `host-app-alpha` (created from `main`). Each agent works on its own branch and opens a PR into `host-app-alpha`.
Owner -> branch: core `host-core`; asiair `host-asiair`; uploader `host-uploader`; network `host-network`; webui `host-webui`; win-pkg `host-win-pkg`; metal `host-metal` (off `cuda-stacker`@0517182); mac-pkg `host-mac-pkg`.
1. `host-core` skeleton PR first (contracts + stubs + CI, Mon Nov 30). Until it merges, agents code against section 3 in their own area and import `host.contracts` from a local copy of the blocks above.
2. Then in any order as they go green: `host-network`, `host-asiair`, `host-webui`, `host-uploader`, `host-metal` (independent), `host-core` fills (rolling PRs).
3. `host-win-pkg` and `host-mac-pkg` merge last (they package everything) but start now and rebase daily.
No agent edits another agent's owned paths except by rebasing onto `host-app-alpha`. A needed change in another area is a comment on that agent's PR or a `CONTRACT CHANGE` PR.
QA gates Windows first, then Mac (section 10).

## 4. Architecture

```
          host PC/Mac (one process: python -m host.core.run)
  ASIAIR --SMB read-only--> asiair.AsiairSource --PulledFrame--> FrameSink (LocalIngest)
                                                                      |
  guest ASIAIR --> guest laptop (uploader mode): AsiairSource --> HttpUploader --HTTP(S) stream upload--> /api/stacks/{id}/subs/stream
                                                                      v
   FastAPI (backend.app.main in HOST_MODE + host/core routes) --> engine (stacker: cuda/metal/cpu) --> <data_dir>/stacks
   web viewer (SPA at /)   host page (/host/)   NetworkManager (127.0.0.1 [+ LAN ip] [+ cloudflared quick tunnel])
```
Single process, threads (as the engine already does). SQLite, local-files storage. No Postgres, no MinIO, no Docker, no worker process.
GPU: `STACK_BACKEND=auto` resolved through `Platform.gpu_backends()`; at most `max_concurrent_stacks` stacks at once (a semaphore in core; today each stack is its own thread with no queue).

Host's own ingest: `core.LocalIngest` implements `FrameSink` and calls the same engine code path as `upload_sub` for the host's member (no HTTP hop), with the same sha256 idempotency.

## 5. Windows alpha (target TUF Gaming A15, 64 GB, NVIDIA laptop GPU)

- Portable zip like the bench kit: `setup.bat` (one-time, no admin: checks the NVIDIA driver with `nvidia-smi`, Python 3.12 64-bit (3.11/3.13 accepted as in the bench kit; 3.14 not), creates `venv`, installs pinned `requirements-host-win.txt`, downloads the pinned `cloudflared-windows-amd64.exe` (55.5 MB at release 2026.11.2) and verifies its sha256, runs the CUDA check); `start_host.bat` (console window stays open; opens the browser on `http://127.0.0.1:8741/host/#key=...`); `start_uploader.bat` (uploader mode).
- CUDA: `cupy-cuda12x[ctk]==14.2.0` (Windows cp312 wheel 98.8 MB; total first install about 2 GB as the bench kit states) + `cuda-toolkit==12.9.2`; no CUDA Toolkit install. Any RTX 20/30/40-series laptop GPU is covered by CUDA 12.x wheels; the exact TUF GPU model is read at run time and shown in the status (`backend.gpu_name`). Not verified on real hardware yet: Justin's weekend bench run is the first. The 5090/sm_120 check is out of scope.
- Fallback: `STACK_BACKEND=auto` falls back to CPU when CuPy or the driver is unusable, with the reason in the status.
- Unsigned: Windows SmartScreen shows "Windows protected your PC". Document "More info > Run anyway" and "right-click the zip > Properties > Unblock before unzipping" (the bench kit README already does). No signing in the alpha.
- Dual network on the TUF: the host must reach both the ASIAIR and guests. On the ASIAIR hotspot (10.0.0.1) the PC has no internet or venue LAN unless it has Ethernet or the ASIAIR is in Wi-Fi Bridge mode. The README explains the three layouts.
- Windows 11 SMB: the app uses Python `smbprotocol`/`smbclient` (SMB2 guest) so Windows' own SMB client, its insecure-guest-logon block and every Windows setting are irrelevant; nothing in Windows is changed.
- Python-on-Windows fixes (core): `Platform.file_lock`, `Platform.atomic_replace`, `available_memory_bytes`, `_anon_memmap` checked on Windows (delete-on-close + mapped file), UTF-8 console/log, paths with spaces and non-ASCII user names, default temp dir under `<data_dir>/spool`.
- Size: the zip itself is code + SPA only (estimate under 20 MB; win-pkg must report the measured size); first-run downloads are about 2 GB (per bench kit) plus 55.5 MB cloudflared.
- CI: GitHub Actions `windows-latest`: build the zip (artifact), install into a clean temp dir with the CPU backend, run the smoke test (start host, health, create party, upload a small synthetic FITS through the stream API, stack, fetch preview, invite redeem, stop, assert zero leftovers). Private-repo Actions minutes apply (Windows runs count 2x); no GPU on runners.

## 6. Mac alpha (target M1, 16 GB)

- Platform: macOS 14+ arm64, Python 3.12 arm64 bundled, built into `Star Party Host.app` with PyInstaller (`packaging/mac/`). CPU backend first; Metal comes with `host-metal` (STACK_BACKEND=metal). Default `max_concurrent_stacks = 1` on 16 GB unified memory.
- Data folder: `~/Library/Application Support/StarPartyHost`.
- Signing: Developer ID signing + notarization use Justin's existing Apple Developer team, so no purchase. They run on Justin's M1 with `packaging/mac/sign_notarize_local.sh` (login-keychain identity and a notarytool keychain profile). They do not run in GitHub Actions and they do not run on pull requests. The build writes `build_info.json` with `"mac_signing": "unsigned"`. Before the bundle is sealed the copy inside the app becomes `"mac_signing": "signed"` and is never rewritten, so the signature stays valid. The parent `build_info.json` next to the app (outside the bundle) becomes `"mac_signing": "notarized"` only after `notarytool` succeeds and `stapler validate` passes. A failed notarization leaves `"signed"` or `"unsigned"`. The field name is `mac_signing`. No secret ever enters the repo or logs. No App Store, no TestFlight.
- Unsigned/quarantine caveats (document in the README): a downloaded zip gets the quarantine flag; first launch is blocked; open System Settings > Privacy & Security and click "Open Anyway" (on macOS 15 Control-click > Open no longer bypasses Gatekeeper); alternative `xattr -dr com.apple.quarantine "Star Party Host.app"`.
- macOS prompts the user answers themselves: Local Network permission (needed for ASIAIR discovery and LAN mode; if denied discovery fails and the page says how to enable it under Privacy & Security > Local Network), and the firewall "accept incoming connections" prompt. The app makes no system changes (section 8).
- `caffeinate -i -w <pid>` while a party is open, via `Platform.prevent_sleep`.
- CI: `.github/workflows/mac.yml` is manual dispatch only, on `macos-15`. It builds the unsigned app and runs the CPU smoke test. It does not sign. GitHub-hosted runners have no usable Metal/MPS GPU, so the real Metal check runs on Justin's M1.
- Metal (`host-metal`, stacker only): `STACK_BACKEND=metal` for debayer, warp and integrate through the same xp seam as CuPy; PyTorch MPS vs MLX chosen by a short spike (warp needs spline-prefiltered cubic resampling; scipy `affine_transform(order=3, prefilter=False)` on spline coefficients; integrate needs sort/nanmedian along axis 0). float32 parity tolerances vs CPU defined in the brief; CPU fallback stays; `STACK_FAKE_*` shim for tests as for CuPy.

## 7. ASIAIR connect and auto-pull (host page and guest uploader)

UX: a "Connect to ASIAIR" button on the host page and the uploader page. No share paths, no folder setup.
1. **Discovery order** (port of `mobile/src/asiair/discovery.ts`): typed address (advanced field, only if given; `manualOnly` = just that); `10.0.0.1` when `Platform.wifi_ssid()` matches `^ASIAIR[_-]?` or the local IP is in `10.0.0.0/24`; Bonjour/mDNS `_smb._tcp` (Python `zeroconf`), ASIAIR-named services first; `asiair.local`; the default gateway (`Platform.default_gateway()`); a /24 sweep of TCP 445 (32 concurrent, 800 ms probe).
2. **A host counts only when** an SMB **guest** login succeeds **and** at least one share from `ASIAIR_SHARES = ["EMMC Images", "Udisk Images", "Images", "Samba"]` (`mobile/src/asiair/names.ts`) answers a stat. A NAS or PC that answers SMB but has none of those shares is never picked.
3. **Active share:** the eMMC share (`EMMC Images`) unless it has no light roots and `Udisk Images` does; if both have lights, the one whose newest light is newest.
4. **Pull:** poll every `scan_interval_s`, list light roots (read-only), apply 3.9 and 3.10 and 3.8, copy whole files with read-only opens into the spool, hash while copying, hand `PulledFrame` to the sink.
5. **Status** (host page and uploader page): searching / connected / reconnecting, ASIAIR address and how it was found, share, frames pulled, frames uploaded, last frame time, current file and bytes, errors in plain words (`AsiairStatus`, `SinkStatus`).
6. **Reconnect:** on any SMB link error or timeout: state `reconnecting`, retry with `backoff_s` (1, 2, 4, 8, 16, 30, 60 s, then every 60 s), full re-discovery after 3 failed reconnects to the same address, resume the partial file without duplicates.
7. **Folder/USB ingest** (`asiair.folder_fallback`, advanced): same pipeline over a local directory (read-only, `os.scandir` + `open(..., "rb")`).

Two ingest paths:
- **(a) Host pulls from its own ASIAIR** (sink = `core.LocalIngest`).
- **(b) Guest uploader** (`start_uploader.bat` / the app in uploader mode): the guest's laptop sits on the guest's ASIAIR network, runs `AsiairSource`, and `Uploader` sends each new light to the host's party with the invite token over the LAN or the quick tunnel; retries and resumes after drops through the stream API; never sends a frame twice (3.8); state is local only. Status page `http://127.0.0.1:8742/`.

## 8. Security

- **Auth on every request.** Everything except `GET /health`, `GET /host/api/health`, `POST /host/api/session`, `GET /join`, `POST /host/api/public/redeem`, `GET /api/health`, the static host page (`/host/` assets) and the viewer's static files requires a valid token. A test enumerates `app.routes` and fails if a new route is reachable without a token unless it is on this allow-list.
- Host admin key: random 32 bytes (urlsafe) in `secrets.json` (created at first start, file mode user-only where the OS supports it). `start_host` opens `http://127.0.0.1:8741/host/#key=<key>` (fragment, so it is never sent or logged); the page posts it to `/host/api/session` and gets the `sp_host` cookie. The key is never in a URL query, a log or an invite.
- Per-install random `jwt_secret`; the default `dev-only-change-me` is refused in host mode. CORS: `allow_origins` = the bind origins + tunnel origin only, no `*`.
- Upload limits: size (`max_upload_mb`, 413), type (extension + FITS magic, 415), count/rate (HTTP 429 + `Retry-After`, per member), disk (507).
- **Writes only inside `<root>`/`<data_dir>`:** file names from clients are never used as paths (the engine already hashes names); every resolved path is checked to be inside the party folder; no `..`, no absolute paths, no symlink escape (tested).
- Invites expire and can be revoked (3.7). Signup, pairing codes, admin and legacy routes are off in host mode.
- Binding: `127.0.0.1` by default; LAN mode adds only the chosen private LAN IP on the same port (3.3). No `0.0.0.0`.
- **ASIAIR is strictly read-only.** No write, delete, rename, mkdir, marker file, settings or firmware call on the SMB share; files are opened `rb` only; the code path is a thin read-only facade exposing only `stat`, `scandir`, `open(rb)`/`read`; there is no code that calls any other SMB operation. QA proves it with a tripwire test (section 10).
- **No system changes.** `start_host.bat`, `setup.bat`, and the Mac `.app` do NOT create firewall rules, write registry keys, install services or scheduled tasks, change SMB/Windows settings, run as admin, or modify anything outside the unzipped folder, `<root>` and `<data_dir>`. The OS firewall prompt (Windows Defender Firewall "allow access", macOS "accept incoming connections") is the only interaction, and the user answers it themselves. The app only prints/shows a plain-language hint (`Platform.firewall_hint`).
- No telemetry, no phone-home. The only outbound connections: SMB to the ASIAIR (read-only), the user's own guests/host, cloudflared (only when the tunnel toggle is on), and setup-time downloads from pinned URLs with a verified sha256.
- Quick tunnel exposes the host app to the internet at a random URL: every route needs a token, admin routes are refused through the tunnel (3.3), invites are short-lived.

## 9. Carry-over map (measured, `backend/app` at 0517182)

| Carries over UNCHANGED | `engine/` apart from the edits listed under CHANGES (8,777 lines total; the edits touch `session.py` ~3 spots, `heavy.py` 1 function, `gpu.py` by the metal agent); `party_logic.py`, `party_hub.py`, `party_routes.py`, `leaderboard.py`, `serialize.py`, `log_redact.py`, `webapp.py`, static SPA (6.3 MB), `bridge/` (reference) |
|---|---|
| CHANGES | `config.py` (host-mode settings, `HOST_MODE`), `db.py` (SQLite dialect branch for the 11 ALTER/INDEX statements), `storage.py` (local backend), `security.py` (random secret, device-token expiry, invites), `main.py` (HOST_MODE: disable signup/pair/admin/legacy routes, CORS, mount `/host`), `engine/session.py` (fcntl -> `Platform.file_lock`; replace calls), `engine/heavy.py` (`available_mb` via `Platform.available_memory_bytes`), `engine/raw_retention.py` call sites (off in host mode), `engine_routes.py` (limits, disk-full 507, stack concurrency semaphore, FITS magic check; all behind host mode), `engine/gpu.py` (+metal; metal agent) |
| NEW | `host/` (contracts, core, asiair, uploader, network, web, platform), `packaging/`, `.github/workflows/`, `docs/host-app/` |
| NOT SHIPPED | `processing.py`, `worker.py`, `pipeline/` (astrometry.net), `admin_routes.py`, `diag_routes.py` routes (off), `mobile/` (SPA export only), `mac-launcher/`, `deploy/` |

## 10. Phases and QA gate criteria

All gates need: real-size ASIAIR frames (the box has a 52,188,480-byte ASIAIR-format 2600MC light at `/workspace/astro/qa3/late/Light_M42_60.0s_Bin1_gain100_20261121-213012_-10.0C_0013.fit`; `/workspace/astro/samples/engine-20261114/raw` are small 0.6 MB test frames; `backend/tools/cuda_bench/benchmark.py` generates 6248x4176 synthetic frames), a throttled link (`qa/throttle_proxy.py`: TCP proxy that caps each direction, e.g. 2 MB/s and 5 MB/s; QA's `/workspace/astro/web-throttle` export for the web path), tests that clean up their own data (session-temp dirs; `backend/tests/conftest.py` pattern; the app never touches `/workspace/astro/data`), and for every fix a test that fails before and passes after (AGENTS.md).

### P0 (this document + repo + briefs): done when
- `lrldlum/star-party` private, `main`, `host-app-alpha`, `cuda-stacker` pushed; secret audit clean (section 12); DESIGN.md contracts pushed.

### P1-lite gate (Windows first, then Mac), pass when ALL hold:
1. Contracts: every route in 3.6 exists with the stated shapes/status codes; route-auth enumeration test passes; `Platform` contract test passes on the real OS in CI.
2. Install: unzip the artifact into a clean folder, `setup.bat` (or Mac `.app` first launch) then `start_host` gives a healthy `/host/api/health`; the process makes no firewall/registry/service change (inspect with a before/after listing in CI on Windows: `netsh advfirewall firewall show rule name=all` count and `reg query` of the app key unchanged).
3. Real-size upload through a throttled link (2 MB/s, 5 MB/s) of 6 x 52 MB frames via the stream API: all arrive, sha256 matches, one sub each; a drop injected mid-upload resumes from the server offset without re-sending the whole file and without duplicates; stack produced; preview fetchable.
4. Invite: create, redeem (browser `/join` and uploader), expiry (clock-forwarded), revoke (device token 401 after), max_uses, rate limits, generic 410 text. Failure lockouts never drop a live lock. The lock table holds about 4096 live keys; when it is full, further failures share one overflow lock. Public IP locks are keyed by IPv4 /24 or IPv6 /64. RFC 1918, IPv6 ULA (`fc00::/7`), link-local, and loopback (including `::1`) are counted by the exact address. An IPv4-mapped IPv6 address is unmapped to IPv4 first. A hit does not scan the lock table.
5. ASIAIR: against the current `scripts/asiair_sim.py` (real Samba, read-only guest, SMB2). `start` builds the share tree under `ASIAIR_SIM_DIR` (default `/tmp/asiair-sim`), adds `10.0.0.1`, `127.0.0.23` and `127.0.0.22` on `lo`, and runs `smbd`. The main server listens on `10.0.0.1:445` (hotspot) and `127.0.0.23:445` (subnet probe) with shares `EMMC Images`, `Udisk Images`, `Images` and `Samba` (`read only = yes`, `guest ok`). `EMMC Images` holds `Autorun/Light/M13` lights, a `Preview` and a `Stacked` file (both must be skipped), `Autorun/{Dark,Flat,Bias}`, and `Plan/Light/M42` lights. `Udisk Images` holds one HorseHead light. The decoy on `127.0.0.22:445` has only a `Public` share and must never be picked. `stop` kills that smbd and removes the aliases. Discovery picks the sim; calibration and preview are skipped; partial-file rule from 3.10; a mid-pull drop (kill/restart smbd) gives `reconnecting`, backoff, resume, no duplicates.
6. **Read-only tripwire:** `scripts/smb_write_sim.py <port> <dir>` is impacket's `SimpleSMBServer` on `127.0.0.1:<port>`, one writable share named `EMMC Images`, SMB 2.0.2, guest (`setSMBChallenge("")`). It does not record SMB2 commands itself. The test supplies the hook (or a monkeypatched `smbclient`) that records every command. Any CREATE with write/delete/append access, `delete on close`, or any WRITE/SET_INFO/IOCTL(other than read-only queries)/rename fails the test; the share tree hash and mtimes are identical before and after; an AST/grep test forbids `smbclient.(remove|rename|mkdir|rmdir|open_file with non-rb)` in `host/asiair` and `host/uploader`.
7. Uploader mode: guest uploader pulls from the sim, uploads over LAN and over the throttled link and over the quick tunnel (when cloudflared can run in QA), survives a link drop, never sends a frame twice across restarts (sent-store), status page fields.
8. Disk cap: with a tiny cap (e.g. `disk_cap_gb` 0.05), ingest pauses, status shows `disk_full`, guests get 507, nothing is deleted (tree hash of stacks before/after), ingest resumes when the cap is raised.
9. Binding: by default only `127.0.0.1` listens, on `STARPARTY_PORT`, else config `port`, else 8741. LAN mode adds exactly the chosen private LAN IP on that same port. The quick tunnel does not reuse that port. `config["tunnel"]["origin_port"]` may pin a different loopback port; null means ephemeral. The chosen port stays in `NetworkManager.origin_port` and `state.tunnel_origin_port` and is not written back into config.json. A pin of 8741, the host port actually in use, or the uploader port actually in use is reserved: the host logs a warning that names `tunnel.origin_port` and the port it clashes with (`host`, `uploader`, or `the default host port 8741`) and uses an ephemeral port. It does not crash. A busy pin does the same. The origin socket listens only while the tunnel is up; cloudflared `--url` targets it. `Cf-Connecting-IP` is trusted only on that origin port. The main port ignores it. Metrics listen on `tunnel.metrics_port` or an ephemeral `127.0.0.1` port, not a fixed 20391. Admin routes are refused with a `Cf-Connecting-Ip` header or a foreign `Host`.
10. GPU: Windows: on the TUF `STACK_BACKEND=auto` reports `cuda` and stacks the 6 real frames with float32 parity to CPU within the bench kit's tolerance (QA/Justin run on real hardware; CI uses `STACK_FAKE_CUPY=1`). Mac: CPU path in CI; Metal (host-metal) parity tests with the fake shim in CI and the real check on Justin's M1.
11. Cleanup: every test and CI job leaves no files outside its temp dir; `<root>` is removed by tests.

### P2 (later): the cut list in section 2.

## 11. Risks

- Support burden of other people's PCs (drivers, antivirus, sleep, full disks): alpha is Justin's TUF and M1 only.
- Host upload/download bandwidth on a quick tunnel (random URL changes when cloudflared restarts; Cloudflare quick tunnels are for testing, limited to 200 in-flight requests, no SLA). LAN mode is the reliable path at a dark-sky site.
- Dual-network setups (ASIAIR hotspot vs venue network): documented, not solved.
- Exposed home PC: mitigated by section 8 but a quick-tunnel URL is public; keep invites short-lived.
- Windows file semantics (locks, replace-while-open, memmap delete): isolated behind `Platform`.
- SQLite vs Postgres differences in `party_logic.py`/`engine_routes.py` queries: the existing 60-file test suite already runs on sqlite for most paths; core must run the whole suite in host mode.
- Real-GPU behaviour is unverified until Justin's bench run.
- Private-repo Actions minutes (Windows 2x, macOS 10x multipliers on the free plan): keep CI jobs lean. The Mac workflow is manual dispatch only.

## 12. Repo and secret audit (P0 result)

- Scanned the full history of `/workspace/astro/repo` (228 commits, all branches) with gitleaks 8.30.1 and a path scan, and the pushed ancestry of `cuda-stacker` (the pushed `main`).
- Findings (3, all test fixtures with fake values): `backend/tests/test_log_redact.py` (2 x `generic-api-key`, a fake JWT in a redaction test), `mac-launcher/test/server.test.mjs` (1 x `generic-api-key`, fixture). No real secret found. No `.env`, `.p12`, `.mobileprovision`, `.jks`, keystore, tunnel `credentials.json`, EAS token, Apple cert in the pushed history. `deploy/box/named-tunnel/token-to-credentials.py` is a converter script that reads a token from a file (no token inside).
- Dev defaults in `docker-compose.yml` (`stack`/`stack`, MinIO `stack`/`stackstack12`, `JWT_SECRET: dev-only-change-me`) are local development values, not production secrets; host mode never uses them.
- Excluded from the push: all unmerged branches (including `default-rig-picture`, which holds the ZWO/Sky-Watcher rig photos), `data/`, working-tree-only files (`docker-compose.override.yml`, PROGRESS.md edits), FITS, IPAs/APKs, zips, node_modules, venvs. `.gitignore` now blocks secrets, credentials, archives, frames.
- In the pushed tree: `backend/tests/fixtures/rig_photo_fixture.jpg` (64 KB, a generic telescope-on-tripod test image used by `test_rig_photos.py`; not one of the ZWO/Sky-Watcher photos). Three commits carry Justin's gmail address as author (private repo).
