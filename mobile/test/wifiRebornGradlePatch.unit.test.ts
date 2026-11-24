// Android build: react-native-wifi-reborn 4.13.6 calls safeExtGet(compileSdkVersion, 31) with the *unquoted* Gradle
// property (null on Gradle 9 / AGP 9), so `gradlew` fails configuring ':react-native-wifi-reborn' with
// "does not specify compileSdk". patches/react-native-wifi-reborn+4.13.6.patch (applied by `postinstall`:
// patch-package) quotes the keys. This test reads the installed file, so it fails if the patch was not applied.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

test("react-native-wifi-reborn build.gradle passes ext keys as strings (Gradle 9 / AGP 9)", () => {
  const g = readFileSync(join(import.meta.dirname, "..", "node_modules/react-native-wifi-reborn/android/build.gradle"), "utf8");
  for (const k of ["compileSdkVersion", "minSdkVersion", "targetSdkVersion"]) {
    assert.ok(!new RegExp(`safeExtGet\\(${k},`).test(g), `unquoted safeExtGet(${k}, …) is still there`);
    assert.ok(g.includes(`safeExtGet('${k}',`), `safeExtGet('${k}', …) missing`);
  }
});
