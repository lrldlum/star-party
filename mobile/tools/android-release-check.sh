#!/usr/bin/env bash
# Prebuild a RELEASE android/ tree (APP_VARIANT unset), merge the release manifest and list the Gradle projects, then
# run test/androidRelease.unit.test.ts against them (REQUIRE_ANDROID_RELEASE=1, so nothing is skipped).
# Light: no native compile. Needs JAVA_HOME and ANDROID_HOME. `--keep` reuses an existing android/ tree.
set -euo pipefail
cd "$(dirname "$0")/.."
unset APP_VARIANT
[ "${1:-}" = "--keep" ] && [ -d android ] || { rm -rf android; npx expo prebuild --platform android --no-install >/dev/null; }
( cd android && nice -n 19 ./gradlew --no-daemon --console=plain -q projects > /tmp/sp-release-projects.$$ \
  && mkdir -p build && mv /tmp/sp-release-projects.$$ build/release-projects.txt \
  && nice -n 19 ./gradlew --no-daemon --console=plain --max-workers=2 :app:processReleaseMainManifest )
REQUIRE_ANDROID_RELEASE=1 npx tsx --test test/androidRelease.unit.test.ts
