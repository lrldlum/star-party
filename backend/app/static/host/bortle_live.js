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

  function boot() {
    if (typeof document === "undefined" || typeof fetch === "undefined") return;
    function send(body) {
      return fetch("/api/me", {
        method: "PATCH",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }).then(function (res) { if (!res.ok) throw new Error(String(res.status)); return res.json(); });
    }
    fetch("/api/me", { credentials: "include" }).then(function (res) {
      if (!res.ok) return null;
      return res.json();
    }).then(function (body) {
      var user = body && (body.user || body);
      if (!user) return;
      document.body.setAttribute("data-bortle-source", sourceOf(user) || "");
      document.body.setAttribute("data-bortle", user.bortle == null ? "" : String(user.bortle));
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

  return { sourceOf: sourceOf, label: label, patchBody: patchBody };
});
