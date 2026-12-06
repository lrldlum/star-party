"""LAN bind, address and QR, and the cloudflared quick-tunnel manager.

Factory: ``create_manager(config, platform, port) -> NetworkManager``.

Bind addresses
    ``bind_addresses()`` is always ``[("127.0.0.1", port)]``, plus
    ``[(chosen_lan_ipv4, port)]`` only while LAN mode is on. Never
    ``0.0.0.0``, never IPv6, never a public address. The port is the same
    for every socket.

Listen port
    Core resolves it in ``host.core.ports``: ``STARPARTY_PORT``, then
    ``config["port"]``, then 8741. ``port_fallback`` may move to one of the
    next 10 ports. ``create_manager`` uses the port core passes in and does
    not resolve it again. ``check_listen_port()`` tries the bind and raises
    core's ``PortError`` within 5 seconds when the port is taken. It does
    not keep the socket. Call it before the HTTP server binds. This package
    does not bind the HTTP server.

LAN choice
    ``set_lan_mode(True, address=None)`` picks the first private address from
    ``platform.lan_addresses()``. Preference is 192.168.0.0/16, then
    10.0.0.0/8, then 172.16.0.0/12. Loopback and public addresses are
    ignored. Adapters whose names contain ``vEthernet``, ``docker``,
    ``utun``, or ``awdl`` are ignored when a physical adapter has a usable
    address. 169.254.0.0/16 is offered only when it is the only kind of
    address, and only if the caller passes it. An explicit address that is
    not a candidate raises ``NoPrivateAddress`` (core maps that to HTTP 409).

on_change
    ``on_change(callback)`` registers a plain observer. The callback is
    called with no arguments after the bind list changes. Read the new list
    with ``bind_addresses()``. Do not call ``set_lan_mode`` from the
    callback. Core uses this to rebind the extra socket without restarting
    the process. The frozen protocol in DESIGN.md 3.4 does not list this
    method; it is additive and documented here and in ``README.md``.

Quick tunnel
    ``start_tunnel()`` is non-blocking. It runs
    ``cloudflared tunnel --no-autoupdate --url http://127.0.0.1:<origin>
    --metrics 127.0.0.1:<metrics>`` using ``platform.cloudflared_path()``.
    ``<origin>`` is ``config["tunnel"]["origin_port"]`` when that is a pin,
    otherwise an ephemeral ``127.0.0.1`` port kept only in
    ``manager.origin_port``. It is not written into config.json. The
    listener is open only while the tunnel is up. Core copies
    ``manager.origin_port`` onto ``state.tunnel_origin_port`` and trusts
    ``Cf-Connecting-IP`` only on that port.
    If that path is missing the state is ``error`` and the message is
    "cloudflared is not installed. Run setup again." Nothing is downloaded.
    The public URL is parsed with ``https://[a-z0-9-]+.trycloudflare.com``.
    States run ``off -> starting -> up -> error``. An unexpected exit
    restarts with backoff 2, 4, 8, ... seconds, capped at 60, and the new
    URL replaces the old one. No URL within 30 seconds (the timeout is
    injectable) sets ``error`` to "The tunnel did not start. Check the
    internet connection." ``stop_tunnel()`` kills the process tree (POSIX:
    SIGTERM, then SIGKILL after 5 seconds; Windows: CTRL_BREAK_EVENT, then
    terminate) and leaves no orphan.

Metrics port
    By default the metrics port is an ephemeral ``127.0.0.1`` port chosen
    for the run, so tests and a second host do not collide on 20391.
    Set ``config["tunnel"]["metrics_port"]`` to pin one (20391 matches the
    original design). A pinned port that is already taken fails in under
    5 seconds with state ``error``. The origin is only ``127.0.0.1:<port>``.

No system changes
    This package never runs firewall, registry, service, or router commands.
    ``hints()`` returns ``platform.firewall_hint(port)`` and
    ``platform.local_network_hint()`` for the host page to show.

The only log line emitted for a tunnel is the public URL.
"""

from __future__ import annotations

from collections.abc import Mapping

from host.core.ports import DEFAULT_PORT, PortError, resolve_port
from host.network.manager import NetworkManager, build_manager

# Same object as host.core.ports.resolve_port. Not a second implementation.
PortInUseError = PortError

__all__ = [
    "DEFAULT_PORT",
    "NetworkManager",
    "PortInUseError",
    "create_manager",
    "resolve_port",
]


def create_manager(
    config: Mapping[str, object] | None,
    platform: object,
    port: int,
    *,
    clock: object | None = None,
    startup_timeout_s: float = 30.0,
) -> NetworkManager:
    """Return a network manager for ``config`` (the whole config.json).

    ``port`` is the port core already chose with ``host.core.ports``
    (``resolve_port``, then ``chosen_port`` if ``port_fallback`` moved it).
    This function does not read ``STARPARTY_PORT`` or ``config["port"]``
    again. Extra keywords are for tests: ``clock`` injects the restart
    backoff clock, and ``startup_timeout_s`` is how long to wait for the
    public URL (default 30).
    """
    return build_manager(
        config,
        platform,
        port,
        clock=clock,
        startup_timeout_s=startup_timeout_s,
    )
