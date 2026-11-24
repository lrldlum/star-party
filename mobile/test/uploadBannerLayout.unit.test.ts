import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(__dirname, "..");

test("UploadBanner is docked in flex flow below the root Stack (never position: absolute)", () => {
  const banner = fs.readFileSync(path.join(ROOT, "src/UploadBanner.tsx"), "utf8").replace(/\/\/.*$/gm, "");
  const layout = fs.readFileSync(path.join(ROOT, "app/_layout.tsx"), "utf8");

  assert.doesNotMatch(
    banner,
    /position\s*:\s*["']absolute["']/,
    "UploadBanner must not float with position: absolute (overlaps WatchCard on party/[id])",
  );
  assert.match(banner, /testID="upload-banner-dock"/);
  assert.match(banner, /paddingBottom:\s*uploadBannerDockPaddingBottom\(insets\.bottom\)/);
  assert.match(
    layout,
    /<View style=\{\{\s*flex:\s*1,\s*overflow:\s*"hidden"\s*\}\}>\s*<Stack[\s\S]*<\/Stack>\s*<\/View>\s*<UploadBanner \/>/,
    "RootLayout must wrap Stack in a flex:1 container above UploadBanner so screens clip cleanly above the bar",
  );
});

test("uploadBannerDockPaddingBottom respects bottom safe-area inset", () => {
  const src = fs.readFileSync(path.join(ROOT, "src/UploadBanner.tsx"), "utf8");
  const fn = (insetBottom: number) => Math.max(10, Math.round(insetBottom) + 6);
  assert.match(src, /Math\.max\(10,\s*Math\.round\(insetBottom\)\s*\+\s*6\)/);
  assert.equal(fn(0), 10);
  assert.equal(fn(4), 10);
  assert.equal(fn(34), 40);
});

test("v5 UploadStrip: root dock hides on its own party route, pads all safe-area insets, no redundant Live view link", () => {
  const banner = fs.readFileSync(path.join(ROOT, "src/UploadBanner.tsx"), "utf8").replace(/\/\/.*$/gm, "");
  assert.match(banner, /rootStripHidden\(path, job\.partyId\)/);
  assert.match(banner, /paddingLeft:\s*insets\.left,\s*paddingRight:\s*insets\.right/);
  assert.doesNotMatch(banner, />\s*Live view\s*</);
  const room = fs.readFileSync(path.join(ROOT, "app/party/[id].tsx"), "utf8");
  assert.match(room, /<UploadStrip\b/, "the party screen renders the strip in its chat pane");
});
