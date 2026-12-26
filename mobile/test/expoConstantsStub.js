// Test harness only. The live-room bundle runs in a browser, where the real app gets
// expo-constants' web build. esbuild resolves the package to build/Constants.js, which
// imports expo-modules-core's type-only ts-declarations and fails to bundle. diag.ts
// only reads the version fields, so a stub is enough for the harness.
export default { expoConfig: { version: "harness" }, nativeBuildVersion: "" };
