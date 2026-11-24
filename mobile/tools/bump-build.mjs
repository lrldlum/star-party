#!/usr/bin/env node
// Bump the native build number before EVERY IPA/APK (AGENTS.md; QA d8683d1 P3-2): app.json expo.ios.buildNumber
// (CFBundleVersion) and expo.android.versionCode go up together by one. eas.json uses appVersionSource "local", so
// EAS (cloud or --local) builds with exactly these numbers. Usage (in mobile/): npm run bump-build  [-- --set N]
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const file = join(process.cwd(), "app.json");
const app = JSON.parse(readFileSync(file, "utf8"));
const cur = Math.max(Number(app.expo.ios?.buildNumber ?? 0) || 0, Number(app.expo.android?.versionCode ?? 0) || 0);
const i = process.argv.indexOf("--set");
const next = i > 0 ? Number(process.argv[i + 1]) : cur + 1;
if (!Number.isInteger(next) || next < 1 || next <= cur && i < 0) throw new Error(`bad build number ${next} (current ${cur})`);
app.expo.ios = { ...app.expo.ios, buildNumber: String(next) };
app.expo.android = { ...app.expo.android, versionCode: next };
writeFileSync(file, JSON.stringify(app, null, 2) + "\n");
console.log(`app.json: build ${next} (ios.buildNumber "${next}", android.versionCode ${next}; was ${cur}). Commit it with the build.`);
