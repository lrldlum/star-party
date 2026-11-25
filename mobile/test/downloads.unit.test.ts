import { test } from "node:test";
import assert from "node:assert/strict";
import { asiairFilterName, downloadAllName, downloadAllUrl, downloadButton, downloadFileName, downloadItemFor, downloadUrl, normalizeFormat, zipContents } from "../src/downloads";
import { blankRig, fovText, joinRig, JUSTIN_DEFAULT, rigErrors, rigOptics, rigSubtitle } from "../src/rigs";

test("tab → download item", () => {
  assert.equal(downloadItemFor("Ha"), "Ha");
  assert.equal(downloadItemFor("color"), "color");
  assert.equal(downloadItemFor("rgb"), "RGB");
  assert.equal(downloadItemFor("sho"), "SHO");
  assert.equal(downloadItemFor("blend", { blendSource: "OIII", blendTarget: "B" }), "blend-OIII_B");
  assert.equal(downloadItemFor("palette", { palette: "Foraxx" }), "palette-Foraxx");
  assert.equal(downloadItemFor("auto"), "auto");
});

test("urls, formats and file names", () => {
  assert.equal(downloadUrl("http://h", 7, "SHO"), "http://h/api/parties/7/masters/SHO/download?format=fits");
  assert.equal(downloadUrl("http://h", "7", "blend-Ha_R", "tiff"), "http://h/api/parties/7/masters/blend-Ha_R/download?format=tiff");
  assert.equal(downloadAllUrl("http://h", 7, "png"), "http://h/api/parties/7/masters/download-all?format=png");
  assert.equal(normalizeFormat("JPG"), "jpeg");
  assert.equal(normalizeFormat("tif"), "tiff");
  assert.equal(normalizeFormat("exe"), "fits");
  assert.equal(downloadFileName("M42 Orion", "color"), "M42_Orion_Color_master.fits");
  assert.equal(downloadFileName("M42", "blend-Ha_R", "tiff"), "M42_Ha-to-R_master.tif");
  assert.equal(downloadFileName("M42", "SHO", "jpeg"), "M42_SHO_master.jpg");
  assert.equal(downloadAllName("M42"), "M42_masters_fits.zip");
  assert.equal(asiairFilterName("combine-color"), "Color_RGB");
});

test("download button greys a missing channel with the reason", () => {
  assert.deepEqual(downloadButton({ id: "SHO", label: "SHO composite", kind: "composite", available: false, reason: "Needs SII master", linear: true }, "SHO"),
    { text: "Download SHO", enabled: false, reason: "Needs SII master" });
  assert.deepEqual(downloadButton({ id: "color", label: "Color (OSC)", kind: "master", available: true, reason: null, linear: true }, "Color"),
    { text: "Download Color", enabled: true, reason: null });
  assert.equal(downloadButton(undefined, "Ha").enabled, false);
});

test("rig optics match the server", () => {
  const o = rigOptics(JUSTIN_DEFAULT)!;
  assert.equal(o.effective_focal_mm, 600);
  assert.equal(o.f_ratio, 4);
  assert.equal(o.image_scale_arcsec_px, 1.293);
  assert.deepEqual(o.fov_arcmin, [134.6, 90]);
  assert.equal(fovText(o), "2.2° × 1.5°"); // CDS 75b2656 nice-to-have 06: 1 decimal
  const red = rigOptics({ ...JUSTIN_DEFAULT, reducer: { model: "0.8x", factor: 0.8 }, binning: 2 })!;
  assert.equal(red.effective_focal_mm, 480);
  assert.equal(red.f_ratio, 3.2);
  assert.equal(red.image_scale_arcsec_px, +(206.265 * 3.76 * 2 / 480).toFixed(3));
  assert.deepEqual(red.binned_px, [3124, 2088]);
  assert.equal(rigSubtitle({ ...JUSTIN_DEFAULT, reducer: { model: "x", factor: 0.8 }, binning: 2 }), "ZWO ASI2600MC Pro · Justin's 600 mm Newtonian (150 mm f/4) · 0.8× · bin 2");
});

test("rig validation and join choice", () => {
  const e = rigErrors(blankRig());
  assert.deepEqual(Object.keys(e).sort(), ["aperture", "focal", "name", "pixel", "sensor"]);
  assert.equal(rigOptics(blankRig()), null);
  assert.match(rigErrors({ ...JUSTIN_DEFAULT, binning: 5 }).binning, /1x1, 2x2/);
  const rigs = [{ id: 1, is_default: false }, { id: 2, is_default: true }];
  assert.equal(joinRig(rigs), 2);
  assert.equal(joinRig(rigs, 1), 1);
  assert.equal(joinRig(rigs, 9), 2);
  assert.equal(joinRig([]), null);
});

test("Download all counts what the zip holds, saved products included", () => {
  const it = (id: string, kind: "master" | "composite" | "product", available = true) => ({ id, label: id, kind, available, reason: null, linear: true });
  const items = [...["color", "L", "R", "G", "B", "Ha", "OIII"].map((x) => it(x, "master")), it("SII", "master", false),
    it("RGB", "composite"), it("SHO", "composite", false), ...["blend-Ha_R", "combine-color", "palette-HOO", "auto"].map((x) => it(x, "product"))];
  assert.deepEqual(zipContents(items), { files: 12, text: "7 masters + RGB composite + 4 saved products · 12 files + README" });
});
