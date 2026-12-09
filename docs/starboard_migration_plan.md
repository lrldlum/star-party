# Starboard migration plan

Baseline: `main` at `3bc056c7265c743844d61df724b28ac240bee9b8`. Design kit: `design/starboard-kit` at `42e447b`. The approved collage governs screen layout; the prototype supplies mock layout examples. The guide describes Windows 1.0.0.8 build `4ec6846` and main through PR #71. This checkout includes #71 (`d8dd3c8`) and the subsequent #70 merge for resumable CPU final reprocessing. Treat the engine as the authority for integration, revision, and availability.

## 1. Inventory and baseline

- v5 source lives in `mobile/app` and its tracked Windows/web export in `backend/app/static/webapp`. `backend/app/webapp.py` serves file routes with same-origin API configuration and the native desktop marker. Existing entry routes are welcome, login, signup and Tonight. Party list, join, vote, room, settings, masters, compare, leaderboard and score sit under `/party`. Equipment is under `/asiair` and `/profile/rig`. Library, profile, capture, master, sky and sky checker have existing screens. Fields still uses backend templates. There is no general v5 Settings route.
- The packaged Electron client authenticates on a private loopback listener, supplies the desktop marker, seeds the existing session and opens `/host/dashboard`. The older desktop entry opens `/dashboard`. The host dashboard is server-rendered and protected, with host telemetry, preview pause and invites. The Expo desktop frame uses an injected sidebar with contextual items, duplicates for Library and Party, and a persistent Live badge. The v5 live room still clamps to a phone-width column on Windows. Existing host Tonight/Vote/Party Settings server-rendered pages are samples.
- Email login posts to `/api/auth/login`, which validates credentials and issues the existing cookie and token. Signup and logout have separate endpoints. Desktop boot uses `/api/auth/desktop` and existing loopback checks. Profile-scoped storage and safe post-login destinations are existing behavior. Host mode disables signup and the `/api/targets` family, including search; Windows retains the existing ASIAIR and manual target paths. The standalone service supports signup and catalog search. There is no reset-password endpoint or remember-me policy control.
- Baseline screenshot: [native dashboard rendered with its private listener in Chromium](design/starboard/windows-dashboard-baseline.png). Baseline and regression surfaces include backend and host pytest (including Playwright, desktop auth, mount and contrast), Windows packaging pytest, Electron Node tests, browser helper Node tests, and mobile TypeScript unit tests. Use isolated storage and actual auth for the Chromium captures. Native Windows display and Electron packaging acceptance require a Windows runner.

## 2. Tokens, shell, login and home

- Apply the approved palette, system typography, spacing, radius, focus and hit targets to the Windows v5 shell, login and home. Use one route-selected nav item and a compact 390px layout. Keep the host dashboard reachable from Settings and retain contextual tools.
- Reuse email/password submission, session persistence, signup, and native bootstrap. Use the kit placeholder video and a still fallback. Pause motion for red and reduced-motion settings.
- Use the existing party list and profile contracts. The default list shows the caller's active parties; `status=open` includes visible voting and live parties. Display only server-reported live entries, distinguish artwork from data, and clear the list on a failed refresh. Avoid `/api/parties/current` on Home because it can create a party. Reuse the existing create panel and join route.
- The kit manifest maps 32 thumbnail cards (M81/M82 share one). Its AI illustrations are design-kit artwork. The M31/M33/M51 detail images are crops. The promotional concept carries no product or package claims. Use real target labels and coordinates from catalog/search and render illustrative artwork separately from scientific captures.

## 3. Create, join and voting

Use `POST /api/parties`, access/policy PATCH, join and member review, target search/guess, nominations, votes, close-voting and veto. Keep all three visibility values (public, unlisted, invite), approval and role permissions. The backend has a spectator role and capacity checks. A standalone public watch view is outside this step.

Starboard discovery uses `GET /api/parties/discover` with Discover, My Region, and My Matches views. Regional filtering uses a viewer's saved location and public party sites. The server groups both locations into half-degree cells and returns approximate distance bands. Invite-only and unlisted sites are excluded from distance calculations. Join details use `GET /api/parties/{id}/join-info`, which also omits site and rig data. Exact party sites in the room and forecast require active membership.

The create wizard saves an optional public discovery radius. Smaller radii limit where a party is discoverable. Hosts and active members retain access, and direct invites follow the party's existing access policy. A host may select a saved imaging rig, which stores its optical field of view as the reference for that party. Matching compares the viewer's active rig with that reference, or with the host's active rig as it existed when the party was created. Concentric frames are compatible when their common area is at least half of their encompassing rectangle. A missing usable rig leaves compatibility unknown.

## 4. Equipment and folder picker

Use existing rig CRUD/default/photos, read-only ASIAIR discovery/listing, and the existing calibration pipeline. Preserve the eight-step phone wizard and per-rig/filter calibration behavior. Verify host connection and transfer paths against the Windows implementation. Keep device access read-only and omit device addresses and credentials from evidence.

## 5. Image-first live room

Port the controls to v5 using `GET /api/stacks/{id}/views/{global|personal|coverage}`. Personal discovery returns rig/filter/channel groups for the caller; selecting a personal image requires those three fields. The accumulator is feature-flagged and the response can carry `X-Party-View-Fallback: current-stack`. Honor fallback, unavailable frames, permissions, accepted counts, revisions and stale telemetry. Use membership-gated stack previews and status, party telemetry, and existing WebSocket/chat APIs. Coverage means overlap. Keep WCS, weighting and resolution decisions in the existing engine.

## 6. Host tools, library, profile, sky and fields

Verify real host actions and migrate contextual links from the host/legacy shell. Keep host preview pause and invite on their existing protected endpoints, member review and end on the existing party endpoints. Use `/api/library`, stack masters/downloads, profile and rig endpoints, and persisted/user-scoped forecast endpoints. Preserve export policy and leave location privacy intact. Verify empty, loading, stale, offline and error states and repair Fields header overlap. Replace sample-page wiring only as backed by a verified contract.

## 7. Windows regression, then platform alignment

Verify the installed Windows client startup/session, ASIAIR read-only paths, upload and calibration, live/stack views, host controls, exports, restart, and existing-user persistence. Record keyboard, contrast, red mode and reduced motion and test both wide and 390px layouts. Run the existing suites and remove isolated run data. After Windows acceptance, align native platforms and run their platform-specific acceptance. Phase 1 ships steps 1–2 only.
