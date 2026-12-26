import { ApiError, getJson, postJson } from "./api.js";
import { renderAsiair, resetAsiairAnnouncement, tickAsiair } from "./asiair.js";
import { byId, show } from "./dom.js";
import { isManualAddress } from "./format.js";
import { bindInvites, clearInviteSecrets, refreshInvites, resetInviteList } from "./invites.js";
import { bindNetwork, renderNetwork, resetNetwork } from "./network.js";
import { createGeneration, nextDelay } from "./poll.js";
import { bindParty, loadParty, renderStacks } from "./stacks.js";
import { renderHeader, renderReadiness } from "./status.js";

let pollTimer = 0;
let polling = false;
let latest = null;
let pollMisses = 0;
const sessions = createGeneration();

function boot() {
  byId("login-form").addEventListener("submit", onLoginSubmit);
  byId("connect").addEventListener("click", onConnect);
  byId("disconnect").addEventListener("click", onDisconnect);
  byId("logout").addEventListener("click", onLogout);
  byId("dimmer").addEventListener("input", () => applyDim(byId("dimmer").value, true));
  byId("night-toggle").addEventListener("click", toggleNight);
  restoreDim();
  window.addEventListener("hashchange", () => {
    const next = takeFragmentKey();
    if (next) unlock(next);
  });
  // No global keyboard shortcuts: typing only ever types. Night mode is the dimmer/Profile control.
  bindInvites();
  document.querySelectorAll("#checklist a").forEach((link) => {
    link.addEventListener("click", () => {
      const id = (link.getAttribute("href") || "").replace("#", "");
      const heading = id ? document.getElementById(id) : null;
      if (heading) {
        heading.setAttribute("tabindex", "-1");
        window.setTimeout(() => heading.focus(), 0);
      }
    });
  });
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
  const ticket = sessions.current();
  try {
    const status = await getJson("/host/api/status");
    if (sessions.stale(ticket)) return;
    enterApp(status);
  } catch (err) {
    if (sessions.stale(ticket)) return;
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
  const ticket = sessions.bump();
  try {
    await postJson("/host/api/session", { key });
    if (sessions.stale(ticket)) return;
    byId("host-key").value = "";
    enterApp(null);
  } catch (err) {
    if (sessions.stale(ticket)) return;
    showLogin(err.message || "That key was not recognized.");
  } finally {
    button.disabled = false;
  }
}

function showLogin(message) {
  sessions.bump();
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
  const ticket = sessions.current();
  const tick = async () => {
    if (!polling || sessions.stale(ticket)) {
      return;
    }
    let ok = false;
    try {
      const status = await getJson("/host/api/status");
      ok = true;
      pollMisses = 0;
      renderAll(status);
      show(byId("reconnect"), false);
      byId("main").disabled = false;
      try {
        await refreshInvites();
      } catch (err) {
        byId("invite-error").textContent = err.message;
      }
    } catch (err) {
      ok = false;
      pollMisses += 1;
      show(byId("reconnect"), true);
      const when = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
      byId("reconnect").textContent = pollMisses >= 2
        ? `Reconnecting. Star Party Host isn't answering. If you closed it, start it again. This page reconnects by itself (last contact ${when}).`
        : "Reconnecting...";
      if (pollMisses >= 2) {
        byId("main").disabled = true;
        byId("pill-asiair").textContent = "ASIAIR ○ Host not answering";
        const badge = byId("asiair-badge");
        badge.textContent = "Host not answering";
        badge.className = "badge badge-error";
      }
      if (!latest) {
        show(byId("waiting"), true);
      }
      if (err instanceof ApiError && err.status === 401) {
        if (!sessions.stale(ticket)) {
          showLogin("The host session ended. Paste the key again.");
        }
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
  renderReadiness(status.readiness || {});
  const stacked = (status.stacks || []).reduce((sum, stack) => sum + (Number(stack.subs) || 0), 0);
  renderAsiair(status.asiair || {}, status.ingest || {}, stacked, Date.now());
  paintEcosystem(status.ecosystem || {});
  renderNetwork(status.network || {});
  renderStacks(status.stacks || [], Date.now(), status.party || null);
  paintChecklist(status);
  paintPills(status);
}

async function onConnect() {
  const raw = byId("manual-host").value.trim();
  const formError = byId("asiair-form-error");
  if (raw && !isManualAddress(raw)) {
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

function paintEcosystem(ecosystem) {
  const labels = ecosystem.labels || {};
  const connect = byId("connect");
  if (connect && labels.connect) connect.textContent = labels.connect;
  const heading = byId("asiair-heading");
  if (heading && labels.heading) heading.textContent = labels.heading;
  const drive = byId("asiair-drive-label");
  if (drive && labels.short) drive.textContent = `Drive on this ${labels.short}`;
}

function paintChecklist(status) {
  const party = status.party;
  const air = (status.asiair || {}).state;
  const invites = Number((status.party || {}).members) > 1 || (status.network && status.network.lan && status.network.lan.enabled);
  markStep("step-party", Boolean(party && party.name));
  markStep("step-asiair", air === "connected");
  markStep("step-share", Boolean(invites));
  show(byId("checklist"), !(party && party.name && air === "connected"));
}

function markStep(id, done) {
  const node = byId(id);
  if (!node) return;
  node.classList.toggle("done", done);
}

function paintPills(status) {
  const bar = byId("statusbar");
  if (!bar) return;
  show(bar, true);
  const air = (status.asiair || {}).state || "idle";
  const guests = (status.party && status.party.members) || 0;
  const lan = status.network && status.network.lan && status.network.lan.enabled;
  const tunnel = status.network && status.network.tunnel && status.network.tunnel.state;
  const subs = (status.stacks || []).reduce((sum, stack) => sum + (Number(stack.subs) || 0), 0);
  const diskFull = (status.storage && status.storage.full) || (status.asiair && status.asiair.paused_reason === "disk_full") || (status.ingest && status.ingest.paused_reason === "disk_full");
  const waiting = Number((status.ingest || {}).queue) || 0;
  const gear = ((latest && latest.ecosystem) || {}).labels || {};
  const gearName = gear.short || "ASIAIR";
  byId("pill-asiair").textContent = diskFull ? `${gearName} ● disk full` : `${gearName} ${air === "connected" ? "●" : "○"} ${air}`;
  byId("pill-guests").textContent = `Guests ${guests}`;
  byId("pill-link").textContent = `Wi-Fi ${lan ? "● On" : "○ Off"} / Internet ${tunnel === "up" ? "● On" : "○ Off"}`;
  byId("pill-stack").textContent = waiting > 0 ? `Stack ${subs} subs · ${waiting} waiting` : `Stack ${subs} subs`;
}

function restoreDim() {
  let saved = null;
  let night = null;
  try {
    saved = localStorage.getItem("sp-dim");
    night = localStorage.getItem("sp-night");
  } catch { /* private mode */ }
  if (saved) byId("dimmer").value = saved;
  applyDim(byId("dimmer").value, false);
  const on = night === "1";
  document.documentElement.classList.toggle("night", on);
  const toggle = byId("night-toggle");
  if (toggle) {
    toggle.setAttribute("aria-pressed", on ? "true" : "false");
    toggle.textContent = on ? "Red-light on" : "Red-light";
  }
}

function toggleNight() {
  const root = document.documentElement;
  const on = !root.classList.contains("night");
  root.classList.toggle("night", on);
  try { localStorage.setItem("sp-night", on ? "1" : "0"); } catch { /* private mode */ }
  const toggle = byId("night-toggle");
  if (toggle) {
    toggle.setAttribute("aria-pressed", on ? "true" : "false");
    toggle.textContent = on ? "Red-light on" : "Red-light";
  }
}

function applyDim(value, persist) {
  const n = Math.max(40, Math.min(100, Math.round(Number(value) / 10) * 10));
  const root = document.documentElement;
  Array.from(root.classList).forEach((name) => {
    if (name.startsWith("dim-")) {
      root.classList.remove(name);
    }
  });
  root.classList.add(`dim-${n}`);
  byId("dimmer-value").textContent = `${n}%`;
  if (persist) {
    try { localStorage.setItem("sp-dim", String(n)); } catch { /* private mode */ }
  }
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot);
} else {
  boot();
}
