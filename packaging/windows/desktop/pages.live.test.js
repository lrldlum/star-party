"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const { JSDOM } = require("jsdom");

const HOST = path.resolve(__dirname, "../../../backend/app/static/host");
const sky = require(path.join(HOST, "sky_live.js"));
const bortle = require(path.join(HOST, "bortle_live.js"));

function shipped(name) {
  const html = fs.readFileSync(path.join(HOST, name), "utf8");
  return new JSDOM(html).window.document;
}

test("rendering Bortle 7 on the shipped page keeps the scale and the tile", () => {
  const doc = shipped("bortle.html");
  const before = doc.body.children.length;
  bortle.render(doc, { bortle: 7, bortle_source: "manual", latitude: 38.9, longitude: -79.9 });
  assert.ok(doc.body.children.length >= before);
  assert.ok(doc.querySelector(".bmain"));
  assert.equal(doc.querySelectorAll(".srow2 .bch").length, 9);
  assert.deepEqual(
    [...doc.querySelectorAll(".srow2 .bch")].map((node) => node.textContent),
    ["B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "B9"],
  );
  assert.match(doc.querySelector(".bmain .bch").textContent, /B7/);
  assert.match(doc.body.textContent, /Manual · Bortle 7/);
  assert.notEqual(doc.body.textContent.trim(), "Manual · Bortle 7 · 38.90° N 79.90° W");
  assert.equal(doc.querySelector("[data-sky-party]").textContent, "\u2014");
  assert.equal(doc.body.getAttribute("data-bortle-source"), null);
});

test("painting the shipped Sky page keeps the grid and drops the mock chip", () => {
  const doc = shipped("sky.html");
  const before = doc.body.children.length;
  sky.paint(doc, {
    degraded: false,
    location: { latitude: 38.9, longitude: -79.9, utc_offset_seconds: -18000 },
    hours: [{
      time: "2026-12-15T23:12:00Z",
      utc_offset_seconds: -18000,
      cloud_cover: 11,
      transparency: 8,
      rating: "green",
    }],
    nights_summary: [{ date: "2026-12-15", best_time: "2026-12-16T04:12:00Z", best_rating: "green" }],
    darkness: { windows: [{ start: "2026-12-15T22:43:00Z", end: "2026-12-16T10:16:00Z" }] },
    moon: { rise: "2026-12-16T11:04:00Z", phase_name: "crescent", illumination: 0.1 },
  });
  assert.ok(doc.body.children.length >= before);
  assert.ok(doc.querySelectorAll(".gr").length > 5);
  assert.ok(doc.querySelector(".bmain") === null);
  assert.equal(doc.querySelector("[data-sky-party]").textContent, "\u2014");
  assert.equal(doc.querySelector("[data-sky-party-detail]").textContent, "\u2014");
  assert.equal(doc.querySelector("[data-sky-header-dawn]").textContent, "5:16 AM");
  assert.equal(doc.querySelector("[data-best-window]").textContent, "11:12 PM");
  assert.equal(doc.body.textContent.includes("M42 · 8 online"), false);
});
