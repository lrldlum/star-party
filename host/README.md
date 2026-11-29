# Star Party Host

One process on the host's own computer: the existing Star Party API in host mode, local files, and the host page. Other areas plug in through the factories in `docs/host-app/DESIGN.md` section 3.13. Until an area lands, core uses the stub in `host/core/stubs.py`.

## Run

```bash
PYTHONPATH=. python -m host.core.run --root /tmp/starparty-home --no-browser --stubs
```

The port is `STARPARTY_PORT`, else `config.json` `port`, else 8741. If that port is busy the process exits within 5 seconds and tells you to set `STARPARTY_PORT` or change `port` in `config.json`. It does not pick another port unless `port_fallback` is true, in which case it tries the next 10 ports and shows the one it bound. Tests must not bind 8741.

`--stubs` forces the ASIAIR, network and uploader stubs. `HOST_STUBS=1` does the same. `STARPARTY_PLATFORM=fake` selects the test platform.

## How the other areas plug in

Each package exposes one factory. Core calls it and catches `ImportError` or `NotImplementedError`.

| Area | Factory | Stub used until then |
|---|---|---|
| asiair | `host.asiair.create_source(config, platform, data_dir, root) -> AsiairSource` | `StubAsiairSource` |
| network | `host.network.create_manager(config, platform, port) -> NetworkManager` | `StubNetworkManager` |
| uploader | `host.uploader.create_uploader(root, platform, config) -> Uploader` | `StubUploader` |
| platform | `host.platform.get_platform() -> Platform` | `FakePlatform` when `STARPARTY_PLATFORM=fake` |
| web | static files in `host/web/static/` served at `/host/` | `host/core/static/index.html` |

`host/contracts/` is the frozen interface (DESIGN.md 3.4). Change it only together with DESIGN.md.

Windows and macOS platforms are `host.platform.windows.WindowsPlatform` and `host.platform.macos.MacOSPlatform`. `host/tests/test_platform_contract.py` skips an implementation that does not import on the current OS.

The host page placeholder replaces `__STARPARTY_PORT__` with the bound port. `GET /host/api/status` reports the same value as `network.port`.

## Tests

```bash
PYTHONPATH=.:backend STACK_FAKE_CUPY=1 STARPARTY_PLATFORM=fake pytest host backend -q
```

Host tests use a temporary root and an ephemeral port. They do not bind 8741.
