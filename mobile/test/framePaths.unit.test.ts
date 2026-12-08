import assert from "node:assert/strict";
import { test } from "node:test";
import { describeSlot, emptyPaths, keepCalibration, listPlan, normFolder, parseFramePaths, shareForDrive, withSlot } from "../src/asiair/framePaths";
import { browseFolder, listCalibration, listLights } from "../src/asiair/listing";
import { SmbError, STATUS } from "../src/asiair/smb/client";
import { colors } from "../src/theme";

// In-memory ASIAIR: share -> folder -> entries.
function fakeConn(files: Record<string, string[]>) {
  const tree = (share: string) => ({
    async listDir(path: string) {
      const prefix = path ? `${share}:${path}/` : `${share}:`;
      const names = new Map<string, boolean>();
      for (const f of files[share] ?? []) {
        const full = `${share}:${f}`;
        if (!full.startsWith(prefix)) continue;
        const rest = full.slice(prefix.length).split("/");
        names.set(rest[0], rest.length > 1 || names.get(rest[0]) === true);
      }
      if (!names.size && path) throw new SmbError(STATUS.OBJECT_PATH_NOT_FOUND, "list");
      return [...names].map(([name, isDirectory]) => ({ name, isDirectory, size: isDirectory ? 0 : 50_000_000, mtime: 1 }));
    },
  });
  return { withTree: async (share: string, fn: (t: any) => Promise<any>) => fn(tree(share)) } as any;
}

const ASIAIR = {
  "EMMC Images": ["Autorun/Light/M42/Light_M42_300s_1.fit", "Autorun/Dark/Dark_300s_1.fit", "Autorun/Flat/Flat_1.fit"],
  "Udisk Images": [
    "Autorun/Light/M42/Light_M42_300s_2.fit",
    "Nights/Dec7/Light_M42_300s_3.fit",
    "Cal/Darks/-10C/frame_0001.fit",
    "Cal/Flats/L/frame_0002.fits",
    "Cal/BiasDF/Bias_0.001s_1.fit",
    "Cal/BiasDF/DarkFlat_2.5s_1.fit",
    "Cal/BiasDF/notes.txt",
  ],
};

test("folders are cleaned; .. and control characters are refused", () => {
  assert.equal(normFolder("/Cal\\Darks/./-10C/"), "Cal/Darks/-10C");
  assert.equal(normFolder(""), "");
  assert.throws(() => normFolder("../x"));
  assert.throws(() => normFolder("a\nb"));
});

test("stored or server JSON parses to the full shape; bad slots are unset", () => {
  const p = parseFramePaths({ paths: { light: { drive: "usb", folder: "/Nights/Dec7" }, dark: { drive: "tape", folder: "x" } } });
  assert.deepEqual(p, { light: { drive: "usb", folder: "Nights/Dec7" }, dark: null, flat: null, bias: null });
  assert.deepEqual(parseFramePaths("{oops"), emptyPaths());
  assert.deepEqual(parseFramePaths(JSON.stringify(p)), p);
  assert.equal(parseFramePaths({ light: { drive: "onboard", folder: "" } }).light?.drive, "emmc");
});

test("no setting: the old default walk on every drive (nothing changes for existing users)", () => {
  const { steps, missing } = listPlan(emptyPaths(), ["EMMC Images", "Udisk Images"]);
  assert.deepEqual(missing, []);
  assert.deepEqual(steps.filter((s) => s.kind === "light").map((s) => [s.share, s.roots]), [["EMMC Images", undefined], ["Udisk Images", undefined]]);
  assert.ok(steps.every((s) => !s.chosen));
});

test("each frame type from its own drive and folder; nothing hard-coded to Autorun/Light", () => {
  let paths = emptyPaths();
  paths = withSlot(paths, "light", { drive: "usb", folder: "Nights/Dec7" });
  paths = withSlot(paths, "dark", { drive: "usb", folder: "Cal/Darks" });
  paths = withSlot(paths, "flat", { drive: "usb", folder: "Cal/Flats" });
  paths = withSlot(paths, "bias", { drive: "usb", folder: "Cal/BiasDF" });
  const { steps } = listPlan(paths, ["EMMC Images", "Udisk Images"]);
  assert.deepEqual(steps.map((s) => [s.kind, s.share, s.roots?.[0]]), [
    ["light", "Udisk Images", "Nights/Dec7"], ["cal", "Udisk Images", "Cal/Darks"], ["cal", "Udisk Images", "Cal/Flats"], ["cal", "Udisk Images", "Cal/BiasDF"]]);
  // USB unplugged: its slots are reported, nothing is listed for them.
  const gone = listPlan(paths, ["EMMC Images"]);
  assert.deepEqual(gone.missing, ["light", "dark", "flat", "bias"]);
  assert.deepEqual(gone.steps, []);
  assert.equal(shareForDrive("usb", ["EMMC Images", "Udisk Images"]), "Udisk Images");
  assert.equal(shareForDrive("emmc", ["Udisk Images"]), null);
});

test("rows show the drive and folder, default or chosen", () => {
  const p = withSlot(emptyPaths(), "dark", { drive: "usb", folder: "Cal/Darks" });
  assert.deepEqual(describeSlot(p, "dark", "EMMC Images"), { drive: "USB drive", folder: "Cal/Darks", isDefault: false });
  assert.deepEqual(describeSlot(p, "light", "EMMC Images"), { drive: "Onboard (eMMC)", folder: "Autorun/Light or Plan/Light", isDefault: true });
});

test("listing: a chosen USB lights folder, and calibration from separate USB folders", async () => {
  const conn = fakeConn(ASIAIR);
  const lights = await listLights(conn, "Udisk Images", { roots: ["Nights/Dec7"] });
  assert.deepEqual(lights.map((l) => [l.path, l.target]), [["Nights/Dec7/Light_M42_300s_3.fit", "Dec7"]]);
  const darks = await listCalibration(conn, "Udisk Images", ["dark"], 2, { roots: ["Cal/Darks"] });
  assert.deepEqual(darks.map((d) => [d.path, d.frameType]), [["Cal/Darks/-10C/frame_0001.fit", "dark"]]);
  const flats = await listCalibration(conn, "Udisk Images", ["flat"], 2, { roots: ["Cal/Flats"] });
  assert.deepEqual(flats.map((d) => d.frameType), ["flat"]);
  const bias = await listCalibration(conn, "Udisk Images", ["bias", "darkflat"], 2, { roots: ["Cal/BiasDF"] });
  assert.deepEqual(bias.map((d) => [d.name, d.frameType]), [["Bias_0.001s_1.fit", "bias"], ["DarkFlat_2.5s_1.fit", "darkflat"]]);
  // Default calibration walk is unchanged.
  const def = await listCalibration(conn, "EMMC Images", ["dark", "flat"]);
  assert.deepEqual(def.map((d) => d.frameType).sort(), ["dark", "flat"]);
});

test("calibration kept: chosen folders on any drive, defaults only on the lights drive", () => {
  const files = [{ share: "Udisk Images", path: "Cal/Darks/a.fit" }, { share: "Udisk Images", path: "Autorun/Dark/b.fit" }, { share: "EMMC Images", path: "Autorun/Flat/c.fit" }];
  const kept = keepCalibration(files, "EMMC Images", new Set(["Udisk Images/Cal/Darks/a.fit"]));
  assert.deepEqual(kept.map((f) => f.path), ["Cal/Darks/a.fit", "Autorun/Flat/c.fit"]);
});

test("folder browser lists sub-folders and counts FITS files", async () => {
  const conn = fakeConn(ASIAIR);
  assert.deepEqual((await browseFolder(conn, "Udisk Images", "")).dirs.map((d) => d.name), ["Autorun", "Cal", "Nights"]);
  const cal = await browseFolder(conn, "Udisk Images", "Cal/BiasDF");
  assert.deepEqual(cal, { dirs: [], fits: 2 });
  assert.deepEqual(await browseFolder(conn, "Udisk Images", "Nope"), { dirs: [], fits: 0 });
});

test("STARLINKED theme: palette values and no red outside night mode", () => {
  assert.equal(colors.bg, "#080C16");
  assert.equal(colors.window, "#121A2A");
  assert.equal(colors.panel, "#101827");
  assert.equal(colors.line, "#1E2A3D");
  assert.equal(colors.pri, "#644DC4");
  assert.equal(colors.pri2, "#A997FF");
  assert.equal(colors.navSel, "#302752");
  assert.equal(colors.acc, "#3D8273");
  assert.equal(colors.accBg, "#203946");
  for (const [key, value] of Object.entries(colors)) {
    const m = /^#([0-9A-F]{2})([0-9A-F]{2})([0-9A-F]{2})$/i.exec(value);
    if (!m) continue;
    const [r, g, b] = m.slice(1).map((h) => parseInt(h, 16));
    assert.ok(!(r > 150 && r > g * 1.6 && r > b * 1.6), `${key} ${value} is red`);
  }
});

test("web night mode is opt-in only: no clock rule in the root layout", async () => {
  const { readFileSync } = await import("node:fs");
  const src = readFileSync(new URL("../app/_layout.tsx", import.meta.url), "utf8");
  assert.ok(!/getHours\(\)/.test(src));
  assert.ok(src.includes('classList.toggle("night", saved === "1")'));
});
