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

  var TO_FIVE = [5, 5, 4, 3, 2, 2, 1, 1];

  var FIELD_UNIT = {
    rating: "",
    cloud_cover: "%",
    cloud_cover_low: "%",
    cloud_cover_mid: "%",
    cloud_cover_high: "%",
    seeing: "1-5",
    transparency: "1-5",
    relative_humidity_2m: "%",
    dew_point_2m: "°F",
    wind_speed_ms: "mph",
    temperature_2m: "°F",
    moon_altitude_deg: "°",
    target_altitude_deg: "°",
  };
  var LABEL_FIELD = {
    "go / no-go": "rating",
    "cloud total": "cloud_cover",
    "low": "cloud_cover_low",
    "mid": "cloud_cover_mid",
    "high": "cloud_cover_high",
    "seeing": "seeing",
    "transparency": "transparency",
    "humidity": "relative_humidity_2m",
    "dew point": "dew_point_2m",
    "wind / gust": "wind_speed_ms",
    "temperature": "temperature_2m",
    "moon altitude": "moon_altitude_deg",
  };

  function normalizeLabel(label) {
    return String(label || "").toLowerCase().replace(/\s+/g, " ")
      .replace(/(1–5|1-5|%|°f|°|mph)/g, "").trim();
  }

  function rowField(label) {
    var key = normalizeLabel(label);
    if (LABEL_FIELD[key]) return LABEL_FIELD[key];
    if (key.indexOf("altitude") >= 0) return "target_altitude_deg";
    return "";
  }

  function offsetHours(forecast) {
    var loc = (forecast && forecast.location) || {};
    var lon = loc.longitude;
    if (lon == null) lon = loc.rounded_longitude;
    var n = Number(lon);
    return Number.isFinite(n) ? n / 15 : 0;
  }

  function localHour(iso, offset) {
    var match = String(iso || "").match(/T(\d{2}):(\d{2})/);
    if (!match) return null;
    var utc = Number(match[1]) + Number(match[2]) / 60;
    var local = utc + offset;
    local = ((local % 24) + 24) % 24;
    return Math.floor(local + 1e-6) % 24;
  }

  function hourLabel(hour) {
    var hr = ((hour % 24) + 24) % 24;
    return (hr % 12 || 12) + (hr < 12 ? " AM" : " PM");
  }

  function cToF(c) { return Math.round(Number(c) * 1.8 + 32); }
  function msToMph(ms) { return Math.round(Number(ms) * 2.2369362920544); }

  function hourValue(hour, field) {
    if (!hour) return "\u2014";
    if (field === "rating") {
      if (hour.rating === "green") return "GO";
      if (hour.rating === "yellow") return "FAIR";
      if (hour.rating === "red") return "NO";
      return "\u2014";
    }
    if (field === "wind_speed_ms") {
      var ms = hour.wind_speed_ms;
      if (ms == null) ms = hour.wind_speed_10m;
      return ms == null ? "\u2014" : String(msToMph(ms));
    }
    if (field === "temperature_2m" || field === "dew_point_2m") {
      var c = hour[field];
      return c == null ? "\u2014" : String(cToF(c));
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
    var offset = offsetHours(forecast);
    var byLocal = {};
    hours.forEach(function (hour) {
      var local = localHour(hour.time, offset);
      if (local != null && byLocal[local] == null) byLocal[local] = hour;
    });
    var order = [18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5];
    return order.map(function (hour) { return byLocal[hour] || null; });
  }

  function paint(doc, forecast) {
    var state = cellText(forecast, "69");
    var rows = doc.querySelectorAll ? doc.querySelectorAll(".gr") : [];
    var evenings = eveningHours(forecast);
    var offset = offsetHours(forecast);
    for (var r = 0; r < rows.length; r++) {
      var row = rows[r];
      var labelNode = row.querySelector ? row.querySelector(".rl") : null;
      var label = labelNode ? labelNode.textContent : "";
      var cls = row.className || "";
      if (cls.indexOf("hd") >= 0) {
        var heads = row.querySelectorAll(".c");
        for (var h = 0; h < heads.length && h < 12; h++) {
          var title = hourLabel([18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5][h]);
          var bold = heads[h].querySelector && heads[h].querySelector("b");
          if (bold) bold.textContent = title;
          else heads[h].textContent = title;
        }
        continue;
      }
      var field = row.getAttribute && row.getAttribute("data-field");
      if (!field) field = rowField(label);
      if (!field) continue;
      if (row.setAttribute) {
        row.setAttribute("data-field", field);
        row.setAttribute("data-unit", FIELD_UNIT[field] || "");
      }
      var cells = row.querySelectorAll(".c");
      for (var c = 0; c < cells.length; c++) {
        cells[c].textContent = state.degraded ? "\u2014" : hourValue(evenings[c], field);
      }
    }
    ensureHooks(doc);
    if (state.degraded) blankMock(doc, forecast);
    else fillSummary(doc, forecast, offset);
    var fallback = doc.querySelectorAll(".pc.tn, .c.tn");
    for (var i = 0; i < fallback.length; i++) fallback[i].textContent = state.degraded ? "\u2014" : state.text;
    var old = doc.querySelector("[data-testid='sky-degraded']");
    if (old && old.parentNode) old.parentNode.removeChild(old);
    if (state.degraded) {
      var note = doc.createElement("div");
      note.setAttribute("data-testid", "sky-degraded");
      note.textContent = state.label;
      var main = doc.querySelector(".main") || doc.body;
      if (main && main.insertBefore) main.insertBefore(note, main.firstChild);
    }
    return state;
  }

  function ensureHooks(doc) {
    ["best-window", "next-nights", "sky-site", "sky-darkness", "sky-moon", "sky-days"].forEach(function (name) {
      if (doc.querySelector("[data-" + name + "]")) return;
      var main = doc.querySelector(".main") || doc.body;
      if (!main || !doc.createElement || !main.appendChild) return;
      var node = doc.createElement("div");
      node.setAttribute("data-" + name, "1");
      main.appendChild(node);
    });
  }

  function setText(doc, sel, text) {
    var node = doc.querySelector(sel);
    if (!node) return;
    var cls = String(node.className || "");
    if (/(^|\s)(tabs5|rcol)(\s|$)/.test(cls)) return;
    node.textContent = text;
  }

  function paintLists(doc, summary, offset, dash) {
    var cards = doc.querySelectorAll ? doc.querySelectorAll(".nc") : [];
    var bits = doc.querySelectorAll ? doc.querySelectorAll(".tabs5 span, .tabs5 em") : [];
    var i;
    for (i = 0; i < cards.length; i++) {
      var row = !dash && summary[i] ? summary[i] : null;
      if (!row) cards[i].textContent = "\u2014";
      else {
        var when = row.best_time ? hourLabel(localHour(row.best_time, offset)) : "\u2014";
        cards[i].textContent = (row.date || "") + " " + (row.best_rating || "\u2014") + " " + when;
      }
    }
    for (i = 0; i < bits.length; i++) {
      var day = !dash && summary[i] ? summary[i] : null;
      bits[i].textContent = day && day.date ? day.date : "\u2014";
    }
  }

  function blankMock(doc) {
    ["[data-best-window]", "[data-next-nights]", "[data-sky-site]", "[data-sky-darkness]", "[data-sky-moon]", "[data-sky-days]", ".kvi.bestk .v", ".phd .sub", "[data-sky-darkness]", "[data-sky-moon]"].forEach(function (sel) {
      setText(doc, sel, "\u2014");
    });
    paintLists(doc, [], 0, true);
  }

  function fillSummary(doc, forecast, offset) {
    var summary = (forecast && forecast.nights_summary) || [];
    var first = summary[0] || {};
    var best = first.best_time ? hourLabel(localHour(first.best_time, offset)) : "\u2014";
    if (first.label === "\u2014" || first.best_rating === "\u2014") best = "\u2014";
    setText(doc, "[data-best-window]", best);
    setText(doc, ".kvi.bestk .v", best);
    var site = (forecast && forecast.location) || {};
    var siteText = site.latitude == null ? "\u2014" : (site.latitude + "°, " + site.longitude + "°");
    setText(doc, "[data-sky-site]", siteText);
    setText(doc, ".phd .sub", siteText);
    var moon = (forecast && forecast.moon) || {};
    var moonText = moon.phase_name ? (moon.phase_name + (moon.illumination == null ? "" : " · " + Math.round(moon.illumination * 100) + "%")) : "\u2014";
    setText(doc, "[data-sky-moon]", moonText);
    var dark = (forecast && forecast.darkness) || {};
    var darkText = dark.sun_altitude_deg == null ? "\u2014" : (Math.round(dark.sun_altitude_deg) + "° sun");
    setText(doc, "[data-sky-darkness]", darkText);
    var nights = summary.map(function (row) {
      var when = row.best_time ? hourLabel(localHour(row.best_time, offset)) : "\u2014";
      return (row.date || "") + " " + (row.best_rating || "\u2014") + " " + when;
    }).join(" · ") || "\u2014";
    setText(doc, "[data-next-nights]", nights);
    setText(doc, "[data-sky-days]", nights);
    paintLists(doc, summary, offset, false);
  }

  function href(partyId, red) {
    var q = "embed=1";
    if (partyId) q = "party=" + encodeURIComponent(partyId) + "&" + q;
    if (red) q += "&red=1";
    return "/static/host/sky.html?" + q;
  }

  function goBack() {
    if (typeof location !== "undefined") location.assign("/host/dashboard");
  }

  function boot() {
    if (typeof document === "undefined") return;
    var params = new URLSearchParams(location.search);
    if (params.get("embed") === "1") {
      var back = document.createElement("a");
      back.setAttribute("data-back", "dashboard");
      back.href = "/host/dashboard";
      back.textContent = "\u2039 Dashboard";
      back.addEventListener("click", function (event) {
        event.preventDefault();
        goBack();
      });
      (document.querySelector(".main") || document.body).insertBefore(back, (document.querySelector(".main") || document.body).firstChild);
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
    forecastUrl: forecastUrl, authHeaders: authHeaders,
    rowField: rowField, hourValue: hourValue, localHour: localHour, hourLabel: hourLabel, goBack: goBack,
  };
});
