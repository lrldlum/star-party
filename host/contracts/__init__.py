"""Frozen interfaces for the host app. See docs/host-app/DESIGN.md section 3.

Listen port (DESIGN.md 3.3), highest precedence first:
``STARPARTY_PORT``, then ``config.json`` ``port``, then 8741.
``config.json`` ``port_fallback`` (default false) may try the next 10 ports.
The port that actually bound is ``HostStatus`` ``network.port`` and is shown
on the start page. An invalid ``STARPARTY_PORT`` is an error; it does not
fall through to 8741.
"""

API_VERSION = 1
