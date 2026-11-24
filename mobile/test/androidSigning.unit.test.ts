// QA APK 1b99cdf P3-B: release signing lives in the repo as a config plugin that reads the keystore path and password
// from the environment at Gradle time. The key and password must never be committed.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { join } from "node:path";

const require = createRequire(import.meta.url);
const ROOT = join(import.meta.dirname, "..");
const { patchBuildGradle } = require(join(ROOT, "plugins/withAndroidReleaseSigning.js"));

// The relevant part of the SDK 58 template app/build.gradle.
const TEMPLATE = `android {
    signingConfigs {
        debug {
            storeFile file('debug.keystore')
            storePassword 'android'
            keyAlias 'androiddebugkey'
            keyPassword 'android'
        }
    }
    buildTypes {
        debug {
            signingConfig signingConfigs.debug
        }
        release {
            // Caution! In production, you need to generate your own keystore file.
            // see https://reactnative.dev/docs/signed-apk-android.
            signingConfig signingConfigs.debug
            minifyEnabled enableMinifyInReleaseBuilds
        }
    }
}
`;

test("release signingConfig comes from env, debug stays debug, release packaging without a key fails", () => {
  const out = patchBuildGradle(TEMPLATE);
  assert.match(out, /storeFile file\(ks\)/);
  assert.match(out, /System\.getenv\('STARPARTY_KEYSTORE_PASSWORD'\)/);
  assert.match(out, /signingConfig System\.getenv\('STARPARTY_KEYSTORE_PATH'\) \? signingConfigs\.release : signingConfigs\.debug/);
  assert.match(out, /debug \{\n            signingConfig signingConfigs\.debug/, "debug build type unchanged");
  assert.match(out, /throw new GradleException\("Release signing: set STARPARTY_KEYSTORE_PATH/);
  assert.equal(patchBuildGradle(out), out, "idempotent");
});

test("no release keystore or password file is tracked", () => {
  const files = execFileSync("git", ["ls-files"], { cwd: join(ROOT, ".."), encoding: "utf8" }).split("\n");
  const bad = files.filter((f) => /\.(p12|jks|keystore|pfx)$/i.test(f) && !/debug\.keystore$/.test(f) || /keystore\.password|signing\.properties$/i.test(f));
  assert.deepEqual(bad, []);
});
