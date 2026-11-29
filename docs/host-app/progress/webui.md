# Web UI progress

## Goal
The host page at `/host/`: Connect to ASIAIR, live status, invites and QR codes, LAN and tunnel toggles, and the stack viewer. It talks only to the DESIGN.md 3.6 host API. Core is not on this branch, so the page is developed against `host/web/mock/server.py`.

## Tried
- Plain HTML, CSS, and JS modules under `host/web/static/`. No bundler, no CDN, no third-party font.
- Mock implements the routes the page uses, with the HostStatus and AsiairStatus fields from section 3.6, and the scenarios searching, connected, frames ticking, reconnecting, error, disk full, and invite revoked (plus cpu, metal, tunnel error, no party, no addresses, status error).
- `formatAgo(null)` first rendered as "19676 d ago" because `Number(null)` is 0. `tests/format.test.mjs` failed on that. Null and blank values now say "no frames yet", and the test passes.
- A hash-only `goto` does not reload the document, so the fragment login test leaves the page before opening `#key=`.
- Playwright treats `<option>` elements as hidden until the menu is open. The LAN test waits for the option to be attached.

## Known
- `cd host/web && HOST_WEB_SCREENSHOT_DIR=/tmp/host-web-screenshots pytest -q`: 19 passed, 1 skipped, 31.54s. The skip is `test_core_stubs_serve_the_host_page` because `host/core/run.py` is not on the branch.
- `node --test host/web/tests/format.test.mjs`: 4 passed.
- `ruff check host/web/mock host/web/tests`: clean.
- Static page size: 48,471 bytes (HTML, CSS, JS, favicon).
- Screenshots (360 and 1280, each scenario) are written only when `HOST_WEB_SCREENSHOT_DIR` is set, and the directory must be outside the repo. They are not committed. `ci.yml` is owned by core; that job should upload the directory.
- The mock QR is a local finder-pattern SVG. The page displays the SVG from `GET /host/api/qr?text=`. A scannable code is `NetworkManager.qr_svg` (network / core).
- Invite links are fetched as the QR `text` because section 3.6 defines `GET /host/api/qr?text=`. The host key is never put in a query, `localStorage`, or `console`.
- Stack previews use `preview_url` (`/api/stacks/.../live/preview.jpg`). The host cookie is `Path=/host`, so it is not sent to `/api/`. Core has to authorize that image for the host page.
- No CONTRACT CHANGE.

## Next
- When `host-core` merges, rebase and let the smoke test run `python -m host.core.run --stubs`.
- Real hardware still to check: TUF GPU name in the header, M1 Metal, a real ASIAIR connect, a real quick tunnel, and the dimmer at a dark site.

## Never-touch
Live server, `deploy/`, `mobile/`, `backend/` (read only), `host/core`, `host/contracts`, `host/asiair`, `host/uploader`, `host/network`, `host/platform`, `packaging/`.
