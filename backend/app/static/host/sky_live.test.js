"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const sky = require("./sky_live");
const bortle = require("./bortle_live");

test("a degraded forecast replaces the mock yellow 69 on both cell classes", () => {
  let selector = "";
  const doc = {
    nodes: [{ textContent: "69" }],
    querySelectorAll(sel) { selector = sel; return this.nodes; },
    querySelector() { return null; },
    createElement() { return { setAttribute() {}, textContent: "" }; },
    body: { insertBefore() {} },
  };
  const state = sky.paint(doc, {
    degraded: true,
    source_status: { ephemeris: "ok", open_meteo: "down", "7timer": "down" },
  });
  assert.match(selector, /\.pc\.tn/);
  assert.match(selector, /\.c\.tn/);
  assert.equal(state.degraded, true);
  assert.equal(state.text, "\u2014");
  assert.equal(doc.nodes[0].textContent, "\u2014");
  assert.equal(sky.forecastUrl("", { latitude: 45, longitude: -69 }), "/api/sky/forecast?nights=1&lat=45&lon=-69");
  assert.equal(sky.forecastUrl("3", null), "/api/parties/3/sky/forecast?nights=1");
  assert.equal(sky.cellText({ degraded: false, hours: [{ cloud_cover: 12 }] }, "69").text, "12");
});

test("the sky link carries the party, embed, and red mode", () => {
  assert.equal(sky.href(3, false), "/static/host/sky.html?party=3&embed=1");
  assert.equal(sky.href(3, true), "/static/host/sky.html?party=3&embed=1&red=1");
});

test("Bortle precedence is SQM, then manual, then the estimate", () => {
  assert.equal(bortle.sourceOf({ sqm: 21.3, bortle_source: "manual", bortle: 4 }), "sqm");
  assert.equal(bortle.label({ sqm: 21.3, bortle: 4 }), "SQM measured");
  assert.equal(bortle.sourceOf({ bortle_source: "manual", bortle: 4 }), "manual");
  assert.equal(bortle.sourceOf({ bortle: 5, bortle_source: "estimated" }), "estimated");
  assert.deepEqual(bortle.patchBody("manual", 4), { bortle: 4, bortle_source: "manual" });
  assert.deepEqual(bortle.patchBody("sqm", 21.3), { sqm: 21.3 });
  assert.deepEqual(bortle.patchBody("clear-sqm"), { sqm: null });
});
