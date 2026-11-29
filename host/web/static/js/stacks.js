import { getJson, putJson } from "./api.js";
import { byId, show } from "./dom.js";
import { cacheBust } from "./format.js";

const REFRESH_MS = 5000;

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

export function renderStacks(stacks, nowMs) {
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
      title.textContent = `Stack ${id}`;
      const subs = document.createElement("p");
      subs.className = "stack-subs";
      const img = document.createElement("img");
      img.className = "preview";
      img.alt = "Latest stack preview";
      img.addEventListener("error", () => {
        img.alt = "Preview is not available yet";
      });
      const link = document.createElement("a");
      link.className = "viewer";
      link.textContent = "Open full viewer";
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      card.append(title, subs, img, link);
      root.append(card);
    }
    const count = Number(stack.subs) || 0;
    card.querySelector(".stack-subs").textContent = count === 1 ? "1 frame stacked" : `${count} frames stacked`;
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
