/* Bortle profile talks to GET/PATCH /api/me. Precedence is SQM, then manual, then estimate. */
(function (root, factory) {
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.StarPartyBortle = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  function sourceOf(user) {
    if (!user) return null;
    if (user.sqm != null) return "sqm";
    if (user.bortle_source === "manual" || user.bortle_manual != null) return "manual";
    if (user.bortle != null) return "estimated";
    return user.bortle_source || null;
  }

  function label(user) {
    var source = sourceOf(user);
    if (source === "sqm") return "SQM measured";
    if (source === "manual") return "Manual";
    if (source === "estimated") return "Estimate";
    return "Not set";
  }

  function patchBody(kind, value) {
    if (kind === "sqm") return { sqm: value };
    if (kind === "clear-sqm") return { sqm: null };
    if (kind === "manual") return { bortle: value, bortle_source: "manual" };
    if (kind === "estimate") return { bortle_source: "estimated" };
    return {};
  }

  function authHeaders() {
    var headers = { Accept: "application/json", "Content-Type": "application/json" };
    var token = "";
    try { token = localStorage.getItem("st_token") || ""; } catch (e) { token = ""; }
    if (!token && typeof document !== "undefined") {
      var match = String(document.cookie || "").match(/(?:^|; )st_boot=([^;]*)/);
      if (match) token = decodeURIComponent(match[1]);
    }
    if (token) headers.Authorization = "Bearer " + token;
    return headers;
  }

  var CLASS = {
    1: { name: "Excellent dark site", nelm: "7.6\u20138.0", sqm: "\u2265 21.99" },
    2: { name: "Typical dark site", nelm: "7.1\u20137.5", sqm: "21.89\u201321.99" },
    3: { name: "Rural sky", nelm: "6.6\u20137.0", sqm: "21.69\u201321.89" },
    4: { name: "Rural / suburban transition", nelm: "6.1\u20136.5", sqm: "21.25\u201321.69" },
    5: { name: "Suburban sky", nelm: "5.6\u20136.0", sqm: "20.49\u201321.25" },
    6: { name: "Bright suburban sky", nelm: "5.1\u20135.5", sqm: "19.50\u201320.49" },
    7: { name: "Suburban / urban transition", nelm: "4.6\u20135.0", sqm: "18.94\u201319.50" },
    8: { name: "City sky", nelm: "4.1\u20134.5", sqm: "18.38\u201318.94" },
    9: { name: "Inner-city sky", nelm: "\u2264 4.0", sqm: "< 18.38" },
  };

  function placeText(user) {
    if (!user || user.latitude == null || user.longitude == null) return "\u2014";
    var lat = Number(user.latitude);
    var lon = Number(user.longitude);
    var ns = lat >= 0 ? "N" : "S";
    var ew = lon >= 0 ? "E" : "W";
    return Math.abs(lat).toFixed(2) + "\u00b0 " + ns + " " + Math.abs(lon).toFixed(2) + "\u00b0 " + ew;
  }

  function measureText(user) {
    var row = CLASS[Number(user.bortle)] || null;
    if (!row) return "\u2014";
    if (user.sqm != null && user.sqm !== "") return user.sqm + " mag/arcsec\u00b2 \u00b7 limiting mag " + row.nelm;
    return "SQM " + row.sqm + " \u00b7 limiting mag " + row.nelm;
  }

  function sourceLine(user) {
    var source = sourceOf(user);
    var how = source === "sqm" ? "SQM measured"
      : source === "manual" ? "Manual"
      : source === "estimated" ? "Estimated from location"
      : "Not set";
    return user.bortle == null ? how : (how + " \u00b7 Bortle " + user.bortle);
  }

  function render(doc, user) {
    if (!doc || !user) return user;
    var klass = user.bortle == null ? "" : String(user.bortle);
    var source = sourceOf(user);
    var name = (CLASS[Number(klass)] || {}).name || "";
    if (doc.body) {
      doc.body.setAttribute("data-sp-bortle-source", source || "");
      doc.body.setAttribute("data-sp-bortle", klass);
    }
    function put(node, text) {
      if (!node || node === doc.body || node === doc.documentElement) return;
      node.textContent = text;
    }
    var tile = doc.querySelector(".bmain .bch") || doc.querySelector("[data-bortle-tile]");
    if (tile) {
      put(tile, klass ? "B" + klass : "\u2014");
      tile.className = String(tile.className || "").replace(/\bb\d\b/g, "").trim() + (klass ? " b" + klass : "");
    }
    var chip = doc.querySelector(".pf .bch");
    if (chip && chip !== tile) {
      put(chip, klass ? "B" + klass : "\u2014");
    }
    var title = doc.querySelector(".bmain .bt");
    if (title) put(title, klass ? "Bortle " + klass : "Bortle");
    var sub = doc.querySelector(".bmain .bs");
    if (sub) put(sub, name);
    var src = doc.querySelector(".bmain .src") || doc.querySelector(".bh .src");
    if (src) put(src, label(user));
    var sqm = doc.querySelector("[data-bortle-sqm]") || doc.querySelector("[data-sqm]");
    if (sqm) sqm.value = user.sqm == null ? "" : String(user.sqm);
    var where = placeText(user);
    var place = doc.querySelector("[data-bortle-location]");
    if (place) put(place, where);
    var named = doc.querySelector("[data-bortle-place]");
    if (named) put(named, where);
    var coords = doc.querySelector("[data-bortle-coords]");
    if (coords) put(coords, where);
    var measure = doc.querySelector(".bmeas");
    if (measure) put(measure, measureText(user));
    var line = doc.querySelector(".bsrc");
    if (line) put(line, sourceLine(user) + (where === "\u2014" ? "" : " \u00b7 " + where));
    var party = doc.querySelector("[data-sky-party]");
    if (party) put(party, "\u2014");
    var detail = doc.querySelector("[data-sky-party-detail]");
    if (detail) put(detail, "\u2014");
    var hint = doc.querySelector("[data-bortle-hint]") || doc.querySelector(".bmain .bn");
    if (hint) {
      put(hint, source === "sqm" ? "An SQM reading overrides a manual pick."
        : source === "manual" ? "Manual pick. An SQM reading would override it."
        : "Estimate from the site. Turn on manual to set your own.");
    }
    var pick = doc.querySelector(".bmain .pick") || doc.querySelector(".pick");
    if (pick) {
      pick.classList.toggle("dis", source !== "manual");
      pick.querySelectorAll(".pk").forEach(function (node) {
        node.classList.toggle("sel", String(node.textContent || "").trim() === klass);
      });
    }
    var toggle = doc.querySelector(".tg2");
    if (toggle) toggle.classList.toggle("on", source === "manual");
    var rows = doc.querySelectorAll("[data-b]");
    for (var i = 0; i < rows.length; i++) {
      rows[i].classList.toggle("on", String(rows[i].getAttribute("data-b")) === klass);
    }
    return user;
  }

  function goBack() {
    if (typeof location !== "undefined") location.assign("/host/dashboard");
  }

  function boot() {
    if (typeof document === "undefined" || typeof fetch === "undefined") return;
    if (typeof location !== "undefined" && new URLSearchParams(location.search).get("embed") === "1") {
      var back = document.createElement("a");
      back.setAttribute("data-back", "dashboard");
      back.href = "/host/dashboard";
      back.textContent = "\u2039 Dashboard";
      back.addEventListener("click", function (event) {
        event.preventDefault();
        goBack();
      });
      var host = document.querySelector(".main") || document.body;
      if (host && host.insertBefore) host.insertBefore(back, host.firstChild);
      if (!document.querySelector("style[data-back-style]") && document.createElement) {
        var style = document.createElement("style");
        style.setAttribute("data-back-style", "1");
        style.textContent = "a[data-back]{color:#d7e2ea;font-weight:650;text-decoration:none;display:inline-flex;margin:10px 16px;font-size:14px}"
          + "body.red a[data-back],html.red a[data-back],.red a[data-back]{color:#FF0000;background:#000}";
        (document.head || document.body).appendChild(style);
      }
    }
    var headers = authHeaders();
    function send(body) {
      return fetch("/api/me", {
        method: "PATCH",
        credentials: "include",
        headers: headers,
        body: JSON.stringify(body),
      }).then(function (res) {
        if (!res.ok) throw new Error(String(res.status));
        return res.json();
      }).then(function (payload) {
        render(document, payload && (payload.user || payload));
        return payload;
      });
    }
    fetch("/api/me", { credentials: "include", headers: headers }).then(function (res) {
      if (!res.ok) return null;
      return res.json();
    }).then(function (body) {
      render(document, body && (body.user || body));
    }).catch(function () {});
    document.querySelectorAll(".pk").forEach(function (node) {
      node.addEventListener("click", function () {
        var n = Number(node.textContent);
        if (n >= 1 && n <= 9) send(patchBody("manual", n)).catch(function () {});
      });
    });
    document.querySelectorAll("[data-sqm]").forEach(function (input) {
      input.addEventListener("change", function () {
        var text = String(input.value || "").trim();
        send(text ? patchBody("sqm", Number(text)) : patchBody("clear-sqm")).catch(function () {});
      });
    });
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
    else boot();
  }

  return { sourceOf: sourceOf, label: label, patchBody: patchBody, render: render, authHeaders: authHeaders, goBack: goBack };
});
