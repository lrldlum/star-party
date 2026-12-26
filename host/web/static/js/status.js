import { byId, setMeter, show } from "./dom.js";
import { formatBytes, memberLabel, usedPercent } from "./format.js";

const BACKENDS = new Set(["cpu", "cuda", "mps", "metal"]);

function gb(bytes) {
  const value = Number(bytes) || 0;
  if (value <= 0) return "—";
  return `${(value / (1024 ** 3)).toFixed(1)} GB`;
}

function requirementLine(spec) {
  if (!spec) return "—";
  const gpu = spec.gpu ? String(spec.gpu) : "GPU optional";
  return `${spec.ram_gb} GB RAM · ${spec.cpu_cores} CPU cores · ${spec.free_disk_gb} GB free disk · ${gpu}`;
}

export function renderReadiness(ready) {
  const req = ready.requirements || {};
  byId("req-minimum").textContent = requirementLine(req.minimum);
  byId("req-recommended").textContent = requirementLine(req.recommended);
  const hw = ready.hardware || {};
  byId("hw-gpu").textContent = hw.gpu_model ? String(hw.gpu_model) : "No GPU detected";
  byId("hw-vram").textContent = gb(hw.vram_bytes);
  byId("hw-ram").textContent = gb(hw.ram_bytes);
  byId("hw-cpu").textContent = hw.cpu_cores ? String(hw.cpu_cores) : "—";
  byId("hw-disk").textContent = gb(hw.free_disk_bytes);
  const requested = hw.stack_backend_requested || "auto";
  const active = hw.stack_backend_active || "cpu";
  const gpuOn = hw.gpu_stacking_active ? "GPU stacking active" : "CPU fallback";
  byId("hw-backend").textContent = `${requested} → ${active} · ${gpuOn}`;
  byId("hw-tier").textContent = ready.tier_label || ready.tier || "—";
  byId("hw-cap").textContent = ready.max_party_size ? `${ready.max_party_size} imaging members` : "—";
  const alert = byId("gpu-fallback-alert");
  const fallback = ready.gpu_fallback || {};
  if (fallback.show) {
    alert.textContent = `${fallback.title || "GPU stacking is not active"}. ${fallback.body || ""}`.trim();
    show(alert, true);
  } else {
    alert.textContent = "";
    show(alert, false);
  }
}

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
  renderReadiness(status.readiness || {});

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
