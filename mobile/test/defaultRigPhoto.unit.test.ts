// Layout B default rig picture: gear match, uploaded photo wins, flag off by default,
// slot mapping, badge C short codes. The unlicensed PNGs are not imported here.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import {
  badgeCLines, badgeCShowsText, badgeCVisibleLines, cameraShort, defaultPhotoSlot, defaultRigPhotoFlagOn, gearFocalMm, hasUploadedPhoto,
  isAsi2600mc, isNewtonian550to650, matchesJustinsDefaultGear, noPhotoAvatarHint, scopeShort, slotRadius,
  usesDefaultRigPhoto,
} from "../src/defaultRigPhoto";

const justin = { camera: "ZWO ASI2600MC Pro", telescope: "Justin's 600 mm Newtonian (150 mm f/4)", focal_mm: 600 };

test("flag is off by default (photos never leak into a build that did not opt in)", () => {
  const prev = process.env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO;
  delete process.env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO;
  assert.equal(defaultRigPhotoFlagOn(), false);
  assert.equal(usesDefaultRigPhoto(justin), false);
  process.env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO = "1";
  assert.equal(defaultRigPhotoFlagOn(), true);
  assert.equal(usesDefaultRigPhoto(justin), true);
  process.env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO = "0";
  assert.equal(defaultRigPhotoFlagOn(), false);
  if (prev === undefined) delete process.env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO;
  else process.env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO = prev;
});

test("ASI2600MC aliases match; MM / other cameras do not", () => {
  for (const c of ["ASI2600MC", "ZWO ASI2600MC Pro", "ASI2600MC Air", "ASI2600MC-P", "asi2600mc", "2600MC"]) {
    assert.equal(isAsi2600mc(c), true, c);
  }
  for (const c of ["ASI2600MM", "ASI2600MM Pro", "ASI533MC", "EOS R8", "ASI585MC", ""]) {
    assert.equal(isAsi2600mc(c), false, c);
  }
});

test("Newtonian 550–650 mm matches; other types or focals do not", () => {
  assert.equal(isNewtonian550to650("600 mm Newtonian", 600), true);
  assert.equal(isNewtonian550to650("Sky-Watcher Quattro 150P", null), true);
  assert.equal(isNewtonian550to650("150PDS", 600), true);
  assert.equal(isNewtonian550to650("Newtonian", 550), true);
  assert.equal(isNewtonian550to650("Newtonian", 650), true);
  assert.equal(isNewtonian550to650("Newton 600mm"), true);
  assert.equal(isNewtonian550to650("Newtonian", 500), false);
  assert.equal(isNewtonian550to650("Newtonian", 700), false);
  assert.equal(isNewtonian550to650("RedCat 51", 250), false);
  assert.equal(isNewtonian550to650("RASA 8", 400), false);
  assert.equal(isNewtonian550to650("C8", 2032), false);
});

test("default photo only when flag on, no upload, and both camera and scope match", () => {
  const on = { enabled: true };
  assert.equal(usesDefaultRigPhoto(justin, on), true);
  assert.equal(usesDefaultRigPhoto({ camera: { model: "ASI2600MC Air" }, telescope: { model: "Quattro 150P", focal_mm: 600 } }, on), true);
  assert.equal(usesDefaultRigPhoto({ camera: "ASI2600MC", telescope: "RedCat 51", focal_mm: 250 }, on), false);
  assert.equal(usesDefaultRigPhoto({ camera: "ASI533MM", telescope: "600 mm Newtonian", focal_mm: 600 }, on), false);
  assert.equal(usesDefaultRigPhoto({ camera: "ASI2600MC" }, on), false);
  const upload = { "512": "/api/rig-photos/4/1/abc_512.jpg" };
  assert.equal(hasUploadedPhoto(upload), true);
  assert.equal(usesDefaultRigPhoto({ ...justin, photo: upload }, on), false);
  assert.equal(usesDefaultRigPhoto(justin, { enabled: true, photo: upload }), false);
  assert.equal(usesDefaultRigPhoto(justin, { enabled: false }), false);
});

test("slot mapping: 112/88 hero, 64 card (never a 64 circle), 44 switcher, 36 header, 32 stack; <=22 none", () => {
  assert.equal(defaultPhotoSlot(112), "profile_112");
  assert.equal(defaultPhotoSlot(88), "profile_112");
  assert.equal(defaultPhotoSlot(84), "profile_112");
  assert.equal(defaultPhotoSlot(64), "card_64");
  assert.equal(defaultPhotoSlot(56, "card"), "card_64");
  assert.equal(defaultPhotoSlot(64, "circle"), "card_64"); // no 64 pt circle
  assert.equal(defaultPhotoSlot(44), "switcher_44");
  assert.equal(defaultPhotoSlot(46), "switcher_44");
  assert.equal(defaultPhotoSlot(36), "header_36");
  assert.equal(defaultPhotoSlot(32), "stack_32");
  assert.equal(defaultPhotoSlot(22), null);
  assert.equal(defaultPhotoSlot(18), null);
  assert.equal(slotRadius("card_64", 56), 14);
  assert.equal(slotRadius("profile_112", 112), 56);
  assert.equal(slotRadius("header_36", 36), 18);
});

test("badge C short codes: vendor stripped, compact camera and scope", () => {
  assert.equal(cameraShort("ZWO ASI2600MC Pro"), "2600MC");
  assert.equal(cameraShort("ASI2600MC Air"), "2600MC");
  assert.equal(cameraShort("ASI533MM Pro"), "533MM");
  assert.equal(cameraShort("EOS R8"), "EOS R8");
  assert.equal(scopeShort("Justin's 600 mm Newtonian", 600), "600 N");
  assert.equal(scopeShort("RedCat 51", 250), "250 R");
  assert.equal(scopeShort("RASA 8", 400), "RASA 8");
  assert.equal(scopeShort("C8", 2032), "C8");
  assert.deepEqual(badgeCLines(justin), { cam: "2600MC", scope: "600 N" });
});

test("tracked web export must not contain the test-only default-rig photos", () => {
  const root = join(__dirname, "../../backend/app/static/webapp");
  if (!existsSync(root)) return; // nothing tracked to scan
  const needles = ["default-rig-b", "test-only/default-rig", "asi2600mc_quattro150p", "EXPO_PUBLIC_DEFAULT_RIG_PHOTO"];
  const hits: string[] = [];
  const walk = (d: string) => {
    for (const name of readdirSync(d)) {
      const p = join(d, name);
      const st = statSync(p);
      if (st.isDirectory()) walk(p);
      else if (/\.(js|css|html|json|map|txt)$/i.test(name) || st.size < 5_000_000) {
        const buf = readFileSync(p);
        const text = buf.toString("utf8");
        for (const n of needles) if (text.includes(n)) hits.push(`${p}: ${n}`);
      }
    }
  };
  walk(root);
  assert.deepEqual(hits, []);
});

test("badge C at 32 pt is glyph-only and never draws two lines of text", () => {
  const lines = badgeCLines(justin);
  assert.ok(lines.cam && lines.scope, "fixture should have two short codes available");
  assert.deepEqual(badgeCVisibleLines(32, lines), []);
  assert.deepEqual(badgeCVisibleLines(24, lines), []);
  assert.equal(badgeCShowsText(32), false);
  // Larger sizes may still show short codes; 32 must not.
  assert.deepEqual(badgeCVisibleLines(44, lines), ["2600MC", "600 N"]);
  assert.equal(badgeCShowsText(44), true);
  assert.ok(badgeCVisibleLines(32, lines).length < 2);
});

test("P3-G: ASI2600MC Pro Cooled / Pro Color / Pro Astro Camera match; Duo does not", () => {
  for (const c of ["ASI2600MC Pro Cooled", "ASI2600MC Cooled", "ASI2600MC Pro Color", "ASI2600MC Pro Astro Camera", "ZWO ASI2600MC Pro Color"]) {
    assert.equal(isAsi2600mc(c), true, c);
  }
  assert.equal(isAsi2600mc("ASI2600MC Duo"), false);
});

test("P3-4: trailing suffixes after ASI2600MC still match; Duo stays excluded", () => {
  for (const c of [
    "ZWO ASI2600MC Pro (USB3)",
    "ASI2600MC Pro, USB 3",
    "ASI2600MC Pro USB3.0",
    "ASI2600MC / ASI174MM",
    "ASI2600MC (USB3)",
    "ASI2600MC, USB 3",
  ]) {
    assert.equal(isAsi2600mc(c), true, c);
  }
  assert.equal(isAsi2600mc("ASI2600MC Duo"), false);
  assert.equal(isAsi2600mc("ASI2600MCDuo"), false);
  assert.equal(isAsi2600mc("ASI2600MM / ASI174MM"), false);
});

test("P3-H: NaN (and other non-finite) focal lengths do not match", () => {
  assert.equal(isNewtonian550to650("Newtonian", NaN), false);
  assert.equal(isNewtonian550to650("Newtonian", Infinity), false);
  assert.equal(isNewtonian550to650("Newtonian", undefined), false);
});

test("P3-I: explicit opts.photo null must not hide the rig's own upload", () => {
  const upload = { "512": "/api/rig-photos/4/1/abc_512.jpg" };
  assert.equal(usesDefaultRigPhoto({ ...justin, photo: upload }, { enabled: true, photo: null }), false);
  assert.equal(usesDefaultRigPhoto({ ...justin, photo: upload }, { enabled: true, photo: undefined }), false);
});

test("P3-F: default-photo match uses raw telescope focal, not public_rig effective focal", () => {
  // SPEC: "Newtonian at 550–650 mm" is the tube's native focal length. A 0.8x reducer
  // (effective 480) must not change whether this 600 mm Newt gets the default picture.
  const profile = { camera: "ASI2600MC Pro", telescope: { model: "600 mm Newtonian", focal_mm: 600 } };
  const header = { camera: "ASI2600MC Pro", telescope: "600 mm Newtonian", focal_mm: 480 }; // public_rig effective
  const quattroPublic = { camera: "ASI2600MC Pro", telescope: "Sky-Watcher Quattro 150P", focal_mm: 480 };
  assert.equal(gearFocalMm(profile), 600);
  assert.equal(gearFocalMm(header), 600);
  assert.equal(gearFocalMm(quattroPublic), 600);
  assert.equal(matchesJustinsDefaultGear(profile), true);
  assert.equal(matchesJustinsDefaultGear(header), true);
  assert.equal(matchesJustinsDefaultGear(quattroPublic), true);
  // A genuinely 480 mm Newt (raw) is out of range.
  assert.equal(matchesJustinsDefaultGear({ camera: "ASI2600MC Pro", telescope: { model: "Newtonian", focal_mm: 480 } }), false);
});

test("P3-J: rig-editor hint mentions the default picture when that is what will show", () => {
  assert.equal(noPhotoAvatarHint(justin, { enabled: true }), "No photo? We'll use a default picture like the one above.");
  assert.equal(noPhotoAvatarHint(justin, { enabled: false }), "No photo? We'll use a badge like the one above.");
  assert.equal(noPhotoAvatarHint({ camera: "ASI533MM", telescope: "600 mm Newtonian", focal_mm: 600 }, { enabled: true }),
    "No photo? We'll use a badge like the one above.");
});
