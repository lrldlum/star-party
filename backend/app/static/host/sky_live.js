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

  function offsetHours(hour, forecast) {
    if (hour && hour.utc_offset_seconds != null && hour.utc_offset_seconds !== "") {
      var perHour = Number(hour.utc_offset_seconds);
      if (Number.isFinite(perHour)) return perHour / 3600;
    }
    var loc = (forecast && forecast.location) || {};
    if (loc.utc_offset_seconds != null && loc.utc_offset_seconds !== "") {
      var site = Number(loc.utc_offset_seconds);
      if (Number.isFinite(site)) return site / 3600;
    }
    return 0;
  }

  function offsetAt(iso, forecast) {
    var hours = (forecast && forecast.hours) || [];
    var key = String(iso || "").slice(0, 13);
    for (var i = 0; i < hours.length; i++) {
      if (String(hours[i].time || "").slice(0, 13) === key) return offsetHours(hours[i], forecast);
    }
    return offsetHours(null, forecast);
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
      if (hour.cloud_cover == null && hour.seeing == null && hour.transparency == null) return "\u2014";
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
    var byLocal = {};
    hours.forEach(function (hour) {
      var local = localHour(hour.time, offsetHours(hour, forecast));
      if (local != null && byLocal[local] == null) byLocal[local] = hour;
    });
    var order = [18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5];
    return order.map(function (hour) { return byLocal[hour] || null; });
  }

  function paint(doc, forecast) {
    var state = cellText(forecast, "69");
    var rows = doc.querySelectorAll ? doc.querySelectorAll(".gr") : [];
    var evenings = eveningHours(forecast);
    var offset = offsetHours(null, forecast);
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
    if (state.degraded) {
      var fallback = doc.querySelectorAll(".pc.tn, .c.tn");
      for (var i = 0; i < fallback.length; i++) fallback[i].textContent = "\u2014";
    }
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
    ["best-window", "best-banner", "next-nights", "sky-site", "sky-place", "sky-darkness", "sky-dusk", "sky-dawn", "sky-moon", "sky-moon-rise", "sky-days"].forEach(function (name) {
      if (doc.querySelector("[data-" + name + "]")) return;
      var main = doc.querySelector(".main") || doc.body;
      if (!main || !doc.createElement || !main.appendChild) return;
      var node = doc.createElement("div");
      node.setAttribute("data-" + name, "1");
      main.appendChild(node);
    });
  }

  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

  function formatDate(iso) {
    var match = String(iso || "").match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!match) return "\u2014";
    var day = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
    return WEEKDAYS[day.getUTCDay()] + " " + MONTHS[Number(match[2]) - 1] + " " + Number(match[3]);
  }

  function formatClock(iso, forecast) {
    if (!iso) return "\u2014";
    var match = String(iso).match(/T(\d{2}):(\d{2})/);
    if (!match) return "\u2014";
    var offset = offsetAt(iso, forecast);
    var minutes = Number(match[1]) * 60 + Number(match[2]) + Math.round(offset * 60);
    minutes = ((minutes % 1440) + 1440) % 1440;
    var hour = Math.floor(minutes / 60);
    var minute = minutes % 60;
    var label = hourLabel(hour);
    if (!minute) return label;
    return label.replace(" ", ":" + String(minute).padStart(2, "0") + " ");
  }

  function formatPlace(site) {
    if (!site || site.latitude == null || site.longitude == null) return "\u2014";
    var lat = Number(site.latitude);
    var lon = Number(site.longitude);
    var ns = lat >= 0 ? "N" : "S";
    var ew = lon >= 0 ? "E" : "W";
    return Math.abs(lat).toFixed(2) + "\u00b0 " + ns + " " + Math.abs(lon).toFixed(2) + "\u00b0 " + ew;
  }

  function formatDarkness(forecast) {
    var dark = (forecast && forecast.darkness) || {};
    var windows = dark.windows || [];
    if (windows.length && (windows[0].start || windows[0].end)) {
      var start = windows[0].start ? formatClock(windows[0].start, forecast) : "\u2014";
      var end = windows[0].end ? formatClock(windows[0].end, forecast) : "\u2014";
      return "dusk " + start + " \u2013 dawn " + end;
    }
    if (dark.sun_altitude_deg == null) return "\u2014";
    var altitude = Math.round(Number(dark.sun_altitude_deg));
    if (!Number.isFinite(altitude)) return "\u2014";
    if (altitude < 0) return Math.abs(altitude) + "\u00b0 below the horizon";
    return altitude + "\u00b0 above the horizon";
  }

  function setText(doc, sel, text) {
    var nodes = doc.querySelectorAll ? doc.querySelectorAll(sel) : [];
    if ((!nodes || !nodes.length) && doc.querySelector) {
      var one = doc.querySelector(sel);
      nodes = one ? [one] : [];
    }
    for (var i = 0; i < nodes.length; i++) {
      var cls = String(nodes[i].className || "");
      if (/(^|\s)(tabs5|rcol)(\s|$)/.test(cls)) continue;
      if (nodes[i] === doc.body || nodes[i] === doc.documentElement) continue;
      nodes[i].textContent = text;
    }
  }

  function paintLists(doc, summary, forecast, dash) {
    var cards = doc.querySelectorAll ? doc.querySelectorAll(".nc") : [];
    var bits = doc.querySelectorAll ? doc.querySelectorAll(".tabs5 span, .tabs5 em") : [];
    var i;
    for (i = 0; i < cards.length; i++) {
      var row = !dash && summary[i] ? summary[i] : null;
      if (!row) cards[i].textContent = "\u2014";
      else {
        var when = row.best_time ? formatClock(row.best_time, forecast) : "\u2014";
        cards[i].textContent = formatDate(row.date) + " " + (row.best_rating || "\u2014") + " " + when;
      }
    }
    for (i = 0; i < bits.length; i++) {
      var day = !dash && summary[i] ? summary[i] : null;
      bits[i].textContent = day && day.date ? formatDate(day.date) : "\u2014";
    }
  }

  function blankMock(doc) {
    ["[data-best-window]", "[data-best-banner]", "[data-next-nights]", "[data-sky-site]", "[data-sky-place]", "[data-sky-darkness]", "[data-sky-dusk]", "[data-sky-dawn]", "[data-sky-moon]", "[data-sky-moon-rise]", "[data-sky-days]", "[data-sky-header-dawn]", "[data-sky-party]", "[data-sky-party-detail]", ".kvi.bestk .v", ".phd .sub"].forEach(function (sel) {
      setText(doc, sel, "\u2014");
    });
    paintLists(doc, [], {}, true);
  }

  function fillSummary(doc, forecast) {
    var summary = (forecast && forecast.nights_summary) || [];
    var first = summary[0] || {};
    var best = first.best_time ? formatClock(first.best_time, forecast) : "\u2014";
    if (first.label === "\u2014" || first.best_rating === "\u2014") best = "\u2014";
    setText(doc, "[data-best-window]", best);
    setText(doc, ".kvi.bestk .v", best);
    setText(doc, "[data-best-banner]", best === "\u2014" ? "\u2014" : ("Best \u00b7 " + best));
    var site = (forecast && forecast.location) || {};
    var siteText = formatPlace(site);
    setText(doc, "[data-sky-site]", siteText);
    setText(doc, "[data-sky-place]", site.name ? site.name : siteText);
    setText(doc, ".phd .sub", siteText);
    var moon = (forecast && forecast.moon) || {};
    var moonText = moon.phase_name ? (moon.phase_name + (moon.illumination == null ? "" : " \u00b7 " + Math.round(moon.illumination * 100) + "%")) : "\u2014";
    setText(doc, "[data-sky-moon]", moonText);
    var rise = moon.rise ? ("Rises " + formatClock(moon.rise, forecast)) : "\u2014";
    setText(doc, "[data-sky-moon-rise]", rise);
    var darkText = formatDarkness(forecast);
    setText(doc, "[data-sky-darkness]", darkText);
    var windows = ((forecast && forecast.darkness) || {}).windows || [];
    var dusk = windows[0] && windows[0].start ? formatClock(windows[0].start, forecast) : "\u2014";
    var dawn = windows[0] && windows[0].end ? formatClock(windows[0].end, forecast) : "\u2014";
    setText(doc, "[data-sky-dusk]", dusk);
    setText(doc, "[data-sky-dawn]", dawn);
    setText(doc, "[data-sky-header-dawn]", dawn);
    var party = (forecast && forecast.party) || {};
    setText(doc, "[data-sky-party]", party.name || "\u2014");
    setText(doc, "[data-sky-party-detail]", party.detail || "\u2014");
    var nights = summary.map(function (row) {
      var when = row.best_time ? formatClock(row.best_time, forecast) : "\u2014";
      return formatDate(row.date) + " " + (row.best_rating || "\u2014") + " " + when;
    }).join(" \u00b7 ") || "\u2014";
    setText(doc, "[data-next-nights]", nights);
    setText(doc, "[data-sky-days]", nights);
    paintLists(doc, summary, forecast, false);
  }

  function href(partyId, red) {
    var q = "embed=1";
    if (partyId) q = "party=" + encodeURIComponent(partyId) + "&" + q;
    if (red) q += "&red=1";
    return "/static/host/sky.html?" + q;
  }

  var BACK_LINK_CSS = "a[data-back]{color:#d7e2ea;font-weight:650;text-decoration:none;display:inline-flex;margin:10px 16px;font-size:14px}"
    + "body.red a[data-back],html.red a[data-back],.red a[data-back]{color:#FF0000;background:#000}";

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
      if (!document.querySelector("style[data-back-style]") && document.createElement) {
        var style = document.createElement("style");
        style.setAttribute("data-back-style", "1");
        style.textContent = BACK_LINK_CSS;
        (document.head || document.body).appendChild(style);
      }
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
    backLinkCss: BACK_LINK_CSS, formatDate: formatDate, formatClock: formatClock, formatDarkness: formatDarkness,
  };
});
