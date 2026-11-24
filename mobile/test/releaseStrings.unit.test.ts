// QA IPA d8683d1 P3-1 (fast half; the bundle grep is test/releaseBundle.e2e.test.ts).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const root = join(import.meta.dirname, "..");
const walk = (d: string): string[] => readdirSync(d).flatMap((n) => {
  const p = join(d, n);
  return statSync(p).isDirectory() ? walk(p) : /\.(ts|tsx)$/.test(n) ? [p] : [];
});
const stripComments = (s: string) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`])\/\/.*$/gm, "$1");

test("P3-1: no trycloudflare string in app code or release config", () => {
  for (const f of [...walk(join(root, "src")), ...walk(join(root, "app"))]) {
    assert.doesNotMatch(stripComments(readFileSync(f, "utf8")), /trycloudflare/, f);
  }
  const eas = JSON.parse(readFileSync(join(root, "eas.json"), "utf8"));
  for (const p of ["preview", "production"]) assert.doesNotMatch(JSON.stringify(eas.build[p] ?? {}), /trycloudflare|127\.0\.0\.1|10\.0\.2\.2/, p);
  assert.equal(eas.build.preview.env.EXPO_PUBLIC_API_URL, "https://app.polaroystarparty.com");
});

test("P3-1: the local-server fallbacks (127.0.0.1:8741 / 10.0.2.2:8741) only exist behind __DEV__", () => {
  for (const f of [...walk(join(root, "src")), ...walk(join(root, "app"))]) {
    const lines = stripComments(readFileSync(f, "utf8")).split("\n");
    lines.forEach((line, i) => {
      if (/127\.0\.0\.1:8741|10\.0\.2\.2:8741/.test(line)) assert.match(line, /__DEV__/, `${f}:${i + 1} must be dev-only: ${line.trim()}`);
    });
  }
});

test("P3-1: the server input placeholder is the permanent address", () => {
  const row = readFileSync(join(root, "src/v5/ServerRow.tsx"), "utf8");
  assert.match(row, /placeholder="https:\/\/app\.polaroystarparty\.com"/);
});
