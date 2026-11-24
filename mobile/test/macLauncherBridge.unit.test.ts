// QA B1 (ff06f8f): the Mac launcher's ASIAIR bridge was dead (the bundle had no EXPO_PUBLIC_SMB_BRIDGE) and the
// launcher had no server. The launcher now injects window.__STARPARTY_MAC_LAUNCHER__; the hosted web app has no
// bridge and says so plainly.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { launcherConfig } from "../src/serverConfig";
import { NO_DIRECT_SMB_ON_WEB, resolveSmbBridgeUrl } from "../src/asiair/rn/transport.web";

const loc = { protocol: "http:", host: "127.0.0.1:8780", origin: "http://127.0.0.1:8780" };
const page = (extra: any = {}, meta: string | null = null) => ({
  window: {
    location: loc,
    ...extra,
    document: { querySelector: (sel: string) => (meta && sel.includes(meta) ? { getAttribute: () => "same-origin" } : null) },
  },
});

test("B1: the launcher's injected config turns on its same-origin /smb-bridge (no build-time env needed)", () => {
  const g = page({ __STARPARTY_MAC_LAUNCHER__: { smbBridge: "same-origin", defaultServerUrl: "https://api.example.test/" } });
  assert.deepEqual(launcherConfig(g), { smbBridge: "same-origin", defaultServerUrl: "https://api.example.test" });
  assert.equal(resolveSmbBridgeUrl("", loc, g), "ws://127.0.0.1:8780/smb-bridge");
  assert.equal(resolveSmbBridgeUrl(undefined, { protocol: "https:", host: "mac.local:8443" }, g), "wss://mac.local:8443/smb-bridge");
  // the <meta> alone works too
  assert.equal(resolveSmbBridgeUrl("", loc, page({}, "starparty-smb-bridge")), "ws://127.0.0.1:8780/smb-bridge");
  // an explicit build-time EXPO_PUBLIC_SMB_BRIDGE still wins
  assert.equal(resolveSmbBridgeUrl("ws://127.0.0.1:18790/", loc, g), "ws://127.0.0.1:18790");
  assert.equal(resolveSmbBridgeUrl("same-origin", loc, page()), "ws://127.0.0.1:8780/smb-bridge");
});

test("B1: the FastAPI-hosted web app (no launcher config) has no bridge and a clear message", () => {
  const hosted = page({ __STARPARTY_SAME_ORIGIN__: true });
  assert.equal(launcherConfig(hosted), null);
  assert.equal(resolveSmbBridgeUrl("", loc, hosted), null);
  assert.match(NO_DIRECT_SMB_ON_WEB, /requires the iPhone app or the Mac launcher \(StarParty-Mac\.zip\)/);
  const ctl = fs.readFileSync(path.join(__dirname, "..", "src", "asiair", "rn", "controller.ts"), "utf8");
  const i = ctl.indexOf("const noDirect = directSmbUnavailable();");
  assert.ok(i > 0 && i < ctl.indexOf("await discoverAsiair({"), "checked before any scan");
  const native = fs.readFileSync(path.join(__dirname, "..", "src", "asiair", "rn", "transport.ts"), "utf8");
  assert.match(native, /export function directSmbUnavailable\(\): string \| null \{\s*return null;/);
});

test("B1: the launcher default server is validated and never 127.0.0.1:8741", () => {
  assert.equal(launcherConfig(page({ __STARPARTY_MAC_LAUNCHER__: { smbBridge: "same-origin", defaultServerUrl: "javascript:alert(1)" } }))?.defaultServerUrl, null);
  assert.equal(launcherConfig(page({ __STARPARTY_MAC_LAUNCHER__: { defaultServerUrl: "https://u:p@x.test" } })), null);
  assert.equal(launcherConfig({}), null);
  const api = fs.readFileSync(path.join(__dirname, "..", "src", "api.ts"), "utf8");
  const sameIdx = api.indexOf("sameOriginServer();");
  const launchIdx = api.indexOf("launcherConfig()?.defaultServerUrl");
  assert.ok(sameIdx > 0 && launchIdx > sameIdx && launchIdx < api.indexOf("EXPO_PUBLIC_API_URL"));
  // the web export bakes the iPhone app's server + stable config file (eas.json preview), not the 8741 dev default
  const build = fs.readFileSync(path.join(__dirname, "..", "..", "scripts", "build_webapp.sh"), "utf8");
  assert.match(build, /EXPO_PUBLIC_API_URL/);
  assert.match(build, /EXPO_PUBLIC_CONFIG_URL/);
});

test("B1: mac-launcher/server.mjs injects exactly what the app reads", () => {
  const srv = fs.readFileSync(path.join(__dirname, "..", "..", "mac-launcher", "server.mjs"), "utf8");
  assert.match(srv, /window\.__STARPARTY_MAC_LAUNCHER__=/);
  assert.match(srv, /<meta name="starparty-smb-bridge" content="same-origin">/);
  assert.match(srv, /smbBridge: "same-origin", defaultServerUrl/);
  assert.doesNotMatch(srv, /127\.0\.0\.1:8741/);
});
