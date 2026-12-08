# Publish / release checklist

Follow this before any App Store, external TestFlight, Play Store, or web release.
See also the Mobile builds section of `AGENTS.md`.

## Blockers

- The unlicensed ZWO / Sky-Watcher product photos (default_gear_photo handoff_B_test) have been removed from the tree and replaced with our own generated stills (default_gear_own / handoff_B, v2 blue-steel). Their sha256s, and the 15 v1 merlot/finned stills from 61172f2, are a permanent denylist in `mobile/tools/check-no-test-rig-photos.mjs`. Any build or export that contains those bytes must fail, including preview and public mode. Run `cd mobile && npm run release:check` (and `--inspect-ipa` on a built IPA) to enforce it.

- Enabling the default rig picture flag (`EXPO_PUBLIC_DEFAULT_RIG_PHOTO`) outside the EAS preview profile needs Justin's OK for a public release. The flag stays off by default. Checks that enforce this:

  - `cd mobile && npm run release:check` — denylist clean; own images only under `mobile/assets/test-only/`; no non-preview EAS profile sets the flag; no committed `.env` sets the flag; web export is clean.
  - `cd mobile && npm run release:check:public` — denylist + flag hygiene for a public/store build (own images may remain in `test-only/`).
  - `mobile/app.config.ts` and Metro are the real stops for a shell or `.env` `EXPO_PUBLIC_DEFAULT_RIG_PHOTO=1` flag: they abort when the profile is not `preview`, unless `ALLOW_TEST_RIG_PHOTOS=1`. An unset `EAS_BUILD_PROFILE` counts as non-preview (covers local Release, Xcode archive, prebuild+gradle, `expo export`, and `eas update`). Local `eas build --profile preview` works because `eas.json` preview env pins `EAS_BUILD_PROFILE=preview` (the profile is not inferred from the command line).
  - `npm run eas-build-pre-install` runs the tree checker (denylist, eas.json pins, unlisted assets; public-mode rules when the profile is unset or non-preview). It does not itself inspect the shell flag; app.config and Metro do that. The hook and checker resolve `eas.json` / `assets/test-only/` from a mobile-only EAS workdir as well as from the monorepo `mobile/` folder.
  - Metro throws if the flag is `"1"` in a production (`NODE_ENV=production`) bundle unless the profile is `preview` or `ALLOW_TEST_RIG_PHOTOS=1`.
  - `mobile/tools/build-android-apk.sh` runs `release:check` first and keeps the flag off unless `ALLOW_TEST_RIG_PHOTOS=1`.
  - Development / development-simulator EAS builds can include the pictures only when `ALLOW_TEST_RIG_PHOTOS=1` is set for that build.

## Before every IPA / APK

- `cd mobile && npm test` and `npx tsc --noEmit`
- `npm run test:release-bundle` (includes the hygiene check)
- `npm run bump-build` and commit `mobile/app.json`
