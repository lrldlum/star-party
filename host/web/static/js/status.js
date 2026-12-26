import { byId, setMeter, show } from "./dom.js";
import { formatBytes, memberLabel, usedPercent } from "./format.js";

const BACKENDS = new Set(["cpu", "cuda", "metal"]);

export function renderHeader(status) {
  const version = status.version || "0.1.0";
  byId("version").textContent = `Version ${version}`;

  const party = status.party;
  const partyLine = byId("party-line");
  if (!party) {
    partyLine.textContent = "No party yet";
  } else {
    const name = party.name || "Untitled party";
    const raw = party.status || "unknown";
    const state = raw === "open" || raw === "live" ? "Live now" : raw;
    partyLine.textContent = `${name} · ${state} · ${memberLabel(party.members)}`;
  }

  const backend = status.backend || {};
  const active = BACKENDS.has(backend.active) ? backend.active : String(backend.active || "cpu");
  const gpu = backend.gpu_name ? String(backend.gpu_name) : "no graphics card";
  byId("backend-line").textContent = `${active} · ${gpu}`;
  const reason = byId("backend-reason");
  if (backend.reason) {
    reason.textContent = String(backend.reason);
    show(reason, true);
  } else {
    reason.textContent = "";
    show(reason, false);
  }

  const ready = status.readiness || {};
  const warn = byId("host-readiness-warning");
  if (warn) {
    if (ready.show_warning) {
      warn.textContent = [ready.title || "Host readiness", ready.body || ""].filter(Boolean).join(" — ");
      show(warn, true);
    } else {
      warn.textContent = "";
      show(warn, false);
    }
  }

  const storage = status.storage || {};
  const cap = Number(storage.cap_bytes) || 0;
  const used = Number(storage.used_bytes) || 0;
  const free = Number(storage.free_bytes) || 0;
  const capText = cap > 0 ? formatBytes(cap) : "no cap";
  byId("storage-line").textContent = `${formatBytes(used)} used of ${capText} · ${formatBytes(free)} free`;
  const percent = cap > 0 ? usedPercent(used, cap) : 0;
  const meter = byId("storage-meter");
  meter.classList.toggle("is-full", Boolean(storage.full));
  setMeter(meter, percent);
  const full = byId("storage-reason");
  if (storage.full_reason) {
    full.textContent = String(storage.full_reason);
    show(full, true);
  } else {
    full.textContent = "";
    show(full, false);
  }
}
