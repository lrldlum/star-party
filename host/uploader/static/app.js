(function () {
  var meta = document.querySelector('meta[name="uploader-token"]');
  var token = meta ? meta.getAttribute("content") : "";

  function text(value) {
    if (value === null || value === undefined || value === "") return "—";
    if (Array.isArray(value)) return value.length ? JSON.stringify(value) : "—";
    return String(value);
  }

  function fill(status) {
    var banner = document.getElementById("banner");
    if (banner) banner.textContent = status.message || "";
    var sink = status.sink || {};
    var air = status.asiair || {};
    var total = Number(sink.bytes_total_current) || 0;
    var sent = Number(sink.bytes_sent_current) || 0;
    var percent = total > 0 ? Math.floor((100 * sent) / total) + "%" : "—";
    var headline = document.getElementById("send-headline");
    if (headline) {
      var err = sink.last_error || status.message || "";
      if (/retry/i.test(String(err))) headline.textContent = String(err);
    }
    var gate = status.preupload || {};
    var skipLine = document.getElementById("preupload-status");
    if (skipLine) skipLine.textContent = "Skipped before upload: " + (gate.skipped || 0);
    var skipReason = document.getElementById("preupload-reason");
    if (skipReason) skipReason.textContent = gate.last_reason || "";
    var skipToggle = document.getElementById("preupload-enabled");
    if (skipToggle && document.activeElement !== skipToggle) skipToggle.checked = gate.enabled !== false;
    var fields = {
      host: status.host,
      via: status.via === "tunnel" ? "tunnel" : status.via === "lan" ? "LAN" : status.via,
      party_name: status.party_name
    };
    Object.keys(sink).forEach(function (key) { fields["sink-" + key] = sink[key]; });
    fields["sink-percent"] = percent;
    Object.keys(air).forEach(function (key) { fields["asiair-" + key] = air[key]; });
    Object.keys(fields).forEach(function (key) {
      var node = document.querySelector('[data-field="' + key + '"]');
      if (node) node.textContent = text(fields[key]);
    });
  }

  function headers() {
    return { "Content-Type": "application/json", "X-Uploader-Token": token };
  }

  function poll() {
    fetch("/uploader/status", { headers: { "X-Uploader-Token": token } })
      .then(function (res) { return res.json(); })
      .then(fill)
      .catch(function () {});
  }

  var form = document.getElementById("connect-form");
  if (form) {
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var link = document.getElementById("host-link").value;
      fetch("/uploader/configure", { method: "POST", headers: headers(), body: JSON.stringify({ link: link }) })
        .then(function (res) { return res.json().then(function (body) { return { res: res, body: body }; }); })
        .then(function (got) {
          var banner = document.getElementById("banner");
          var alert = document.getElementById("link-error");
          var message = (got.body && (got.body.message || got.body.detail)) || "";
          if (banner) banner.textContent = message;
          if (alert) {
            alert.hidden = !!got.res.ok;
            alert.textContent = got.res.ok ? "" : (message || "That is not a link the uploader can use.");
          }
          poll();
        })
        .catch(function () {});
    });
  }

  var connect = document.getElementById("connect-asiair");
  if (connect) {
    connect.addEventListener("click", function () {
      fetch("/uploader/connect-asiair", { method: "POST", headers: headers(), body: "{}" })
        .then(function () { poll(); })
        .catch(function () {});
    });
  }

  var retry = document.getElementById("retry");
  if (retry) {
    retry.addEventListener("click", function () {
      fetch("/uploader/retry", { method: "POST", headers: headers(), body: "{}" })
        .then(function () { poll(); })
        .catch(function () {});
    });
  }

  var skipToggle = document.getElementById("preupload-enabled");
  if (skipToggle) {
    skipToggle.addEventListener("change", function () {
      fetch("/uploader/preupload", { method: "POST", headers: headers(), body: JSON.stringify({ enabled: skipToggle.checked }) })
        .then(function () { poll(); })
        .catch(function () {});
    });
  }
  var forceSkipped = document.getElementById("force-skipped");
  if (forceSkipped) {
    forceSkipped.addEventListener("click", function () {
      fetch("/uploader/force-skipped", { method: "POST", headers: headers(), body: "{}" })
        .then(function () { poll(); })
        .catch(function () {});
    });
  }

  poll();
  setInterval(poll, 1000);
})();
