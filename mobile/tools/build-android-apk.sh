#!/usr/bin/env bash
# Local, account-free sideload APK build (no EAS, no Play/AAB). Reproducible from main:
#   STARPARTY_KEYSTORE_PATH=/path/release.p12 STARPARTY_KEYSTORE_PASSWORD=... bash tools/build-android-apk.sh [out-dir]
# Needs JAVA_HOME (17) and ANDROID_HOME (SDK with build-tools + NDK). Uses the eas.json "preview" env (live URLs),
# a clean RELEASE prebuild (APP_VARIANT unset: no expo-dev-client), the patch-package'd node_modules from `npm ci`,
# and the env-driven signing from plugins/withAndroidReleaseSigning.js. Never pass the password on the command line.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=${1:-$PWD/apk-out}
: "${STARPARTY_KEYSTORE_PATH:?set STARPARTY_KEYSTORE_PATH}" "${STARPARTY_KEYSTORE_PASSWORD:?set STARPARTY_KEYSTORE_PASSWORD}"
unset APP_VARIANT
eval "$(node -e 'const e=require("./eas.json").build.preview.env;for(const[k,v]of Object.entries(e))console.log(`export ${k}=${JSON.stringify(v)}`)')"
export EXPO_PUBLIC_GIT_SHA=${EXPO_PUBLIC_GIT_SHA:-$(git rev-parse --short HEAD 2>/dev/null || echo local)}
export NODE_ENV=production CI=1
grep -q "safeExtGet('compileSdkVersion'" node_modules/react-native-wifi-reborn/android/build.gradle \
  || { echo "wifi-reborn patch not applied: run npm ci" >&2; exit 1; }
rm -rf android && npx expo prebuild --platform android --no-install
( cd android && nice -n 19 ./gradlew --no-daemon --console=plain --max-workers="${GRADLE_WORKERS:-4}" \
    -PreactNativeArchitectures="${ABIS:-armeabi-v7a,arm64-v8a,x86_64}" assembleRelease )
APK=android/app/build/outputs/apk/release/app-release.apk
BT=$(ls -d "$ANDROID_HOME"/build-tools/* | sort -V | tail -1)
"$BT/apksigner" verify --print-certs "$APK" | grep -E "SHA-256|DN"
VC=$(node -p 'require("./app.json").expo.android.versionCode')
mkdir -p "$OUT" && cp "$APK" "$OUT/starparty-$EXPO_PUBLIC_GIT_SHA-v$VC.apk"
sha256sum "$OUT/starparty-$EXPO_PUBLIC_GIT_SHA-v$VC.apk"
