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

  function paint(doc, forecast) {
    var state = cellText(forecast, "69");
    var nodes = doc.querySelectorAll(".pc.tn, .c.tn");
    for (var i = 0; i < nodes.length; i++) nodes[i].textContent = state.text;
    var old = doc.querySelector("[data-testid='sky-degraded']");
    if (old && old.parentNode) old.parentNode.removeChild(old);
    if (state.degraded) {
      var note = doc.createElement("div");
      note.setAttribute("data-testid", "sky-degraded");
      note.textContent = state.label;
      var main = doc.querySelector(".main") || doc.body;
      if (main) main.insertBefore(note, main.firstChild);
    }
    return state;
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
    forecastUrl: forecastUrl, authHeaders: authHeaders,
  };
});
