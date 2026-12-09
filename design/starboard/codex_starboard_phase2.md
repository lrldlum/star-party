Starboard GUI redesign, Phase 2 (migration step 3: create party, join party, voting).

Work in lrldlum/star-party. Start from current main, which now includes Phase 1 (#72): tokens, sidebar, login and home. Follow docs/starboard_migration_plan.md. The design kit is on branch design/starboard-kit, in design/starboard/ (GROK_IMPLEMENTATION.md, Acceptance_Tests.md, screens.json, assets/approved.png, which is the visual authority). Also use design/starboard/visual_assets/ and visual_assets_vol2/ for catalog thumbnails, which are illustrations for catalog previews only, and keep their attribution.

Prior work to reuse rather than redo: branch cursor/starlinked-phase2-ada8 (never merged) has voting, party settings, framing lock and contribution work on the older v5 look. Port what still fits the real API onto main in the Starboard design. Don't merge that branch wholesale.

Build in the Starboard design, inside the Phase 1 app frame with one active sidebar item (Star Parties):
- Create a Party: the guided setup from approved.png panel 4, covering party details, the target from the catalog, the geographic radius, and visibility (public or private), on the real create endpoint.
- Join a Party: panel 3, with Discover / My Region / My Matches tabs, filters and the party list, compatibility and join status from real data, and honest empty, loading, error and stale states.
- Voting: candidate targets, cast and change a vote, the deadline, and host veto, all on the real voting endpoints. If an endpoint is missing, flag it in the PR instead of faking it.
- Add a Fields nav entry so /fields highlights its own item, not Star Parties.

Rules:
- Windows first. No iPhone or Mac builds.
- Preserve all backend, stacking, calibration, auth, read-only ASIAIR behavior and user data. Don't rebuild from scratch, don't use mock data in place of real endpoints, and never show fake live data.
- Red night mode must be pure red (G=B=0) on every new screen, with reduced-motion support.
- Never commit home coordinates, credentials or private LAN IPs. Don't expose a private party location.

Verify:
- Run the full existing test suite.
- Take headless Chromium screenshots of create, join and voting at 1440px and 390px, plus night mode, and attach them to the PR next to the matching approved.png panels.
- Check the matching Acceptance_Tests.md items: visibility policies, voting and host veto, empty/stale/offline states, one active sidebar item, red mode and reduced motion, keyboard, contrast and 390px.
- Clean up any test data your runs create.

Open a draft PR against main from codex/starboard-phase2. Don't merge or deploy. Report a summary, any API gaps, the test results and the screenshot paths.
