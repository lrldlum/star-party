// Typing only ever types: no global keyboard shortcut (night mode "n", option selection, ...) anywhere in the web UI,
// the host's own pages or the Windows desktop shell. Native controls (Tab, Enter, Esc, arrows) are left to the browser.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.join(__dirname, "..", "..");
const DIRS = ["mobile/app", "mobile/src", "host/web/static", "host/uploader/static", "backend/app/static/starboard", "packaging/windows/desktop"];
const SKIP = /node_modules|win-unpacked|overlay|\.test\.|\.unit\.|client-stage|shot/;
const GLOBAL_KEY = /(window|document|doc|body|globalThis)\s*\.\s*addEventListener\(\s*["'`]key(down|up|press)["'`]|globalShortcut|before-input-event|useHotkeys?\(|hotkeys?\(/;

function walk(dir: string, out: string[] = []): string[] {
  if (!fs.existsSync(dir)) return out;
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (SKIP.test(p)) continue;
    if (e.isDirectory()) walk(p, out);
    else if (/\.(tsx?|jsx?|mjs|html)$/.test(e.name)) out.push(p);
  }
  return out;
}

test("no global key handler exists in the UI sources or the desktop shell", () => {
  const hits: string[] = [];
  for (const d of DIRS) {
    for (const f of walk(path.join(ROOT, d))) {
      if (GLOBAL_KEY.test(fs.readFileSync(f, "utf8"))) hits.push(path.relative(ROOT, f));
    }
  }
  assert.deepEqual(hits, []);
});

test("the injected desktop page script has no key handler either", () => {
  const src = fs.readFileSync(path.join(ROOT, "backend/app/webapp.py"), "utf8");
  assert.ok(!/addEventListener\(\s*\\?["']key/.test(src));
});
