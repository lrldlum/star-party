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
    hours: [{ time: "2026-01-01T23:00:00Z", utc_offset_seconds: -18000, cloud_cover: 12, transparency: 8, rating: "green" }],
    nights_summary: [{ date: "2026-01-01", best_time: "2026-01-01T23:00:00Z", best_rating: "green" }],
    location: { latitude: 45, longitude: -75, utc_offset_seconds: -18000 },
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
      utc_offset_seconds: -18000,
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
  assert.match(store["[data-next-nights]"].textContent, /Jan 1/);
  assert.equal(store["[data-next-nights]"].textContent.includes("2026-01-01T"), false);
  assert.match(store["[data-sky-site]"].textContent, /40\.00° N/);
  assert.match(store["[data-sky-moon]"].textContent, /crescent/);
  assert.match(store["[data-sky-darkness]"].textContent, /20° below the horizon/);
  assert.equal(store["[data-sky-darkness]"].textContent.includes("° sun"), false);
  assert.equal(sky.rowField("Humidity %"), "relative_humidity_2m");
  assert.equal(sky.rowField("Mid %"), "cloud_cover_mid");
});

function gridDoc(rows, extraSelector) {
  return {
    querySelectorAll(sel) {
      if (sel === ".gr") return rows;
      if (extraSelector && sel === extraSelector) return extraSelector.nodes || [];
      return [];
    },
    querySelector() { return null; },
    createElement() { return { setAttribute() {}, textContent: "" }; },
    body: { appendChild() {}, insertBefore() {} },
  };
}

test("civil offsets, not longitude/15, place 6 PM and the best window", () => {
  function cell(text) { return { textContent: text, querySelector() { return null; } }; }
  function row(label, cells) {
    return {
      className: "",
      querySelector() { return { textContent: label }; },
      querySelectorAll() { return cells; },
      setAttribute() {},
      getAttribute() { return ""; },
    };
  }
  function paintAt(hours, best, cloudCell) {
    const doc = gridDoc([row("Cloud total %", [cloudCell])]);
    const hooks = {};
    doc.createElement = function () {
      const node = { textContent: "", setAttribute(name) { hooks["[" + name + "]"] = node; } };
      return node;
    };
    doc.querySelector = function (sel) {
      if (sel === ".main") return { appendChild() {}, insertBefore() {} };
      return hooks[sel] || null;
    };
    sky.paint(doc, {
      degraded: false,
      hours: hours,
      nights_summary: [{ date: hours[0].time.slice(0, 10), best_time: best, best_rating: "green" }],
      location: { latitude: 40, longitude: hours[0].longitude, utc_offset_seconds: hours[0].utc_offset_seconds },
    });
    return { cloud: cloudCell.textContent, best: hooks["[data-best-window]"].textContent };
  }
  const december = cell("0");
  const dec = paintAt([
    { time: "2026-12-15T23:00:00Z", utc_offset_seconds: -18000, longitude: -79.9, cloud_cover: 11, rating: "green" },
    { time: "2026-12-16T00:00:00Z", utc_offset_seconds: -18000, longitude: -79.9, cloud_cover: 77, rating: "yellow" },
  ], "2026-12-16T04:00:00Z", december);
  assert.equal(dec.cloud, "11");
  assert.equal(dec.best, "11 PM");
  const july = cell("0");
  const summer = paintAt([
    { time: "2026-07-15T22:00:00Z", utc_offset_seconds: -14400, longitude: -69, cloud_cover: 11, rating: "green" },
    { time: "2026-07-15T23:00:00Z", utc_offset_seconds: -14400, longitude: -69, cloud_cover: 77, rating: "yellow" },
  ], "2026-07-16T03:00:00Z", july);
  assert.equal(summer.cloud, "11");
  assert.equal(summer.best, "11 PM");
});

test("the transparency cell keeps its own value when cloud cells share .c.tn", () => {
  function cell(text) { return { textContent: text, className: "c tn", querySelector() { return null; } }; }
  const cloud = [cell("0")];
  const transparency = [cell("0")];
  function row(label, cells) {
    return {
      className: "",
      querySelector() { return { textContent: label }; },
      querySelectorAll() { return cells; },
      setAttribute() {},
      getAttribute() { return ""; },
    };
  }
  const doc = {
    querySelectorAll(sel) {
      if (sel === ".gr") return [row("Cloud total %", cloud), row("Transparency 1–5", transparency)];
      if (sel === ".pc.tn, .c.tn") return [cloud[0], transparency[0]];
      return [];
    },
    querySelector() { return null; },
    createElement() { return { setAttribute() {}, textContent: "" }; },
    body: { appendChild() {}, insertBefore() {} },
  };
  sky.paint(doc, {
    degraded: false,
    hours: [
      { time: "2026-12-15T00:00:00Z", utc_offset_seconds: -18000, cloud_cover: 28, transparency: 2, rating: "yellow" },
      { time: "2026-12-15T23:00:00Z", utc_offset_seconds: -18000, cloud_cover: 11, transparency: 8, rating: "green" },
    ],
  });
  assert.equal(cloud[0].textContent, "11");
  assert.equal(transparency[0].textContent, "1");
});

test("mock site, dusk, dawn, moonrise and the best banner come from the forecast", () => {
  const hooks = {
    "[data-sky-place]": { textContent: "Dark Site, ME", className: "" },
    "[data-sky-site]": { textContent: "Orion party · 45.00° N 69.00° W", className: "" },
    "[data-sky-dusk]": { textContent: "5:43 PM", className: "" },
    "[data-sky-dawn]": { textContent: "5:16 AM", className: "" },
    "[data-sky-moon-rise]": { textContent: "Rises 6:04 AM", className: "" },
    "[data-best-banner]": { textContent: "Best · 10 PM – 3 AM", className: "" },
  };
  const doc = {
    querySelectorAll(sel) { return hooks[sel] ? [hooks[sel]] : []; },
    querySelector(sel) { return hooks[sel] || null; },
    createElement() { return { setAttribute() {}, textContent: "" }; },
    body: { appendChild() {}, insertBefore() {} },
  };
  sky.paint(doc, {
    degraded: false,
    location: { latitude: 40.44, longitude: -79.9, utc_offset_seconds: -18000 },
    hours: [{ time: "2026-12-15T23:00:00Z", utc_offset_seconds: -18000, cloud_cover: 10, rating: "green" }],
    nights_summary: [{ date: "2026-12-15", best_time: "2026-12-16T04:00:00Z", best_rating: "green" }],
    darkness: { windows: [{ start: "2026-12-15T22:43:00Z", end: "2026-12-16T10:16:00Z" }] },
    moon: { rise: "2026-12-16T11:04:00Z", phase_name: "crescent", illumination: 0.1 },
  });
  assert.equal(hooks["[data-sky-place]"].textContent.includes("Dark Site"), false);
  assert.equal(hooks["[data-sky-site]"].textContent.includes("Orion"), false);
  assert.match(hooks["[data-sky-site]"].textContent, /40\.44° N 79\.90° W/);
  assert.equal(hooks["[data-sky-dusk]"].textContent, "5:43 PM");
  assert.equal(hooks["[data-sky-dawn]"].textContent, "5:16 AM");
  assert.match(hooks["[data-sky-moon-rise]"].textContent, /Rises 6:04 AM/);
  assert.equal(hooks["[data-best-banner]"].textContent, "Best · 11 PM");
  assert.equal(hooks["[data-best-banner]"].textContent.includes("10 PM"), false);
});

test("a clock with minutes is not rounded down to the hour", () => {
  assert.equal(sky.formatClock("2026-12-16T04:12:00Z", {
    location: { utc_offset_seconds: -18000 },
    hours: [],
  }), "11:12 PM");
  assert.equal(sky.formatClock("2026-12-15T23:00:00Z", {
    location: { utc_offset_seconds: -18000 },
    hours: [],
  }), "6 PM");
});

test("go / no-go is an em dash when the hour has no weather", () => {
  assert.equal(sky.hourValue({ rating: "yellow" }, "rating"), "\u2014");
  assert.equal(sky.hourValue({ rating: "yellow", cloud_cover: 40 }, "rating"), "FAIR");
});

test("the back link is red on the red page", () => {
  assert.match(sky.backLinkCss, /body\.red a\[data-back\]/);
  assert.match(sky.backLinkCss, /#FF0000/);
});

test("the sky page does not request the missing @3x starfield name", () => {
  const fs = require("node:fs");
  const path = require("node:path");
  const html = fs.readFileSync(path.join(__dirname, "sky.html"), "utf8");
  assert.equal(html.includes("bg_app_starfield@3x.jpg"), false);
  assert.match(html, /bg_app_starfield_3x\.jpg/);
  assert.equal(fs.existsSync(path.join(__dirname, "assets", "bg_app_starfield_3x.jpg")), true);
});

test("the sky link carries the party, embed, and red mode", () => {
  assert.equal(sky.href(3, false), "/static/host/sky.html?party=3&embed=1");
  assert.equal(sky.href(3, true), "/static/host/sky.html?party=3&embed=1&red=1");
});

test("saving Bortle 7 does not rewrite the reference scale", () => {
  const scale = { textContent: "B1", className: "bch b1" };
  const tile = { textContent: "B4", className: "bch b4" };
  const sqm = { value: "" };
  const place = { textContent: "Home · Dark Site, ME" };
  const hint = { textContent: "old" };
  const measure = { textContent: "≈ 21.5 mag/arcsec² · limiting mag 6.1–6.5", className: "bmeas" };
  const sourceLine = { textContent: "Estimated from location · Bortle 4" };
  const scaleLine = { textContent: "SQM ≥ 21.99 · limiting mag 7.6–8.0", className: "t3" };
  const doc = {
    body: { setAttribute() {} },
    querySelector(sel) {
      if (sel === ".bmain .bch" || sel === "[data-bortle-tile]") return tile;
      if (sel === "[data-bortle-sqm]") return sqm;
      if (sel === "[data-bortle-location]" || sel === "[data-bortle-place]") return place;
      if (sel === "[data-bortle-hint]") return hint;
      if (sel === "[data-bortle-measure]" || sel === ".bmeas") return measure;
      if (sel === "[data-bortle-source]" || sel === ".bsrc") return sourceLine;
      if (sel === ".srow2 .t3") return scaleLine;
      return null;
    },
    querySelectorAll() { return []; },
  };
  bortle.render(doc, { bortle: 7, bortle_source: "manual", sqm: null, latitude: 45, longitude: -69 });
  assert.equal(tile.textContent, "B7");
  assert.equal(scale.textContent, "B1");
  assert.equal(sqm.value, "");
  assert.match(place.textContent, /45\.00° N 69\.00° W/);
  assert.equal(place.textContent.includes("Dark Site"), false);
  assert.match(measure.textContent, /18\.94–19\.50/);
  assert.match(measure.textContent, /4\.6–5\.0/);
  assert.match(sourceLine.textContent, /Manual · Bortle 7/);
  assert.equal(scaleLine.textContent, "SQM ≥ 21.99 · limiting mag 7.6–8.0");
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
