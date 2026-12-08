// Rig avatars (SPEC 1.2-1.4): fallback badge colours match the design's gen.py, photo size choice, the card stack.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { avatarStack, avatarStackZIndex, badgeColors, badgeShowsInitial, gearLine, initialOf, memberRowText, opticsLine, photoFor } from "../src/avatar";

test("fallback badge colours = design gen.py (FNV-1a of the lower-cased name, hsl 42/30 and 85/86)", () => {
  assert.deepEqual(badgeColors("Justin"), { hue: 292, bg: "#642C6C", glyph: "#F1BCF9" });
  assert.deepEqual(badgeColors("sam"), { hue: 356, bg: "#6C2C30", glyph: "#F9BCC1" });
  assert.deepEqual(badgeColors("Kai"), { hue: 272, bg: "#4E2C6C", glyph: "#DDBCF9" });
  assert.deepEqual(badgeColors("MARCO"), { hue: 157, bg: "#2C6C53", glyph: "#BCF9E2" });
  assert.equal(badgeColors("Justin").bg, badgeColors("justin").bg); // stable per handle
});

test("badge: initial at <= 22 pt, telescope glyph at >= 24 pt", () => {
  assert.equal(badgeShowsInitial(20), true);
  assert.equal(badgeShowsInitial(22), true);
  assert.equal(badgeShowsInitial(24), false);
  assert.equal(initialOf(" kai"), "K");
  assert.equal(initialOf(""), "?");
});

test("photo size: smallest at >= 2x the drawn size, else the largest; relative URLs get the server", () => {
  const p = { "96": "/api/rig-photos/4/1/abc_96.jpg", "192": "/api/rig-photos/4/1/abc_192.jpg", "512": "/api/rig-photos/4/1/abc_512.jpg" };
  assert.equal(photoFor(p, 36, "https://s"), "https://s/api/rig-photos/4/1/abc_96.jpg");
  assert.equal(photoFor(p, 60), "/api/rig-photos/4/1/abc_192.jpg");
  assert.equal(photoFor(p, 112), "/api/rig-photos/4/1/abc_512.jpg");
  assert.equal(photoFor(p, 400), "/api/rig-photos/4/1/abc_512.jpg");
  assert.equal(photoFor(null, 36), null);
});

test("card stack: max 4 avatars + '+N'; text '7 rigs shooting now' or first names", () => {
  const ms = Array.from({ length: 7 }, (_, i) => ({ id: i, display_name: `M${i}`, shooting: true }));
  assert.deepEqual(avatarStack(ms).shown.map((m) => m.id), [0, 1, 2, 3]);
  assert.equal(avatarStack(ms).extra, 3);
  assert.equal(avatarStack(ms.slice(0, 4)).extra, 0);
  assert.deepEqual(memberRowText(ms), { bold: "7 rigs", rest: " shooting now" });
  assert.deepEqual(memberRowText([{ id: 1, display_name: "Justin", shooting: true }]), { bold: "1 rig", rest: " shooting now" });
  const idle = ["Justin", "Sam", "Kai"].map((n, i) => ({ id: i, display_name: n }));
  assert.deepEqual(memberRowText(idle), { bold: "Justin", rest: ", Sam, Kai" });
});

test("gear and optics lines", () => {
  assert.equal(gearLine({ camera: "ASI2600MC Pro", telescope: "RedCat 51" }), "ASI2600MC Pro · RedCat 51");
  assert.equal(gearLine(null), "No rig yet");
  assert.equal(opticsLine({ image_scale: 3.1023, fov_deg: [5.38, 3.6] }), "3.10″/px · 5.4° × 3.6°");
  assert.equal(opticsLine({ image_scale: null }), null);
});

test("avatar stack z-order: host / leftmost (index 0) sits on top of later members (SPEC 1.2, design gen.py)", () => {
  // Host is first in the API list; first item gets the highest zIndex and sits on top.
  // 10-i matches the official stack HTML (z-index:{10-i}).
  assert.equal(avatarStackZIndex(0), 10);
  assert.equal(avatarStackZIndex(1), 9);
  assert.equal(avatarStackZIndex(2), 8);
  assert.ok(avatarStackZIndex(0) > avatarStackZIndex(1), "Justin (first) must render on top of Maya (second), not underneath");
  const ms = ["Justin", "Maya", "Sam"].map((n, i) => ({ id: i, display_name: n, is_host: i === 0 }));
  assert.deepEqual(avatarStack(ms).shown.map((m) => m.display_name), ["Justin", "Maya", "Sam"]);
  assert.ok(avatarStackZIndex(0) > avatarStackZIndex(ms.length - 1));
  const stackSrc = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "../src/AvatarStack.tsx"), "utf8");
  assert.match(stackSrc, /zIndex:\s*avatarStackZIndex\(i\)/);
  assert.match(stackSrc, /elevation:\s*avatarStackZIndex\(i\)/);
  // Must not invert the order (later items on top).
  assert.doesNotMatch(stackSrc, /avatarStackZIndex\([^)]*length/);
});
