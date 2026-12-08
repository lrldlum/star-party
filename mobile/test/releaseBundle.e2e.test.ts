// QA IPA d8683d1 P3-1: the release JS bundle must not carry dev/tunnel leftovers.
// Exports the iOS release bundle exactly like EAS "preview" (expo export:embed, dev false, minified, eas.json preview
// env) into a temp dir and greps it. Slow (a full Metro build), so it is not in `npm test`; run `npm run test:release-bundle`
// before every IPA/APK build. The fast source/config half is test/releaseStrings.unit.test.ts.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// exp+stacktogether: the expo-dev-client scheme must not reach a release build (QA APK 1b99cdf P3-D).
const FORBIDDEN = ["127.0.0.1:8741", "10.0.2.2:8741", "trycloudflare", "exp+stacktogether"];

for (const platform of ["ios", "android"] as const) {
  test(`P3-1: ${platform} release bundle has no ${FORBIDDEN.join(" / ")}`, { timeout: 30 * 60_000 }, () => {
    const root = join(import.meta.dirname, "..");
    const env = JSON.parse(readFileSync(join(root, "eas.json"), "utf8")).build.preview.env as Record<string, string>;
    const dir = mkdtempSync(join(tmpdir(), `sp-release-${platform}-`));
    try {
      const out = join(dir, "main.jsbundle");
      execFileSync("npx", ["expo", "export:embed", "--platform", platform, "--dev", "false", "--minify", "true",
        "--entry-file", "node_modules/expo-router/entry.js", "--bundle-output", out, "--assets-dest", dir, "--reset-cache"],
        { cwd: root, env: { ...process.env, ...env, NODE_ENV: "production", EAS_BUILD_PROFILE: "preview" }, stdio: ["ignore", "ignore", "inherit"] });
      const js = readFileSync(out, "utf8");
      const hits = FORBIDDEN.flatMap((s) => {
        const found: string[] = [];
        for (let i = js.indexOf(s); i >= 0; i = js.indexOf(s, i + 1)) found.push(js.slice(Math.max(0, i - 60), i + s.length + 20));
        return found;
      });
      assert.ok(js.includes("https://app.polaroystarparty.com"), "baked API URL present");
      assert.deepEqual(hits, [], `leftover strings in the ${platform} release bundle:\n${hits.join("\n")}`);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
}
