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

  function render(doc, user) {
    if (!doc || !user) return user;
    if (doc.body) {
      doc.body.setAttribute("data-bortle-source", sourceOf(user) || "");
      doc.body.setAttribute("data-bortle", user.bortle == null ? "" : String(user.bortle));
    }
    var rows = doc.querySelectorAll("[data-b]");
    for (var i = 0; i < rows.length; i++) {
      var on = String(rows[i].getAttribute("data-b")) === String(user.bortle);
      rows[i].classList.toggle("on", on);
    }
    var chip = doc.querySelector(".src");
    if (chip) chip.textContent = label(user);
    var sqm = doc.querySelector("[data-sqm]");
    if (sqm && user.sqm != null) sqm.value = String(user.sqm);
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
