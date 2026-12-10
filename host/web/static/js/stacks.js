import { getJson, putJson } from "./api.js";
import { byId, show } from "./dom.js";
import { cacheBust, formatAgo } from "./format.js";

const REFRESH_MS = 5000;

export function bindLiveView() {
  const raw = byId("live-view-raw");
  const processed = byId("live-view-processed");
  if (!raw || !processed) return;
  raw.addEventListener("click", () => savePostprocess({ view: "raw" }));
  processed.addEventListener("click", () => savePostprocess({ view: "processed" }));
  byId("pp-stretch").addEventListener("change", () => saveSteps());
  byId("pp-arcsinh").addEventListener("change", () => saveSteps());
  byId("pp-saturation").addEventListener("input", () => { byId("pp-saturation").dataset.dirty = "1"; });
  byId("pp-saturation").addEventListener("change", () => saveSteps());
  byId("pp-colorcal").addEventListener("change", () => saveSteps());
  byId("pp-colorcal-strength").addEventListener("input", () => { byId("pp-colorcal-strength").dataset.dirty = "1"; });
  byId("pp-colorcal-strength").addEventListener("change", () => saveSteps());
  byId("pp-deconv").addEventListener("change", () => saveSteps());
  byId("pp-deconv-strength").addEventListener("input", () => { byId("pp-deconv-strength").dataset.dirty = "1"; });
  byId("pp-deconv-strength").addEventListener("change", () => saveSteps());
  byId("pp-stars").addEventListener("change", () => saveSteps());
  byId("pp-stars-strength").addEventListener("input", () => { byId("pp-stars-strength").dataset.dirty = "1"; });
  byId("pp-stars-strength").addEventListener("change", () => saveSteps());
  byId("pp-noise").addEventListener("change", () => saveSteps());
  byId("pp-noise-strength").addEventListener("input", () => { byId("pp-noise-strength").dataset.dirty = "1"; });
  byId("pp-noise-strength").addEventListener("change", () => saveSteps());
  byId("pp-gradient").addEventListener("change", () => saveSteps());
  byId("pp-gradient-strength").addEventListener("input", () => { byId("pp-gradient-strength").dataset.dirty = "1"; });
  byId("pp-gradient-strength").addEventListener("change", () => saveSteps());
  loadPostprocess();
}

function applyView(settings) {
  const raw = byId("live-view-raw");
  const processed = byId("live-view-processed");
  if (!raw || !processed || !settings) return;
  const view = settings.view === "processed" ? "processed" : "raw";
  raw.classList.toggle("on", view === "raw");
  processed.classList.toggle("on", view === "processed");
}

export function paintLiveView(settings) {
  if (!settings) return;
  applyView(settings);
  if (settings.steps) fillPostprocess(settings);
  const note = byId("postprocess-skip");
  if (!note) return;
  const skipped = Array.isArray(settings.skipped) ? settings.skipped : [];
  const parts = [];
  if (skipped.length) parts.push("Skipped " + skipped.join(", "));
  if (settings.low_samples) parts.push("Background fit used few sky samples");
  note.textContent = parts.join(". ");
  note.hidden = parts.length === 0;
}

async function loadPostprocess() {
  try {
    const body = await getJson("/host/api/party/postprocess");
    fillPostprocess(body.postprocess || {});
  } catch {
    /* The page stays on the defaults until a party is open. */
  }
}

function fillPostprocess(settings) {
  const steps = settings.steps || {};
  const stretch = steps.stretch || {};
  const gradient = steps.gradient || {};
  const colorcal = steps.colorcal || {};
  const deconv = steps.deconv || {};
  const stars = steps.star_reduction || {};
  const noise = steps.noise || {};
  applyView(settings);
  setCheck("pp-stretch", !!stretch.enabled);
  setCheck("pp-arcsinh", !!stretch.arcsinh);
  setNumber("pp-saturation", stretch.saturation, "1");
  setCheck("pp-colorcal", !!colorcal.enabled);
  setNumber("pp-colorcal-strength", colorcal.strength, "1");
  setCheck("pp-deconv", !!deconv.enabled);
  setNumber("pp-deconv-strength", deconv.strength, "0.6");
  setCheck("pp-stars", !!stars.enabled);
  setNumber("pp-stars-strength", stars.strength, "0.5");
  setCheck("pp-noise", !!noise.enabled);
  setNumber("pp-noise-strength", noise.strength, "0.3");
  setCheck("pp-gradient", !!gradient.enabled);
  setNumber("pp-gradient-strength", gradient.strength, "1");
}

function setCheck(id, on) {
  const el = byId(id);
  if (!el || document.activeElement === el) return;
  el.checked = on;
}

function setNumber(id, value, fallback) {
  const el = byId(id);
  if (!el || document.activeElement === el || el.dataset.dirty === "1") return;
  const number = Number(value);
  el.value = Number.isFinite(number) ? String(number) : fallback;
}

function saveSteps() {
  byId("pp-saturation").dataset.dirty = "0";
  byId("pp-colorcal-strength").dataset.dirty = "0";
  byId("pp-deconv-strength").dataset.dirty = "0";
  byId("pp-stars-strength").dataset.dirty = "0";
  byId("pp-noise-strength").dataset.dirty = "0";
  byId("pp-gradient-strength").dataset.dirty = "0";
  savePostprocess({
    steps: {
      stretch: {
        enabled: byId("pp-stretch").checked,
        arcsinh: byId("pp-arcsinh").checked,
        saturation: Number(byId("pp-saturation").value),
      },
      colorcal: {
        enabled: byId("pp-colorcal").checked,
        strength: Number(byId("pp-colorcal-strength").value),
      },
      deconv: {
        enabled: byId("pp-deconv").checked,
        strength: Number(byId("pp-deconv-strength").value),
      },
      star_reduction: {
        enabled: byId("pp-stars").checked,
        strength: Number(byId("pp-stars-strength").value),
      },
      noise: {
        enabled: byId("pp-noise").checked,
        strength: Number(byId("pp-noise-strength").value),
      },
      gradient: {
        enabled: byId("pp-gradient").checked,
        strength: Number(byId("pp-gradient-strength").value),
      },
    },
  });
}

async function savePostprocess(patch) {
  const err = byId("postprocess-error");
  err.textContent = "";
  try {
    const body = await putJson("/host/api/party/postprocess", patch);
    fillPostprocess(body.postprocess || {});
  } catch (error) {
    err.textContent = error.message;
  }
}

export function bindParty(onSaved) {
  byId("party-name").addEventListener("input", () => {
    byId("party-name").dataset.dirty = "1";
  });
  byId("party-target").addEventListener("input", () => {
    byId("party-target").dataset.dirty = "1";
  });
  byId("party-form").addEventListener("submit", (event) => {
    event.preventDefault();
    saveParty(onSaved);
  });
}

export async function loadParty() {
  const body = await getJson("/host/api/party");
  fillParty(body.party);
}

function fillParty(party) {
  const name = byId("party-name");
  const target = byId("party-target");
  if (!party) {
    if (name.dataset.dirty !== "1" && document.activeElement !== name) {
      name.value = "";
    }
    if (target.dataset.dirty !== "1" && document.activeElement !== target) {
      target.value = "";
    }
    return;
  }
  if (name.dataset.dirty !== "1" && document.activeElement !== name) {
    name.value = party.name ? String(party.name) : "";
  }
  if (target.dataset.dirty !== "1" && document.activeElement !== target) {
    target.value = party.target ? String(party.target) : "";
  }
}

async function saveParty(onSaved) {
  const err = byId("party-error");
  const name = byId("party-name").value.trim();
  const target = byId("party-target").value.trim();
  if (!name) {
    err.textContent = "Enter a party name.";
    return;
  }
  err.textContent = "";
  const button = byId("party-save");
  button.disabled = true;
  try {
    const body = await putJson("/host/api/party", { name, target });
    byId("party-name").dataset.dirty = "0";
    byId("party-target").dataset.dirty = "0";
    fillParty(body.party);
    if (onSaved) {
      onSaved(body.party);
    }
  } catch (error) {
    err.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

function epochSeconds(value) {
  if (value == null || value === "") return null;
  if (typeof value === "number" && Number.isFinite(value)) return value;
  const parsed = Date.parse(String(value));
  return Number.isFinite(parsed) ? parsed / 1000 : null;
}

function captionFor(party, count, updatedAt, nowMs) {
  const name = (party && party.target) ? String(party.target) : ((party && party.name) ? String(party.name) : "Tonight's stack");
  const subs = count === 1 ? "1 sub" : `${count} subs`;
  const epoch = epochSeconds(updatedAt);
  if (epoch == null || count < 1) return `${name} · ${subs}`;
  return `${name} · ${subs} · updated ${formatAgo(epoch, nowMs)}`;
}

export function renderStacks(stacks, nowMs, party) {
  const root = byId("stack-list");
  const seen = new Set();
  (stacks || []).forEach((stack) => {
    const id = stack && stack.stack_id ? String(stack.stack_id) : "";
    if (!id) {
      return;
    }
    seen.add(id);
    let card = root.querySelector(`[data-stack="${cssEscape(id)}"]`);
    if (!card) {
      card = document.createElement("article");
      card.className = "stack-card";
      card.setAttribute("data-stack", id);
      const title = document.createElement("h3");
      title.className = "stack-title";
      const subs = document.createElement("p");
      subs.className = "stack-subs";
      const placeholder = document.createElement("p");
      placeholder.className = "preview-empty";
      placeholder.dataset.waiting = "1";
      placeholder.textContent = "Waiting for the first frames.";
      const img = document.createElement("img");
      img.className = "preview";
      img.alt = "Latest stack preview";
      img.hidden = true;
      img.addEventListener("load", () => {
        img.hidden = false;
        placeholder.hidden = true;
      });
      img.addEventListener("error", () => {
        img.hidden = true;
        placeholder.hidden = false;
        placeholder.textContent = "The first stacked preview appears after 2 frames.";
      });
      const link = document.createElement("a");
      link.className = "viewer";
      link.textContent = "Open full screen";
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      card.append(title, subs, placeholder, img, link);
      root.append(card);
    }
    const count = Number(stack.subs) || 0;
    card.querySelector(".stack-title").hidden = true;
    card.querySelector(".stack-subs").textContent = captionFor(party, count, stack.preview_updated_at, nowMs);
    const placeholder = card.querySelector(".preview-empty");
    if (placeholder && placeholder.dataset.waiting === "1") {
      placeholder.textContent = count >= 2
        ? "Rendering the first preview…"
        : "Waiting for the first frames.";
    }
    const link = card.querySelector(".viewer");
    if (stack.party_id == null) {
      show(link, false);
      link.removeAttribute("href");
    } else {
      link.href = `/party/${encodeURIComponent(String(stack.party_id))}`;
      show(link, true);
    }
    const previous = Number(card.dataset.subs || "-1");
    const refreshed = Number(card.dataset.refreshed || "0");
    const img = card.querySelector(".preview");
    const src = cacheBust(stack.preview_url, count, nowMs);
    if (src && (previous !== count || nowMs - refreshed > REFRESH_MS)) {
      img.src = src;
      card.dataset.subs = String(count);
      card.dataset.refreshed = String(nowMs);
    }
    if (!src) {
      img.removeAttribute("src");
    }
  });
  Array.from(root.querySelectorAll("[data-stack]")).forEach((card) => {
    if (!seen.has(card.getAttribute("data-stack"))) {
      card.remove();
    }
  });
  const empty = byId("stack-empty");
  show(empty, seen.size === 0);
}

function cssEscape(value) {
  if (window.CSS && CSS.escape) {
    return CSS.escape(value);
  }
  return value.replace(/[^a-zA-Z0-9_-]/g, "");
}
