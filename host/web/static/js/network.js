import { fetchQr } from "./api.js";
import { byId, clear, copyText, show } from "./dom.js";

let lastLanQr = "";
let lanBlob = "";
let rendering = false;

export function bindNetwork(onLan, onTunnel) {
  byId("lan-toggle").addEventListener("change", () => {
    if (rendering) {
      return;
    }
    onLan(byId("lan-toggle").checked, selectedAddress());
  });
  byId("lan-address").addEventListener("change", () => {
    byId("lan-address").dataset.touched = "1";
    if (rendering || !byId("lan-toggle").checked) {
      return;
    }
    onLan(true, selectedAddress());
  });
  byId("tunnel-toggle").addEventListener("change", () => {
    if (rendering) {
      return;
    }
    onTunnel(byId("tunnel-toggle").checked);
  });
  const retry = byId("tunnel-retry");
  if (retry) {
    retry.addEventListener("click", () => {
      if (!rendering) onTunnel(true);
    });
  }
  byId("tunnel-copy").addEventListener("click", async () => {
    const url = byId("tunnel-url").textContent;
    const button = byId("tunnel-copy");
    if (!url) {
      return;
    }
    const ok = await copyText(url);
    button.textContent = ok ? "Copied" : "Copy failed";
    window.setTimeout(() => {
      button.textContent = "Copy";
    }, 2000);
  });
}

function selectedAddress() {
  const value = byId("lan-address").value;
  return value ? value : null;
}

export function renderNetwork(network) {
  const lan = (network && network.lan) || {};
  const tunnel = (network && network.tunnel) || {};
  const hints = (network && network.hints) || {};
  rendering = true;
  try {
    byId("lan-toggle").checked = Boolean(lan.enabled);
    renderAddresses(Array.isArray(lan.addresses) ? lan.addresses : [], lan.chosen || "");
    byId("lan-chosen").textContent = lan.chosen ? String(lan.chosen) : "none";
    const url = lan.url ? String(lan.url) : "";
    byId("lan-url").textContent = url || "LAN sharing is off.";
    show(byId("lan-qr"), false);
    if (url && url !== lastLanQr) {
      lastLanQr = url;
      loadLanQr(url);
    }
    if (!url) {
      lastLanQr = "";
      clearLanQr();
    }

    const state = tunnel.state || "off";
    const label = { off: "Off", starting: "Starting", up: "Up", error: "Error" }[state] || String(state);
    byId("tunnel-state").textContent = label;
    byId("tunnel-toggle").checked = state === "starting" || state === "up";
    const tunnelUrl = tunnel.url ? String(tunnel.url) : "";
    byId("tunnel-url").textContent = tunnelUrl;
    show(byId("tunnel-url"), Boolean(tunnelUrl));
    show(byId("tunnel-copy"), Boolean(tunnelUrl));
    const error = byId("tunnel-error");
    if (tunnel.error) {
      error.textContent = String(tunnel.error);
      show(error, true);
      show(byId("tunnel-retry"), true);
    } else {
      error.textContent = "";
      show(error, false);
      show(byId("tunnel-retry"), false);
    }
    const restarts = byId("tunnel-restarts");
    const n = Number(tunnel.restarts) || 0;
    if (n > 0) {
      restarts.textContent = `Restarted ${n} ${n === 1 ? "time" : "times"}.`;
      show(restarts, true);
    } else {
      restarts.textContent = "";
      show(restarts, false);
    }

    paintHint("hint-firewall", hints.firewall);
    paintHint("hint-local-network", hints.local_network);
  } finally {
    rendering = false;
  }
}

function paintHint(id, text) {
  const node = byId(id);
  if (text) {
    node.textContent = String(text);
    show(node, true);
  } else {
    node.textContent = "";
    show(node, false);
  }
}

function renderAddresses(addresses, chosen) {
  const select = byId("lan-address");
  const signature = addresses.join("|");
  if (select.dataset.sig !== signature) {
    const previous = select.value;
    clear(select);
    const automatic = document.createElement("option");
    automatic.value = "";
    automatic.textContent = "Automatic";
    select.append(automatic);
    addresses.forEach((ip) => {
      const option = document.createElement("option");
      option.value = String(ip);
      option.textContent = String(ip);
      select.append(option);
    });
    select.dataset.sig = signature;
    if (previous && addresses.includes(previous)) {
      select.value = previous;
    }
  }
  if (document.activeElement !== select && select.dataset.touched !== "1") {
    select.value = chosen || "";
  }
}

async function loadLanQr(url) {
  const img = byId("lan-qr");
  try {
    const blob = await fetchQr(url);
    clearLanQr();
    lanBlob = URL.createObjectURL(blob);
    img.src = lanBlob;
  } catch (err) {
    byId("network-error").textContent = err.message;
  }
}

function clearLanQr() {
  const img = byId("lan-qr");
  if (lanBlob) {
    URL.revokeObjectURL(lanBlob);
    lanBlob = "";
  }
  img.removeAttribute("src");
}

export function resetNetwork() {
  lastLanQr = "";
  clearLanQr();
  const select = byId("lan-address");
  delete select.dataset.touched;
  delete select.dataset.sig;
}
