import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { IMAGING_CATALOG, catalogPhotoUrl, searchImagingCatalog } from "../src/imagingCatalog";
import { applyCatalogSelection, targetPickFromForm } from "../src/targetSelection";

test("visual catalog search matches name, catalog ID and common aliases", () => {
  assert.equal(searchImagingCatalog("Orion")[0]?.id, "M42");
  assert.ok(searchImagingCatalog("Orion").some((row) => row.id === "IC434"));
  assert.equal(searchImagingCatalog("M42")[0]?.designation, "M42");
  assert.equal(searchImagingCatalog("NGC 7000")[0]?.id, "NGC7000");
  assert.equal(searchImagingCatalog("Andromeda")[0]?.id, "M31");
  assert.equal(searchImagingCatalog("Horsehead")[0]?.id, "IC434");
  assert.equal(searchImagingCatalog("no-such-target").length, 0);
});

test("visual catalog filters nebulae, galaxies and clusters", () => {
  const nebulae = searchImagingCatalog("", "nebula");
  const galaxies = searchImagingCatalog("", "galaxy");
  const clusters = searchImagingCatalog("", "cluster");
  assert.ok(nebulae.length >= 8 && nebulae.every((row) => row.kind === "nebula"));
  assert.ok(galaxies.length >= 8 && galaxies.every((row) => row.kind === "galaxy"));
  assert.ok(clusters.length >= 6 && clusters.every((row) => row.kind === "cluster"));
  assert.equal(searchImagingCatalog("", "all").length, IMAGING_CATALOG.length);
});

test("every catalog card has a local photo path", () => {
  for (const target of IMAGING_CATALOG) {
    assert.match(catalogPhotoUrl(target), /^\/static\/starboard\/photos\/[A-Z0-9]+\.jpg$/);
  }
});

test("tapping a catalog card fills Step 2 name, catalog ID, RA and Dec", () => {
  const m42 = IMAGING_CATALOG.find((row) => row.id === "M42")!;
  const form = applyCatalogSelection(m42);
  assert.equal(form.picked?.name, "M42 · Orion Nebula");
  assert.equal(form.picked?.designation, "M42");
  assert.equal(form.manual, "M42 · Orion Nebula");
  assert.equal(form.ra, "83.8221");
  assert.equal(form.dec, "-5.3911");
  assert.deepEqual(targetPickFromForm(form), { name: "M42 · Orion Nebula", ra: 83.8221, dec: -5.3911 });
});

test("Create a Star Party Step 2 wires the visual catalog into the existing form", () => {
  const create = readFileSync(new URL("../app/party/create.tsx", import.meta.url), "utf8");
  const picker = readFileSync(new URL("../src/TargetCatalogPicker.tsx", import.meta.url), "utf8");
  assert.match(create, /TargetCatalogPicker/);
  assert.match(create, /applyCatalogSelection/);
  assert.match(create, /Catalog name or custom target name/); // wave-2 (#99) relabeled this field
  assert.match(create, /Start a PC \/ GPU party on the computer running Star Party/);
  assert.match(picker, /Tonight's Best/);
  assert.match(picker, /catalog-search/);
  assert.match(picker, /onPick\(target\)/);
  assert.match(picker, /filter === "tonight" && !tonight.ok \? null/);
});
