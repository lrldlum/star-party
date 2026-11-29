# Web UI progress

## Goal
The host page at `/host/`: Connect to ASIAIR, live status, invites and QR codes, LAN and tunnel toggles, and the stack viewer. It talks only to the DESIGN.md 3.6 host API.

## Tried
- Plain HTML, CSS, and JS modules under `host/web/static/`. No bundler, no CDN, no third-party font.
- Mock implements the routes the page uses, with the HostStatus and AsiairStatus fields from section 3.6, and the scenarios searching, connected, frames ticking, reconnecting, error, disk full, and invite revoked (plus cpu, metal, tunnel error, no party, no addresses, status error).
- `formatAgo(null)` first rendered as "19676 d ago" because `Number(null)` is 0. `tests/format.test.mjs` failed on that. Null and blank values now say "no frames yet", and the test passes.
- A hash-only `goto` does not reload the document, so the fragment login test leaves the page before opening `#key=`.
- Playwright treats `<option>` elements as hidden until the menu is open. The LAN test waits for the option to be attached.
- Rebased onto host-app-alpha `844df03`. Core serves `host/web/static` at `/host/` and keeps `host/core/static/index.html` as the fallback. The page includes `__STARPARTY_PORT__`.
- Rebased onto `3d7705a` (PR #10 deleted `host/platform/tests/conftest.py`). `host/web` and `host/web/tests` stay packages. The gc workaround that put the backend conftest back into `sys.modules` is gone.
- Core already mounts the page in `host/core/app.py`: `_static_index` (lines 152-158) and `GET /host/` (lines 480-484) read `host/web/static/index.html`; `_static_root` (lines 502-506) and `GET /host/{asset_path}` (lines 486-497) serve `css/`, `js/`, and `favicon.svg` from that directory. Assets are `/host/css/host.css` and `/host/js/app.js`, not `/host/static/`. No second mount was added, so this does not fight PR #9's edits to the same functions.
- A bind-after-exit check failed once because the port stayed in TIME_WAIT (`Errno 98`). The smoke test now checks that nothing is still accepting connections.

## Known
- `PYTHONPATH=.:backend STACK_FAKE_CUPY=1 STARPARTY_PLATFORM=fake pytest host backend/tests/test_test_cleanup.py -q`: **86 passed, 5 skipped**, 37s. The core smoke test runs. It starts `python -m host.core.run --stubs --no-browser` with `STARPARTY_PORT=0` and checks `/host/`, `/host/css/host.css`, and `/host/js/app.js`. The cleanup tests see `backend/tests/conftest.py`.
- `node --test host/web/tests/format.test.mjs`: 4 passed.
- `ruff check host/web/mock host/web/tests`: clean.
- Browser tests skip when Playwright or Chromium is not installed, so core's CI (no Playwright) still runs the smoke test.
- Screenshots stay outside the repo (`HOST_WEB_SCREENSHOT_DIR`). `ci.yml` is owned by core.
- The mock QR is a local finder-pattern SVG. A scannable code is `NetworkManager.qr_svg`.
- Invite QR requests use `GET /host/api/qr?text=` because that is the 3.6 contract. The host key is never put in a query, `localStorage`, or `console`.
- Stack previews use `/api/stacks/.../live/preview.jpg`. The host cookie is `Path=/host`, so core still has to authorize that image for this page.
- No CONTRACT CHANGE.

## Next
- Real hardware: TUF GPU name in the header, M1 Metal, a real ASIAIR connect, a real quick tunnel, and the dimmer at a dark site.

## Never-touch
Live server, `deploy/`, `mobile/`, `backend/` (read only), `host/contracts`, `host/asiair`, `host/uploader`, `host/network`, `host/platform`, `packaging/`.
