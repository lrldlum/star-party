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

  var NAMES = {
    1: "Excellent dark site", 2: "Typical dark site", 3: "Rural sky",
    4: "Rural / suburban transition", 5: "Suburban sky", 6: "Bright suburban sky",
    7: "Suburban / urban transition", 8: "City sky", 9: "Inner-city sky",
  };

  function render(doc, user) {
    if (!doc || !user) return user;
    var klass = user.bortle == null ? "" : String(user.bortle);
    var source = sourceOf(user);
    var name = NAMES[Number(klass)] || "";
    if (doc.body) {
      doc.body.setAttribute("data-bortle-source", source || "");
      doc.body.setAttribute("data-bortle", klass);
    }
    doc.querySelectorAll(".bch").forEach(function (node) {
      node.textContent = klass ? "B" + klass : "\u2014";
      node.className = node.className.replace(/\bb\d\b/g, "").trim() + (klass ? " b" + klass : "");
    });
    doc.querySelectorAll(".bt").forEach(function (node) {
      node.textContent = klass ? "Bortle " + klass : "Bortle";
    });
    doc.querySelectorAll(".bs").forEach(function (node) { node.textContent = name; });
    doc.querySelectorAll(".src").forEach(function (node) { node.textContent = label(user); });
    doc.querySelectorAll(".pf .t3, .t3").forEach(function (node) {
      if (/estimated|manual|sqm/i.test(node.textContent || "")) node.textContent = label(user);
    });
    doc.querySelectorAll(".pk").forEach(function (node) {
      var on = String(node.textContent || "").trim() === klass;
      node.classList.toggle("sel", on);
    });
    var manual = source === "manual";
    doc.querySelectorAll(".tg2").forEach(function (node) { node.classList.toggle("on", manual); });
    doc.querySelectorAll(".pick").forEach(function (node) { node.classList.toggle("dis", !manual && source !== "sqm" ? false : source === "sqm"); });
    var place = doc.querySelector("[data-bortle-location]");
    if (!place) place = doc.querySelector(".bloc, .site");
    if (place) {
      if (user.latitude == null || user.longitude == null) place.textContent = "\u2014";
      else place.textContent = user.latitude + "\u00b0, " + user.longitude + "\u00b0";
    }
    var rows = doc.querySelectorAll("[data-b]");
    for (var i = 0; i < rows.length; i++) {
      rows[i].classList.toggle("on", String(rows[i].getAttribute("data-b")) === klass);
    }
    return user;
  }

  function boot() {
    if (typeof document === "undefined" || typeof fetch === "undefined") return;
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

  return { sourceOf: sourceOf, label: label, patchBody: patchBody, render: render, authHeaders: authHeaders };
});
