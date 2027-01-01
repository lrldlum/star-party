// Startup must reach Connect when the API is down, survive orientation lock failures, and show a root error screen.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createOrientationQueue } from "../src/orientationQueue";
import { isPortraitPath } from "../src/orientationPaths";
import { logRootError, rootErrorMessage, rootErrorVisible } from "../src/rootError";
import { restoreStartupSession, startupDestination } from "../src/startupSession";
import { STARTUP_TIMEOUT_MS, withAbortTimeout } from "../src/startupTimeout";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel: string) => fs.readFileSync(path.join(ROOT, rel), "utf8");

test("startup restore with a stored token reaches Connect without waiting on the API", async () => {
  let cookieCalls = 0;
  const started = Date.now();
  const session = await restoreStartupSession({
    restoreCookie: async () => { cookieCalls += 1; },
    getToken: async () => "tok",
  });
  assert.equal(session.authed, true);
  assert.equal(cookieCalls, 1);
  assert.equal(startupDestination(session.authed, false), "connect");
  assert.ok(Date.now() - started < 200);
  const index = read("app/index.tsx");
  assert.match(index, /restoreStartupSession/);
  assert.match(index, /Redirect href="\/connect"/);
  assert.doesNotMatch(index, /await hasValidSession\(\)/);
});

test("API unreachable or timeout still leaves a local session able to open Connect", async () => {
  const hanging = withAbortTimeout(() => new Promise(() => {}), 40);
  await assert.rejects(hanging, /timed out/);
  assert.equal(STARTUP_TIMEOUT_MS, 5000);

  const unreachable = await restoreStartupSession({
    getToken: async () => "tok",
  });
  assert.equal(startupDestination(unreachable.authed, false), "connect");

  const session = read("src/session.ts");
  assert.match(session, /timeoutMs: opts\.timeoutMs \?\? STARTUP_TIMEOUT_MS/);
  assert.match(session, /recover: false/);
  assert.match(session, /keep a local token so Connect can open offline/);
  assert.match(read("src/api.ts"), /withAbortTimeout/);
  assert.match(read("src/serverConfig.ts"), /ms = 5000/);
  assert.match(read("app/connect.tsx"), /connect-offline/);
  assert.match(read("app/connect.tsx"), /Retry/);
});

test("orientation lock failure does not throw, and repeats are skipped", async () => {
  const calls: string[] = [];
  const queue = createOrientationQueue(async (kind) => {
    calls.push(kind);
    throw new Error("lockAsync failed");
  });
  await queue.request("PORTRAIT");
  await queue.request("PORTRAIT");
  await queue.request("LANDSCAPE");
  assert.deepEqual(calls, ["PORTRAIT", "PORTRAIT", "LANDSCAPE"]);
  assert.equal(queue.current(), null);

  const skipped: string[] = [];
  const stable = createOrientationQueue(async (kind) => { skipped.push(kind); });
  await stable.request("PORTRAIT");
  await stable.request("PORTRAIT");
  assert.deepEqual(skipped, ["PORTRAIT"]);
  assert.equal(stable.current(), "PORTRAIT");

  const ok: string[] = [];
  const serial = createOrientationQueue(async (kind) => {
    ok.push(`start:${kind}`);
    await new Promise((resolve) => setTimeout(resolve, 20));
    ok.push(`end:${kind}`);
  });
  await Promise.all([serial.request("LANDSCAPE"), serial.request("PORTRAIT")]);
  assert.deepEqual(ok, ["start:LANDSCAPE", "end:LANDSCAPE", "start:PORTRAIT", "end:PORTRAIT"]);
  assert.equal(serial.current(), "PORTRAIT");

  assert.equal(isPortraitPath("/"), true);
  assert.equal(isPortraitPath("/connect"), true);
  assert.doesNotMatch(read("app/_layout.tsx"), /lockLandscape/);
  assert.match(read("src/landscapeLock.ts"), /createOrientationQueue/);
});

test("a render error is described for the root boundary and logged", () => {
  assert.equal(rootErrorMessage(new Error("boom")), "boom");
  assert.equal(rootErrorVisible("boom"), true);
  assert.equal(rootErrorVisible(""), false);
  const logged: string[] = [];
  const original = console.error;
  console.error = (msg?: unknown) => { logged.push(String(msg)); };
  try {
    logRootError(new Error("render failed"), { componentStack: "    in Boom" });
  } finally {
    console.error = original;
  }
  assert.match(logged[0] || "", /\[root\]/);
  assert.match(logged[0] || "", /render failed/);
  const boundary = read("src/RootErrorBoundary.tsx");
  assert.match(boundary, /root-error/);
  assert.match(boundary, /Retry/);
  assert.match(read("app/_layout.tsx"), /RootErrorBoundary/);
  assert.match(read("app/_layout.tsx"), /SplashScreen.hideAsync/);
  assert.match(read("src/SplashIntroOverlay.tsx"), /hideNativeSplash/);
});
