import { ApiError, getJson, postJson } from "./api.js";
import { renderAsiair, resetAsiairAnnouncement, tickAsiair } from "./asiair.js";
import { byId, show } from "./dom.js";
import { bindInvites, clearInviteSecrets, refreshInvites, resetInviteList } from "./invites.js";
import { bindNetwork, renderNetwork, resetNetwork } from "./network.js";
import { nextDelay } from "./poll.js";
import { bindParty, loadParty, renderStacks } from "./stacks.js";
import { renderHeader } from "./status.js";

let pollTimer = 0;
let polling = false;
let latest = null;

function boot() {
  byId("login-form").addEventListener("submit", onLoginSubmit);
  byId("connect").addEventListener("click", onConnect);
  byId("disconnect").addEventListener("click", onDisconnect);
  byId("logout").addEventListener("click", onLogout);
  byId("dimmer").addEventListener("input", () => applyDim(byId("dimmer").value));
  applyDim(byId("dimmer").value);
  bindInvites();
  bindNetwork(onLan, onTunnel);
  bindParty(async (party) => {
    if (latest && party) {
      latest.party = party;
      renderHeader(latest);
    }
    try {
      renderAll(await getJson("/host/api/status"));
    } catch {
      /* The status poll retries on its own. */
    }
  });
  window.setInterval(() => tickAsiair(Date.now()), 1000);
  const key = takeFragmentKey();
  if (key) {
    unlock(key);
    return;
  }
  probeSession();
}

function takeFragmentKey() {
  const raw = window.location.hash.startsWith("#")
    ? window.location.hash.slice(1)
    : window.location.hash;
  const params = new URLSearchParams(raw);
  const key = params.get("key");
  if (window.location.hash) {
    const path = window.location.pathname + window.location.search;
    window.history.replaceState(null, "", path);
  }
  return key;
}

async function probeSession() {
  try {
    const status = await getJson("/host/api/status");
    enterApp(status);
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      showLogin("");
    } else {
      showLogin(err.message || "The host did not answer.");
    }
  }
}

async function onLoginSubmit(event) {
  event.preventDefault();
  const input = byId("host-key");
  const key = input.value;
  input.value = "";
  if (!key) {
    byId("login-error").textContent = "Paste the host key.";
    return;
  }
  await unlock(key);
}

async function unlock(key) {
  const button = byId("login-submit");
  button.disabled = true;
  try {
    await postJson("/host/api/session", { key });
    byId("host-key").value = "";
    enterApp(null);
  } catch (err) {
    showLogin(err.message || "That key was not recognized.");
  } finally {
    button.disabled = false;
  }
}

function showLogin(message) {
  stopPolling();
  latest = null;
  clearInviteSecrets();
  resetInviteList();
  resetNetwork();
  resetAsiairAnnouncement();
  show(byId("app-view"), false);
  show(byId("login-view"), true);
  show(byId("reconnect"), false);
  byId("login-error").textContent = message || "";
}

function enterApp(firstStatus) {
  show(byId("login-view"), false);
  show(byId("app-view"), true);
  byId("login-error").textContent = "";
  byId("connect").focus();
  loadParty().catch((err) => {
    byId("party-error").textContent = err.message;
  });
  if (firstStatus) {
    renderAll(firstStatus);
  }
  startPolling();
}

function startPolling() {
  stopPolling();
  polling = true;
  const tick = async () => {
    if (!polling) {
      return;
    }
    let ok = false;
    try {
      const status = await getJson("/host/api/status");
      ok = true;
      renderAll(status);
      show(byId("reconnect"), false);
      try {
        await refreshInvites();
      } catch (err) {
        byId("invite-error").textContent = err.message;
      }
    } catch (err) {
      ok = false;
      show(byId("reconnect"), true);
      byId("reconnect").textContent = "Reconnecting...";
      if (!latest) {
        show(byId("waiting"), true);
      }
      if (err instanceof ApiError && err.status === 401) {
        showLogin("The host session ended. Paste the key again.");
        return;
      }
    }
    if (polling) {
      pollTimer = window.setTimeout(tick, nextDelay(ok));
    }
  };
  tick();
}

function stopPolling() {
  polling = false;
  window.clearTimeout(pollTimer);
}

function renderAll(status) {
  latest = status;
  show(byId("waiting"), false);
  renderHeader(status);
  const stacked = (status.stacks || []).reduce((sum, stack) => sum + (Number(stack.subs) || 0), 0);
  renderAsiair(status.asiair || {}, status.ingest || {}, stacked, Date.now());
  renderNetwork(status.network || {});
  renderStacks(status.stacks || [], Date.now());
}

async function onConnect() {
  const raw = byId("manual-host").value.trim();
  const formError = byId("asiair-form-error");
  if (raw && (raw.includes("/") || raw.includes("\\") || raw.includes(" ") || raw.includes(":"))) {
    formError.textContent = "Enter an address only, such as 10.0.0.1. Share paths are not used.";
    return;
  }
  formError.textContent = "";
  const button = byId("connect");
  button.disabled = true;
  try {
    const asiair = await postJson("/host/api/asiair/connect", { manual_host: raw ? raw : null });
    const ingest = latest && latest.ingest ? latest.ingest : {};
    const stacked = latest && latest.stacks
      ? latest.stacks.reduce((sum, stack) => sum + (Number(stack.subs) || 0), 0)
      : 0;
    renderAsiair(asiair, ingest, stacked, Date.now());
  } catch (err) {
    formError.textContent = err.message;
  } finally {
    button.disabled = false;
  }
}

async function onDisconnect() {
  const button = byId("disconnect");
  button.disabled = true;
  try {
    const asiair = await postJson("/host/api/asiair/disconnect");
    const ingest = latest && latest.ingest ? latest.ingest : {};
    renderAsiair(asiair, ingest, 0, Date.now());
    byId("asiair-form-error").textContent = "";
  } catch (err) {
    byId("asiair-form-error").textContent = err.message;
  } finally {
    button.disabled = false;
  }
}

async function onLan(enabled, address) {
  try {
    const body = await postJson("/host/api/network/lan", {
      enabled,
      address: enabled ? address : null,
    });
    if (latest) {
      latest.network = latest.network || {};
      latest.network.lan = body.lan;
      renderNetwork(latest.network);
    } else if (body.lan) {
      renderNetwork({ lan: body.lan, tunnel: { state: "off" }, hints: {} });
    }
    byId("network-error").textContent = "";
  } catch (err) {
    byId("lan-toggle").checked = !enabled;
    byId("network-error").textContent = err.message;
  }
}

async function onTunnel(enabled) {
  try {
    const body = await postJson("/host/api/network/tunnel", { enabled });
    if (latest) {
      latest.network = latest.network || {};
      latest.network.tunnel = body.tunnel;
      renderNetwork(latest.network);
    } else if (body.tunnel) {
      renderNetwork({ lan: {}, tunnel: body.tunnel, hints: {} });
    }
    byId("network-error").textContent = "";
  } catch (err) {
    byId("tunnel-toggle").checked = !enabled;
    byId("network-error").textContent = err.message;
  }
}

async function onLogout() {
  try {
    await postJson("/host/api/logout");
  } catch {
    /* Clearing the local view is still the right outcome. */
  }
  showLogin("");
}

function applyDim(value) {
  const n = Math.max(40, Math.min(100, Math.round(Number(value) / 10) * 10));
  const root = document.documentElement;
  Array.from(root.classList).forEach((name) => {
    if (name.startsWith("dim-")) {
      root.classList.remove(name);
    }
  });
  root.classList.add(`dim-${n}`);
  byId("dimmer-value").textContent = `${n}%`;
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot);
} else {
  boot();
}
