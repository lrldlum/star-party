# Network progress

Last updated: 2026-11-29 (NEW-6e live locks, NEW-25b clash warning)

## Goal

`host.network.create_manager(config, platform, port)` for LAN bind, the
address and QR, and a cloudflared quick-tunnel manager. Quick tunnels only.
No Cloudflare account, no named tunnel, no DNS, no system changes.

## Tried

- Branch `host-network` off `host-app-alpha` at `6c4da6e`. `host/contracts/`
  is not on the branch yet, so the dataclasses are imported from
  `host.contracts.network` when that package exists and otherwise from
  `host/network/types.py` (same fields as DESIGN.md 3.4).
- QR is a pure-Python byte-mode encoder (level M, versions 1-40). No vendored
  library. `zxing-cpp` decodes the SVG in tests.
- Metrics listen on an ephemeral `127.0.0.1` port unless
  `config.tunnel.metrics_port` is set. A fixed 20391 would make tests and a
  second instance collide, which is what QA asked to avoid.

## Known

- Listen port comes from `host.core.ports` (`STARPARTY_PORT`, then config
  `port`, then 8741, then `port_fallback`). `load_network` passes that chosen
  port through. This package does not resolve it again, so a fallback port
  is not replaced by `config["port"]`. `host.network.resolve_port` is the
  core function. A missing LAN address raises `NoPrivateAddress` (HTTP 409).
- `check_listen_port()` fails within 5 seconds when the port is taken and
  does not keep the socket. Core should call it before binding the HTTP server.
- `on_change(callback)` is a no-argument observer for bind-list changes.
  Documented in `host/network/__init__.py` and `host/network/README.md`.
  Not a contract change: the frozen protocol does not list it, and extra
  methods do not change the dataclasses.
- Tunnel states `off -> starting -> up -> error`. Restarts use backoff
  2, 4, 8, ... capped at 60. `stop_tunnel()` kills the process group.
- The only log line is the public URL. No download of cloudflared.
- Tests use OS-assigned ports and clean up their processes.
- Network port tests live in `host/network/tests/test_network_port.py` so they do not collide with core's `host/tests/test_port.py` when CI runs `pytest host`.
- `host/network/tests` is a package so its `conftest.py` is `host.network.tests.conftest`, not the bare `conftest` module the backend cleanup tests import. PR #10 removed `host/platform/tests/conftest.py`; this branch does not add `host/platform/tests/__init__.py`.
- `python -m pytest host/network/tests host/tests/test_stubs.py host/tests/test_routes.py host/tests/test_port.py -q`: 61 passed. `pytest host --collect-only`: 92 tests, no module-name clash.
- QA NEW-1: `host.core.run` calls `network.close()` on the way out (serve finally, main finally, atexit, SIGINT/SIGTERM, and a Windows console-close handler). cloudflared is still its own session. Linux sets `PR_SET_PDEATHSIG` on the child, and a sibling watcher `killpg`s that group if the host dies without running shutdown (SIGKILL, or a console close the handler missed). Windows puts the child in a job with `KILL_ON_JOB_CLOSE` and `TerminateJobObject` (NEW-7), so stop kills the tree rather than only the cloudflared PID.
- QA NEW-2: `host.core.lan_bind.LanListener` subscribes to `on_change`, binds the chosen private address with `bind_host_socket` (exclusive on Windows), and either hands that socket to uvicorn at startup or adopts it on the running loop. Turning LAN mode off closes that listener and leaves `127.0.0.1` up.
- Repro tests are `host/network/tests/test_qa_shutdown_lan.py`. On 58b0953 they fail: shutdown and parent-death leave the fake cloudflared group alive (`test_qa_shutdown_lan.py:196` and `:219`), LAN never accepts (`:247`), and `_remember_job` is missing (`:271`). After the fix, 4 passed.
- NEW-18 / NEW-21 / NEW-25b: the tunnel origin is its own loopback socket. The live port is `NetworkManager.origin_port` (also `network.tunnel.origin_port` on `GET /host/api/status`, copied to `state.tunnel_origin_port`). `config["tunnel"]["origin_port"]` is only a user pin. An ephemeral choice is not written into config.json. A pin of 8741, the host port in use, or the uploader port in use is reserved: warn (the text names `tunnel.origin_port` and whether the pin clashes with `host`, `uploader`, or 8741) and use an ephemeral port. Startup does not crash. A busy pin does the same. NEW-24: that socket is open only while the tunnel is up. NEW-26: SIGTERM closes that listener on the loop thread without waiting on the loop.
- NEW-6e: a live failure lock is never evicted. The table holds 4096 live keys. When it is full, further failures share one overflow lock (still 429). A hit still does not scan the lock table (NEW-6d).
- NEW-6f / NEW-6g: public addresses share an IPv4 /24 or an IPv6 /64. RFC 1918, ULA, link-local, and loopback (including ::1) are exact. IPv4-mapped IPv6 is unmapped first. A reserved pin of 8741 warns that it clashes with the default host port.
- NEW-6h: on the tunnel origin, Cf-Connecting-IP is used only when it is a global unicast address. Anything else shares the no-header counter.
- UPL-2: uploader startup deletes leftover `*.partial` files in the spool and leaves queued frames.
- NEW-19: the shutdown fake dies after `STARPARTY_FAKE_CLOUDFLARED_TIMEOUT` (default 120s). An autouse fixture kills any leftover parent and child recorded under the test root. `test_new7` uses `monkeypatch` and asserts the process is dead.
- WIN-1: every kernel32 job call has `argtypes` and `restype` (`HANDLE` is `c_void_p`). Stop calls `TerminateJobObject` and then `CloseHandle`. A failed assign logs and closes the handle. `.github/workflows/windows.yml` job `tunnel-shutdown` runs `host/network/tests/win_tunnel_shutdown.py` only on `workflow_dispatch` or tags `v*` / `host-alpha-*`.
- QR SVG (byte mode, level M): "Star Party" 13,108 bytes in 2.3 ms; a 100-character invite link 47,997 bytes in 6.9 ms; 512 characters 228,655 bytes in 29.8 ms. zxing-cpp decoded each one, including `café party`.

## Next

- Rebase onto `host-app-alpha` when core lands `host/contracts/` (take core's
  dataclasses; the import already prefers them).
- QA runs a real quick tunnel on a non-live machine with the pinned
  cloudflared binary. Commands are in `host/network/README.md`.
- Windows `CTRL_BREAK_EVENT` and macOS SIGTERM were not executed here (Linux
  CI uses the POSIX path). The job-object kill is covered by
  `test_new7_windows_stop_kills_the_job`, which stubs `TerminateJobObject`.
  The LAN socket was checked with a real TCP connection to this machine's
  route address.

## Never-touch

- `app.polaroystarparty.com`, the live server, existing named tunnels,
  Cloudflare accounts, DNS, `deploy/`, user 4, party 3, stack `fc32ed885bdb`.
- No secrets, firewall rules, registry entries, or services.
