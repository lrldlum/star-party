/* Fill Sky Checker from the forecast API. A degraded forecast (weather down,
   ephemeris only) must not keep the mockup's yellow 69. */
(function (root, factory) {
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.StarPartySky = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  function ephemerisOnly(forecast) {
    var src = (forecast && forecast.source_status) || {};
    return src.ephemeris === "ok" && src.open_meteo !== "ok" && src["7timer"] !== "ok";
  }

  function degraded(forecast) {
    if (!forecast || forecast.degraded || ephemerisOnly(forecast)) return true;
    return false;
  }

  function cellText(forecast, mock) {
    if (degraded(forecast)) return { text: "\u2014", degraded: true, label: "Weather unavailable. Darkness only." };
    var hours = (forecast && forecast.hours) || [];
    var hour = hours[0];
    if (!hour) return { text: mock == null ? "" : String(mock), degraded: false };
    var cloud = hour.cloud_cover;
    if (cloud == null && hour.factors) cloud = hour.factors.cloud;
    if (cloud == null) return { text: "\u2014", degraded: false };
    return { text: String(Math.round(Number(cloud))), degraded: false };
  }

  function authHeaders() {
    var headers = { Accept: "application/json" };
    var token = "";
    try { token = localStorage.getItem("st_token") || ""; } catch (e) { token = ""; }
    if (!token && typeof document !== "undefined") {
      var match = String(document.cookie || "").match(/(?:^|; )st_boot=([^;]*)/);
      if (match) token = decodeURIComponent(match[1]);
    }
    if (token) headers.Authorization = "Bearer " + token;
    return headers;
  }

  function forecastUrl(party, me) {
    if (party) return "/api/parties/" + encodeURIComponent(party) + "/sky/forecast?nights=1";
    if (!me || me.latitude == null || me.longitude == null) return "";
    return "/api/sky/forecast?nights=1&lat=" + encodeURIComponent(me.latitude) + "&lon=" + encodeURIComponent(me.longitude);
  }

  var ROW_FIELD = [
    ["go / no-go", "rating"],
    ["cloud total", "cloud_cover"],
    ["low", "cloud_cover_low"],
    ["mid", "cloud_cover_mid"],
    ["high", "cloud_cover_high"],
    ["seeing", "seeing"],
    ["transparency", "transparency"],
    ["humidity", "relative_humidity_2m"],
    ["dew", "dew_point_2m"],
    ["wind", "wind_speed_10m"],
    ["temperature", "temperature_2m"],
    ["moon", "moon_altitude_deg"],
    ["altitude", "target_altitude_deg"],
  ];
  var TO_FIVE = [5, 5, 4, 3, 2, 2, 1, 1];

  function rowField(label) {
    var text = String(label || "").toLowerCase();
    for (var i = 0; i < ROW_FIELD.length; i++) {
      if (text.indexOf(ROW_FIELD[i][0]) >= 0) return ROW_FIELD[i][1];
    }
    return "";
  }

  function hourValue(hour, field) {
    if (!hour) return "\u2014";
    if (field === "rating") {
      if (hour.rating === "green") return "GO";
      if (hour.rating === "yellow") return "FAIR";
      if (hour.rating === "red") return "NO";
      return "\u2014";
    }
    var value = hour[field];
    if (value == null) return "\u2014";
    if (field === "seeing" || field === "transparency") {
      var index = Math.round(Number(value)) - 1;
      return index >= 0 && index < TO_FIVE.length ? String(TO_FIVE[index]) : "\u2014";
    }
    var number = Number(value);
    return Number.isFinite(number) ? String(Math.round(number)) : "\u2014";
  }

  function eveningHours(forecast) {
    var hours = (forecast && forecast.hours) || [];
    var byHour = {};
    hours.forEach(function (hour) {
      var stamp = String(hour.time || "");
      var match = stamp.match(/T(\d{2})/);
      if (match) byHour[Number(match[1])] = hour;
    });
    var order = [18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5];
    var picked = order.map(function (hour) { return byHour[hour] || null; });
    if (picked.some(Boolean)) return picked;
    return hours.slice(0, 12);
  }

  function paint(doc, forecast) {
    var state = cellText(forecast, "69");
    var rows = doc.querySelectorAll ? doc.querySelectorAll(".gr") : [];
    var evenings = eveningHours(forecast);
    for (var r = 0; r < rows.length; r++) {
      var label = rows[r].querySelector ? (rows[r].querySelector(".rl") || {}).textContent : "";
      var field = rowField(label);
      if (!field) continue;
      var cells = rows[r].querySelectorAll(".c");
      for (var c = 0; c < cells.length; c++) {
        cells[c].textContent = state.degraded ? "\u2014" : hourValue(evenings[c], field);
      }
    }
    if (!rows.length) {
      var nodes = doc.querySelectorAll(".pc.tn, .c.tn");
      for (var i = 0; i < nodes.length; i++) nodes[i].textContent = state.text;
    }
    var old = doc.querySelector("[data-testid='sky-degraded']");
    if (old && old.parentNode) old.parentNode.removeChild(old);
    if (state.degraded) {
      var note = doc.createElement("div");
      note.setAttribute("data-testid", "sky-degraded");
      note.textContent = state.label;
      var main = doc.querySelector(".main") || doc.body;
      if (main && main.insertBefore) main.insertBefore(note, main.firstChild);
      blankMock(doc, forecast);
    } else {
      fillSummary(doc, forecast);
    }
    return state;
  }

  function blankMock(doc, forecast) {
    [".kvi.bestk .v", ".phd .sub", "[data-next-nights]"].forEach(function (sel) {
      var node = doc.querySelector(sel);
      if (node) node.textContent = "\u2014";
    });
    var site = forecast && forecast.location;
    var line = doc.querySelector(".kvi .s");
    if (line && site && site.latitude != null) {
      line.textContent = site.latitude + "\u00b0, " + site.longitude + "\u00b0";
    }
  }

  function fillSummary(doc, forecast) {
    var summary = (forecast && forecast.nights_summary) || [];
    var best = doc.querySelector(".kvi.bestk .v");
    if (best) best.textContent = summary[0] && summary[0].label && summary[0].label !== "\u2014"
      ? (summary[0].best_time || "\u2014")
      : (summary[0] && summary[0].best_time ? summary[0].best_time : "\u2014");
    var site = forecast && forecast.location;
    var sub = doc.querySelector(".phd .sub");
    if (sub && site && site.latitude != null) {
      sub.textContent = site.latitude + "\u00b0, " + site.longitude + "\u00b0";
    }
    var nights = doc.querySelector("[data-next-nights]");
    if (nights) {
      nights.textContent = summary.map(function (row) {
        return (row.date || "") + " " + (row.best_rating || "\u2014");
      }).join(" · ") || "\u2014";
    }
  }

  function href(partyId, red) {
    var q = "embed=1";
    if (partyId) q = "party=" + encodeURIComponent(partyId) + "&" + q;
    if (red) q += "&red=1";
    return "/static/host/sky.html?" + q;
  }

  function boot() {
    if (typeof document === "undefined") return;
    var params = new URLSearchParams(location.search);
    if (params.get("embed") === "1") {
      var style = document.createElement("style");
      style.textContent = ".side,.tbar{display:none!important}.main{left:0!important;top:0!important}";
      document.head.appendChild(style);
    }
    var party = params.get("party");
    var headers = authHeaders();
    function load(me) {
      var url = forecastUrl(party, me);
      if (!url) {
        paint(document, { degraded: true });
        return;
      }
      fetch(url, { credentials: "include", headers: headers }).then(function (res) {
        if (!res.ok) throw new Error(String(res.status));
        return res.json();
      }).then(function (body) { paint(document, body); }).catch(function () {
        paint(document, { degraded: true, source_status: { ephemeris: "ok", open_meteo: "down", "7timer": "down" } });
      });
    }
    if (party) load(null);
    else {
      fetch("/api/me", { credentials: "include", headers: headers }).then(function (res) {
        if (!res.ok) throw new Error(String(res.status));
        return res.json();
      }).then(function (body) { load(body && (body.user || body)); }).catch(function () {
        paint(document, { degraded: true });
      });
    }
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
    else boot();
  }

  return {
    cellText: cellText, paint: paint, href: href, degraded: degraded, ephemerisOnly: ephemerisOnly,
    forecastUrl: forecastUrl, authHeaders: authHeaders, rowField: rowField, hourValue: hourValue,
  };
});
