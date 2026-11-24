# Agent guide: Star Party (StackTogether)

Read this first if you are a coding agent working in this repo, and read PROGRESS.md next. Box and live-server
state is in /workspace/astro/STATE.md (outside the repo). The permanent-address runbook is
deploy/box/NAMED_TUNNEL.md.

## Workflow rules (approved by Justin, 2026-11-24)

1. **Bug fixes come with a reproducing test.** For every bug fix, write a test that reproduces the bug and fails
   before the fix; it must pass after the fix.
2. **Two identical failures in a row means stop and escalate.** If the same error or result happens twice in a row,
   stop retrying and escalate to Chief Of Staff with what you expected vs what you saw.
3. **Keep PROGRESS.md current.** Keep PROGRESS.md in the repo root, with the sections Goal, Tried, Known, Next and
   Never-touch, and update it every session so restarts don't repeat dead ends.

## Mobile builds (IPA / APK)
- **Bump the build number on every IPA/APK:** run `cd mobile && npm run bump-build` and commit `mobile/app.json`
  before building.
  - It raises `expo.ios.buildNumber` (CFBundleVersion) and `expo.android.versionCode` together, by one.
  - eas.json uses `appVersionSource: "local"`, so EAS builds with exactly these numbers.
  - The d8683d1 IPA was build 1; main is now at 2.
- **Before every IPA/APK, run `npm run test:release-bundle`.** It exports the iOS and Android release bundles and
  fails on `127.0.0.1:8741`, `10.0.2.2:8741` or `trycloudflare`. Run the regular `npm test` too.

- **Android: react-native-wifi-reborn is patched by patch-package.** v4.13.6 calls `safeExtGet(compileSdkVersion, …)`
  with unquoted keys, which breaks `gradlew` on Gradle 9 / AGP 9 ("does not specify compileSdk").
  `mobile/patches/react-native-wifi-reborn+4.13.6.patch` quotes the keys; `postinstall: patch-package` applies it on
  every `npm ci`/`npm install`. `test/wifiRebornGradlePatch.unit.test.ts` fails if it wasn't applied. When you
  upgrade wifi-reborn, drop the patch if upstream fixed it, or regenerate it with `npx patch-package react-native-wifi-reborn`.

## Standing constraints (from earlier briefs; still in force)
- Live server is /workspace/astro/repo with compose services repo-api-1, repo-worker-1 and repo-db-1, plus the
  tunnel. Change it only with Justin's explicit approval, relayed by Chief Of Staff.
- Never touch user 4 (justin.l.belanger@gmail.com), party 3 or stack fc32ed885bdb. Smoke and test accounts are
  @example.com only, and are cleaned up afterwards (deploy/testclean, deploy/box/named-tunnel/qa/cleanup.sh).
- No persistent exports or screenshots in folders named dist, build, out, coverage or target under /workspace.
  The box wipes those.
- No new native pods in mobile/ (no expo-blur, expo-linear-gradient or react-native-svg).
- Don't edit a running bash script in place. Stop the supervisor loop before changing deploy/box/supervisor.sh,
  then start it again with deploy/box/start-supervisor.sh.
- Never-touch items: see the Never-touch section of PROGRESS.md.
