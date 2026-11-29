# host.network

LAN bind list, the address and QR code for the start page, and the cloudflared
quick-tunnel manager. Core runs the HTTP server. This package decides which
addresses to bind and, when the tunnel is on, runs the tunnel process.

`create_manager(config, platform, port)` returns the manager. `config` is the
whole `config.json`.

## Listen port

Core resolves the port in `host.core.ports`: `STARPARTY_PORT`, then
`config["port"]`, then 8741. With `port_fallback: true`, a busy port may
move to one of the next 10 ports. `host.core.factories.load_network` passes
that chosen port to `create_manager`. This package uses it for `127.0.0.1`,
the optional LAN address, the tunnel origin (`http://127.0.0.1:<port>`),
and the LAN URL / invite link. It does not resolve the port a second time,
because that would undo the fallback.

`host.network.resolve_port` is `host.core.ports.resolve_port`. There is one
implementation.

`check_listen_port()` tries the bind and raises core's `PortError` within 5
seconds when the port is taken. The message is `busy_message` from core.
Call it **before** the HTTP server binds. The probe closes the socket. It
does not change the firewall. A LAN address that is not assigned on this
computer is skipped.

## Bind addresses

`bind_addresses()` is `[("127.0.0.1", port)]`, plus `[(chosen, port)]` only
while LAN mode is on. Never `0.0.0.0`, never IPv6, never a public address.

`set_lan_mode(True, address=None)` picks the first private address from
`platform.lan_addresses()`: 192.168.0.0/16, then 10.0.0.0/8, then
172.16.0.0/12. Loopback and public addresses are ignored. Adapter names
containing `vEthernet`, `docker`, `utun`, or `awdl` are ignored when a
physical adapter has a usable address. 169.254.0.0/16 is listed only when
it is the only kind of address, and only if the caller passes it.
`NoPrivateAddress` means core should answer HTTP 409.

`config["lan_mode"]` is applied when the manager is created. The tunnel is
not started from `config["tunnel"]["enabled"]`; core calls `start_tunnel()`.

## on_change

`on_change(callback)` registers a plain observer. After the bind list
changes, the callback is called with **no arguments**. Read the new list
with `bind_addresses()`. Do not call `set_lan_mode` from the callback.
Core uses this to open or close the extra socket without restarting.

This method is not on the frozen protocol in DESIGN.md section 3.4. It is
additive. No contract change is required for core to call it when present.

## Quick tunnel

`start_tunnel()` does not block on the public URL. The process is:

```text
cloudflared tunnel --no-autoupdate --url http://127.0.0.1:<port> --metrics 127.0.0.1:<metrics>
```

The binary comes from `platform.cloudflared_path()`. If that is missing, the
state is `error` and the message is `cloudflared is not installed. Run setup again.`
Nothing is downloaded at runtime.

The public URL is the first match of `https://[a-z0-9-]+.trycloudflare.com`.
States are `off -> starting -> up -> error`. `restarts` counts automatic
restarts. An unexpected exit waits 2, 4, 8, ... seconds (cap 60) and then
starts again; the new URL replaces the old one. No URL within 30 seconds
sets `error` to `The tunnel did not start. Check the internet connection.`
The 30 second wait is the `startup_timeout_s` keyword (tests inject a
shorter one, and a clock for the backoff).

`stop_tunnel()` kills the process tree and leaves no child:

- Windows: `CTRL_BREAK_EVENT`, then terminate
- macOS and Linux: SIGTERM, then SIGKILL after 5 seconds

The only log line is the public URL.

### Metrics port

Default is an ephemeral `127.0.0.1` port chosen for that start, so tests and
a second copy of the app do not collide. Set `config["tunnel"]["metrics_port"]`
to pin one (`20391` is the port named in the original design). A pinned port
that is already taken becomes `error` in under 5 seconds and does not spawn
cloudflared. The only local endpoints are the origin `127.0.0.1:<port>` and
`127.0.0.1:<metrics>`.

This is a quick tunnel only. There is no Cloudflare account, no named
tunnel, no DNS record, and no credential file.

## Hints

`hints()` returns `platform.firewall_hint(port)` and
`platform.local_network_hint()`. The text is for the host page. This package
does not change the firewall, the registry, services, scheduled tasks, or
the router.

## Tests

Runtime dependencies: the Python 3.12 standard library only.

```bash
python -m pip install -r host/network/requirements-dev.txt
cd /path/to/star-party
python -m pytest host/network/tests -q
```

The suite uses ports the OS assigns. It does not bind the default host port.
`zxing-cpp` decodes the SVG QR codes; if it is not installed, that test
module is skipped.

## QA: real quick tunnel

The cloud agent did not download or run real cloudflared. On a machine that
already has the binary and an internet connection, and that is **not** the
live Star Party server:

```bash
python -m pytest host/network/tests -q
```

Then, still not on the live host, not against a named tunnel, and not using
a Cloudflare login or DNS:

```bash
python - << 'PY'
import socket
from pathlib import Path
from host.network import create_manager

sock = socket.socket()
sock.bind(("127.0.0.1", 0))
port = sock.getsockname()[1]
sock.close()

class Platform:
    name = "linux"
    def lan_addresses(self):
        return []
    def cloudflared_path(self):
        return Path("/absolute/path/to/cloudflared")
    def firewall_hint(self, port):
        return None
    def local_network_hint(self):
        return None

manager = create_manager({"port": port}, Platform(), port)
manager.check_listen_port()
print(manager.start_tunnel())
# Poll manager.tunnel_info() until state is "up" or "error".
# print(manager.tunnel_info())
# manager.stop_tunnel()
PY
```

Confirm the URL matches `https://<words>.trycloudflare.com`, then
`stop_tunnel()` and confirm the process is gone. Do not point this at
`app.polaroystarparty.com`, the live server, or any existing named tunnel.

Not covered here, and still for QA or Justin on real hardware: a Windows
process-tree stop, a macOS SIGTERM stop, a real quick tunnel over the
internet, the TUF GPU, M1 Metal, and a real ASIAIR. None of those belong to
this package.
