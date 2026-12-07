"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const sky = require("./sky_live");
const bortle = require("./bortle_live");

test("a degraded forecast replaces the mock yellow 69 on both cell classes", () => {
  let selector = "";
  const doc = {
    nodes: [{ textContent: "69" }],
    querySelectorAll(sel) {
      selector = sel;
      if (sel === ".gr") return [];
      return this.nodes;
    },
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
});

test("cloud and transparency cells use their own fields", () => {
  function cell(text) { return { textContent: text }; }
  function row(label, cells) {
    return {
      querySelector() { return { textContent: label }; },
      querySelectorAll() { return cells; },
    };
  }
  const cloud = [cell("69")];
  const transparency = [cell("1")];
  const doc = {
    querySelectorAll(sel) {
      return sel === ".gr"
        ? [row("Cloud total %", cloud), row("Transparency 1–5", transparency)]
        : [];
    },
    querySelector() { return null; },
    createElement() { return { setAttribute() {}, textContent: "" }; },
    body: { insertBefore() {} },
  };
  sky.paint(doc, {
    degraded: false,
    hours: [{ time: "2026-01-01T23:00:00Z", cloud_cover: 12, transparency: 8, rating: "green" }],
    nights_summary: [{ date: "2026-01-01", best_time: "2026-01-01T23:00:00Z", best_rating: "green" }],
    location: { latitude: 45, longitude: -75 },
  });
  assert.equal(cloud[0].textContent, "12");
  assert.equal(transparency[0].textContent, "1");
  sky.paint(doc, { degraded: true, hours: [{ time: "2026-01-01T18:00:00Z", cloud_cover: 87, transparency: 2 }] });
  assert.equal(cloud[0].textContent, "\u2014");
  assert.equal(transparency[0].textContent, "\u2014");
  assert.equal(sky.cellText({ degraded: false, hours: [{ cloud_cover: 12 }] }, "69").text, "12");
});

test("a full forecast paints each row in local time and its own unit", () => {
  function cell(text) { return { textContent: text, querySelector() { return null; } }; }
  function row(label, cells, className) {
    const attrs = {};
    return {
      className: className || "",
      querySelector(sel) { return sel === ".rl" ? { textContent: label } : null; },
      querySelectorAll() { return cells; },
      setAttribute(name, value) { attrs[name] = value; },
      getAttribute(name) { return attrs[name]; },
    };
  }
  const header = [cell("6 PM")];
  const cloud = [cell("0")];
  const mid = [cell("0")];
  const humidity = [cell("0")];
  const wind = [cell("0")];
  const temp = [cell("0")];
  const dew = [cell("0")];
  const hooks = {};
  const doc = {
    querySelectorAll(sel) {
      if (sel !== ".gr") return [];
      return [
        row("", header, "hd"),
        row("Cloud total %", cloud),
        row("Mid %", mid),
        row("Humidity %", humidity),
        row("Wind / gust mph", wind),
        row("Temperature °F", temp),
        row("Dew point °F", dew),
      ];
    },
    querySelector(sel) { return hooks[sel] || null; },
    createElement() {
      const node = { textContent: "", setAttribute() {}, appendChild() {} };
      return node;
    },
    body: { insertBefore() {}, appendChild(node) { hooks["[data-" + "x" + "]"] = node; } },
  };
  const store = {};
  doc.createElement = function () {
    const node = {
      textContent: "",
      setAttribute(name) { node._attr = name; store["[" + name + "]"] = node; },
    };
    return node;
  };
  doc.querySelector = function (sel) { return store[sel] || null; };
  doc.body.appendChild = function () {};
  const main = { appendChild() {}, insertBefore() {} };
  doc.querySelector = function (sel) {
    if (sel === ".main") return main;
    return store[sel] || null;
  };
  sky.paint(doc, {
    degraded: false,
    location: { latitude: 40, longitude: -75 },
    hours: [{
      time: "2026-01-01T23:00:00Z",
      cloud_cover: 11,
      cloud_cover_mid: 40,
      relative_humidity_2m: 55,
      wind_speed_ms: 10,
      temperature_2m: 0,
      dew_point_2m: 10,
      rating: "green",
    }],
    nights_summary: [{ date: "2026-01-01", best_time: "2026-01-01T23:00:00Z", best_rating: "green" }],
    moon: { phase_name: "crescent", illumination: 0.2 },
    darkness: { sun_altitude_deg: -20 },
  });
  assert.equal(header[0].textContent, "6 PM");
  assert.equal(cloud[0].textContent, "11");
  assert.equal(mid[0].textContent, "40");
  assert.equal(humidity[0].textContent, "55");
  assert.equal(wind[0].textContent, "22");
  assert.equal(temp[0].textContent, "32");
  assert.equal(dew[0].textContent, "50");
  assert.equal(store["[data-best-window]"].textContent, "6 PM");
  assert.match(store["[data-next-nights]"].textContent, /2026-01-01/);
  assert.match(store["[data-sky-site]"].textContent, /40/);
  assert.match(store["[data-sky-moon]"].textContent, /crescent/);
  assert.match(store["[data-sky-darkness]"].textContent, /-20/);
  assert.equal(sky.rowField("Humidity %"), "relative_humidity_2m");
  assert.equal(sky.rowField("Mid %"), "cloud_cover_mid");
});

test("the sky link carries the party, embed, and red mode", () => {
  assert.equal(sky.href(3, false), "/static/host/sky.html?party=3&embed=1");
  assert.equal(sky.href(3, true), "/static/host/sky.html?party=3&embed=1&red=1");
});

test("saving Bortle 7 does not rewrite the reference scale", () => {
  const scale = { textContent: "B1", className: "bch b1" };
  const tile = { textContent: "B4", className: "bch b4" };
  const sqm = { value: "" };
  const place = { textContent: "old" };
  const hint = { textContent: "old" };
  const doc = {
    body: { setAttribute() {} },
    querySelector(sel) {
      if (sel === ".bmain .bch" || sel === "[data-bortle-tile]") return tile;
      if (sel === "[data-bortle-sqm]") return sqm;
      if (sel === "[data-bortle-location]") return place;
      if (sel === "[data-bortle-hint]") return hint;
      return null;
    },
    querySelectorAll() { return []; },
  };
  bortle.render(doc, { bortle: 7, bortle_source: "manual", sqm: null, latitude: 45, longitude: -69 });
  assert.equal(tile.textContent, "B7");
  assert.equal(scale.textContent, "B1");
  assert.equal(sqm.value, "");
  assert.match(place.textContent, /45/);
  assert.match(hint.textContent, /Manual/);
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
