# Network progress

Last updated: 2026-11-29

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
- `host/network/tests` and `host/platform/tests` are packages so their `conftest.py` files are not the bare `conftest` module the backend cleanup tests import. The pull-request CI failure was `host/platform/tests/conftest.py` from the win-pkg merge winning that name.
- `python -m pytest host/network/tests host/tests/test_stubs.py host/tests/test_routes.py host/tests/test_port.py -q`: 61 passed. `pytest host --collect-only`: 92 tests, no module-name clash.
- QR SVG (byte mode, level M): "Star Party" 13,108 bytes in 2.3 ms; a 100-character invite link 47,997 bytes in 6.9 ms; 512 characters 228,655 bytes in 29.8 ms. zxing-cpp decoded each one, including `café party`.

## Next

- Rebase onto `host-app-alpha` when core lands `host/contracts/` (take core's
  dataclasses; the import already prefers them).
- QA runs a real quick tunnel on a non-live machine with the pinned
  cloudflared binary. Commands are in `host/network/README.md`.
- Windows `CTRL_BREAK_EVENT` and macOS SIGTERM were not executed here (Linux
  CI uses the POSIX path).

## Never-touch

- `app.polaroystarparty.com`, the live server, existing named tunnels,
  Cloudflare accounts, DNS, `deploy/`, user 4, party 3, stack `fc32ed885bdb`.
- No secrets, firewall rules, registry entries, or services.
